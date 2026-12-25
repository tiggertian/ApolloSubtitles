"""Generator proposals and non-destructive reconciliation with a track.

A generator never edits the open project. Its proposals are applied as a
project operation; this module decides which generated cues can be replaced,
which user-edited cues are retained, which retained cues need review, and which
old ids are unambiguous enough to keep stable across regeneration.
"""

import copy

from ..project.errors import OperationError
from ..project.model import PROVENANCES, new_id
from .segmenter import join_word_texts, _wrap_lines


def _ms(value, label):
    if isinstance(value, bool) or not isinstance(value, int):
        if isinstance(value, float) and value.is_integer():
            return int(value)
        raise OperationError("%s must be an integer number of milliseconds" % label)
    return value


def _normalize_proposals(proposals):
    out = []
    for index, item in enumerate(proposals or []):
        if not isinstance(item, dict):
            raise OperationError("Proposal %d must be an object." % (index + 1))
        start = _ms(item.get("start_ms"), "proposal start_ms")
        end = _ms(item.get("end_ms"), "proposal end_ms")
        if start < 0 or end <= start:
            raise OperationError("Proposal %d has an invalid time range." % (index + 1))
        text = item.get("text")
        if not isinstance(text, str) or not text.strip():
            raise OperationError("Proposal %d has no text." % (index + 1))
        words = []
        for word in item.get("words") or []:
            if not isinstance(word, dict):
                raise OperationError("Proposal %d has a malformed word." % (index + 1))
            ws = _ms(word.get("start_ms"), "word start_ms")
            we = _ms(word.get("end_ms"), "word end_ms")
            if ws < 0 or we <= ws:
                raise OperationError("Proposal %d has an invalid word range." % (index + 1))
            w = {"text": str(word.get("text") or ""), "start_ms": ws, "end_ms": we}
            if isinstance(word.get("confidence"), (int, float)):
                w["confidence"] = float(word["confidence"])
            words.append(w)
        source = item.get("source") or "transcription"
        if source not in PROVENANCES:
            source = "transcription"
        proposal = {
            "start_ms": start, "end_ms": end, "text": text, "words": words,
            "source": source, "reason": item.get("reason") or "generated",
        }
        if isinstance(item.get("confidence"), (int, float)):
            proposal["confidence"] = float(item["confidence"])
        if item.get("source_id"):
            proposal["source_id"] = item["source_id"]
        out.append(proposal)
    out.sort(key=lambda p: (p["start_ms"], p["end_ms"]))
    return out


def _overlaps(a_start, a_end, b_start, b_end):
    return a_start < b_end and b_start < a_end


def _is_edited(cue):
    return bool(cue.get("edited")) or cue.get("provenance") == "edited"


def _is_generated(cue):
    return (not _is_edited(cue)
            and cue.get("provenance") in ("transcription", "script", "translation"))


def _range_from(selected_range):
    if selected_range is None:
        return None
    if isinstance(selected_range, dict):
        start, end = selected_range.get("start_ms"), selected_range.get("end_ms")
    elif isinstance(selected_range, (list, tuple)) and len(selected_range) == 2:
        start, end = selected_range
    else:
        raise OperationError("Range must be {start_ms, end_ms}.")
    start, end = _ms(start, "range start_ms"), _ms(end, "range end_ms")
    if start < 0 or end <= start:
        raise OperationError("Range must have start_ms < end_ms and start_ms >= 0.")
    return (start, end)


def _clip_proposal(proposal, window):
    start, end = window
    if not _overlaps(proposal["start_ms"], proposal["end_ms"], start, end):
        return None
    words = proposal.get("words") or []
    if words:
        kept = [w for w in words
                if _overlaps(w["start_ms"], w["end_ms"], start, end)]
        if not kept:
            return None
        clipped = copy.deepcopy(proposal)
        clipped["words"] = kept
        clipped["start_ms"] = kept[0]["start_ms"]
        clipped["end_ms"] = kept[-1]["end_ms"]
        if len(kept) != len(words):
            clipped["text"] = join_word_texts(kept)
        return clipped
    clipped = copy.deepcopy(proposal)
    clipped["start_ms"] = max(clipped["start_ms"], start)
    clipped["end_ms"] = min(clipped["end_ms"], end)
    if clipped["end_ms"] <= clipped["start_ms"]:
        return None
    return clipped


def _slice_proposal(proposal, kept_words):
    if not kept_words:
        return None
    if len(kept_words) == len(proposal.get("words") or []):
        return proposal
    out = copy.deepcopy(proposal)
    out["words"] = kept_words
    out["start_ms"] = kept_words[0]["start_ms"]
    out["end_ms"] = kept_words[-1]["end_ms"]
    text = join_word_texts(kept_words)
    # Keep the wrapped presentation when it is a subset of a wrapped cue.
    lines, _overflow, _balance, _count = _wrap_lines(
        text, 42, 2, any("\u4e00" <= ch <= "\u9fff" for ch in text))
    out["text"] = "\n".join(lines) if lines else text
    return out


def _split_around_retained(proposal, retained_cues):
    """Return (kept_proposals, conflicts_by_retained_id)."""
    conflicts = {}
    for cue in retained_cues:
        if _overlaps(proposal["start_ms"], proposal["end_ms"],
                     cue["start_ms"], cue["end_ms"]):
            if proposal.get("words"):
                skipped = [w for w in proposal["words"]
                           if _overlaps(w["start_ms"], w["end_ms"],
                                        cue["start_ms"], cue["end_ms"])]
                if skipped:
                    conflicts.setdefault(cue["id"], set()).add("word-coverage")
                    cue_words = [(w.get("text"), w.get("start_ms"), w.get("end_ms"))
                                 for w in cue.get("words") or []]
                    prop_words = [(w["text"], w["start_ms"], w["end_ms"])
                                  for w in skipped]
                    if cue_words != prop_words:
                        conflicts[cue["id"]].add("word-coverage-diff")
            else:
                conflicts.setdefault(cue["id"], set()).add("word-coverage")
    words = proposal.get("words") or []
    if not words:
        if any(_overlaps(proposal["start_ms"], proposal["end_ms"],
                         cue["start_ms"], cue["end_ms"])
               for cue in retained_cues):
            return [], conflicts
        return [proposal], conflicts
    kept_chunks = []
    current = []
    for word in words:
        blocked = any(_overlaps(word["start_ms"], word["end_ms"],
                                cue["start_ms"], cue["end_ms"])
                      for cue in retained_cues)
        if blocked:
            if current:
                kept_chunks.append(current)
                current = []
        else:
            current.append(word)
    if current:
        kept_chunks.append(current)
    out = []
    for chunk in kept_chunks:
        sliced = _slice_proposal(proposal, chunk)
        if sliced and sliced["end_ms"] > sliced["start_ms"]:
            out.append(sliced)
    return out, conflicts


def _reuse_ids(old_replaced, new_cues):
    reused = 0
    old_to_new = {}
    new_to_old = {}
    for old in old_replaced:
        candidates = []
        for index, new in enumerate(new_cues):
            overlap = min(old["end_ms"], new["end_ms"]) - \
                max(old["start_ms"], new["start_ms"])
            exact = (old["start_ms"] == new["start_ms"]
                     and old["end_ms"] == new["end_ms"])
            exact_words = (old.get("words") or []) == (new.get("words") or [])
            if overlap > 0 or exact:
                score = overlap + (1000 if exact else 0) + (500 if exact_words else 0)
                candidates.append((score, index))
        if not candidates:
            continue
        candidates.sort(reverse=True)
        best_score, best_index = candidates[0]
        # Ambiguous only if a different old cue has the same best score for
        # this new cue? One-to-one check below resolves it globally.
        old_to_new[old["id"]] = (best_index, best_score)
    for old in old_replaced:
        if old["id"] not in old_to_new:
            continue
        index, score = old_to_new[old["id"]]
        if index in new_to_old:
            continue
        # Check this new cue isn't equally claimed by another old cue.
        claimers = [oid for oid, (idx, sc) in old_to_new.items()
                    if idx == index and sc == score]
        if len(claimers) == 1:
            new_to_old[index] = old["id"]
    for index, old_id in new_to_old.items():
        new_cues[index]["id"] = old_id
        reused += 1
    # Make sure generated new ids don't collide with existing ids.
    used = {c["id"] for c in old_replaced}
    for cue in new_cues:
        if not cue.get("id"):
            cue["id"] = new_id("cue")
            while cue["id"] in used:
                cue["id"] = new_id("cue")
            used.add(cue["id"])
    return reused


def reconcile_track(existing_cues, proposals, selected_range=None, source=None):
    """Return (new_cue_list, report) for applying proposals to a track."""
    existing = copy.deepcopy(existing_cues or [])
    normalized = _normalize_proposals(proposals)
    window = _range_from(selected_range)
    report_range = {"start_ms": window[0], "end_ms": window[1]} if window else None

    if window:
        clipped = []
        for proposal in normalized:
            item = _clip_proposal(proposal, window)
            if item:
                clipped.append(item)
        normalized = clipped

    in_scope = []
    out_of_scope = []
    for cue in existing:
        if window and not _overlaps(cue["start_ms"], cue["end_ms"],
                                    window[0], window[1]):
            out_of_scope.append(cue)
        else:
            in_scope.append(cue)

    retained = [c for c in in_scope if not _is_generated(c)]
    old_replaced = [c for c in in_scope if _is_generated(c)]

    # Filter/split proposals around retained edited/imported cues.
    conflicts = {}
    prepared = []
    for proposal in normalized:
        if source:
            proposal = copy.deepcopy(proposal)
            proposal["source"] = source if source in PROVENANCES else proposal["source"]
        chunks, proposal_conflicts = _split_around_retained(proposal, retained)
        prepared.extend(chunks)
        for cue_id, reasons in proposal_conflicts.items():
            conflicts.setdefault(cue_id, set()).update(reasons)

    # Turn proposal chunks into cues (ids assigned/reused below).
    generated = []
    for proposal in prepared:
        cue = {
            "id": None,
            "start_ms": proposal["start_ms"],
            "end_ms": proposal["end_ms"],
            "text": proposal["text"],
            "words": copy.deepcopy(proposal.get("words") or []),
            "speaker": None,
            "provenance": proposal.get("source") or "transcription",
            "edited": False,
        }
        if "confidence" in proposal:
            cue["confidence"] = proposal["confidence"]
        if proposal.get("source_id"):
            cue["source_id"] = proposal["source_id"]
        generated.append(cue)

    # Trim any residual overlap with retained cues (safety; normally filtered
    # word-by-word above).
    cleaned = []
    for cue in generated:
        blocked = next((r for r in retained
                        if _overlaps(cue["start_ms"], cue["end_ms"],
                                     r["start_ms"], r["end_ms"])), None)
        if blocked:
            conflicts.setdefault(blocked["id"], set()).add("word-coverage")
            continue
        cleaned.append(cue)
    generated = cleaned
    reused = _reuse_ids(old_replaced, generated)
    # Ensure ids missing after reuse get unique ids.
    existing_ids = {c["id"] for c in existing}
    used = set(existing_ids)
    for cue in generated:
        if not cue.get("id"):
            cue["id"] = new_id("cue")
            while cue["id"] in used:
                cue["id"] = new_id("cue")
            used.add(cue["id"])

    combined = []
    for cue in out_of_scope + retained:
        combined.append(cue)
    combined.extend(generated)
    combined.sort(key=lambda c: (c["start_ms"], c["end_ms"], c["id"]))

    # Resolve residual overlaps by trimming generated cues only, never retained
    # user-owned cues and never dropping text silently without a report flag.
    conflict_count = 0
    for index in range(1, len(combined)):
        prev = combined[index - 1]
        cue = combined[index]
        if cue["start_ms"] < prev["end_ms"]:
            if _is_generated(cue) or not _is_edited(cue):
                if _is_edited(prev) or not _is_generated(prev):
                    cue["start_ms"] = prev["end_ms"]
                    if cue["end_ms"] <= cue["start_ms"]:
                        cue["end_ms"] = cue["start_ms"] + 1
                    conflict_count += 1
                else:
                    prev["end_ms"] = cue["start_ms"]
                    if prev["end_ms"] <= prev["start_ms"]:
                        prev["end_ms"] = prev["start_ms"] + 1
                    conflict_count += 1

    # Boundary-change review flags for retained user-owned cues.
    old_by_id = {c["id"]: i for i, c in enumerate(existing)}
    old_generated_ids = {c["id"] for c in old_replaced}
    new_by_id = {c["id"]: i for i, c in enumerate(combined)}
    review_report = []
    for cue in retained:
        reasons = set(conflicts.get(cue["id"]) or set())
        if reasons:
            # Exact word coverage is no conflict.
            reasons.discard("word-coverage")
            if "word-coverage-diff" not in reasons:
                reasons.discard("word-coverage-diff")
        old_index = old_by_id.get(cue["id"])
        new_index = new_by_id.get(cue["id"])
        if old_index is not None and new_index is not None:
            old_prev = existing[old_index - 1] if old_index > 0 else None
            old_next = existing[old_index + 1] if old_index + 1 < len(existing) else None
            new_prev = combined[new_index - 1] if new_index > 0 else None
            new_next = combined[new_index + 1] if new_index + 1 < len(combined) else None
            prev_changed = False
            next_changed = False
            if old_prev is not None and old_prev["id"] in old_generated_ids:
                prev_changed = (new_prev is None
                                or new_prev["id"] != old_prev["id"]
                                or new_prev["end_ms"] != old_prev["end_ms"])
            elif old_prev is None and new_prev is not None and new_prev["id"] in {
                    c["id"] for c in generated}:
                prev_changed = True
            if old_next is not None and old_next["id"] in old_generated_ids:
                next_changed = (new_next is None
                                or new_next["id"] != old_next["id"]
                                or new_next["start_ms"] != old_next["start_ms"])
            elif old_next is None and new_next is not None and new_next["id"] in {
                    c["id"] for c in generated}:
                next_changed = True
            if prev_changed or next_changed:
                reasons.add("boundary-change")
        if reasons:
            if "boundary-change" in reasons:
                detail = "Surrounding captions changed during regeneration."
                code = "boundary-change"
            else:
                detail = "Regenerated captions overlap this edited cue's word coverage."
                code = "word-coverage"
            cue["review"] = {"code": code, "reason": detail}
            review_report.append({"cue_id": cue["id"], "code": code,
                                  "reason": detail})
    report = {
        "applied": len(generated),
        "replaced": len(old_replaced),
        "retained": len(retained),
        "untouched": len(out_of_scope),
        "reused_ids": reused,
        "range": report_range,
        "review": review_report,
        "conflicts": conflict_count,
    }
    return combined, report
