"""Deterministic caption segmentation over word timings.

Candidate groups are scored and selected with one dynamic programme over all
words (not a chain of greedy splits). Preferences: sentence boundaries, then
clause boundaries and pauses; avoid leaving function words at cue/line ends;
respect line count, line width, reading speed and duration. If speech is too
dense for a rule, the words are kept and a diagnostic issue is emitted rather
than dropping text. Cues never overlap and every word is covered exactly once.
"""

from dataclasses import dataclass, replace

from ..langs import (
    CJK, CJK_PHRASE_START, FUNC_END, TRAILING_PUNCT, cps_limit, display_chars,
    is_cjk_script,
)
from .transcript import normalize_words

PRESETS = {
    "standard": {
        "max_chars": 42, "max_lines": 2, "max_duration_ms": 6000,
        "pause_ms": 250, "cps_latin": 20.0, "cps_cjk": 9.0,
        "balance_weight": 0.35,
    },
    "compact-social": {
        "max_chars": 30, "max_lines": 2, "max_duration_ms": 4000,
        "pause_ms": 180, "cps_latin": 18.0, "cps_cjk": 8.0,
        "balance_weight": 0.45,
    },
    "relaxed-reading": {
        "max_chars": 38, "max_lines": 2, "max_duration_ms": 7000,
        "pause_ms": 350, "cps_latin": 15.0, "cps_cjk": 7.0,
        "balance_weight": 0.4,
    },
}

SENTENCE_END = ".!?。！？…；;"
CLAUSE_END = ",，:：、—–-"
NO_SPACE_START = ".,!?;:%)]}>，。！？；：、）】」』》”’…"
NO_SPACE_AFTER = "，。！？；：、）】」』》”’…（([【「『《“‘"
CJK_LINE_END_BAD = set("的了是和也都就而但因与及中时后前里上下们这那过")
OPEN_PUNCT = "（([【「『《“‘"
CLOSE_PUNCT = "）)]】」』》”’，。！？；：、,.!?;:"


@dataclass(frozen=True)
class SegmentationOptions:
    preset: str = "standard"
    max_chars: int = 42
    max_lines: int = 2
    max_duration_ms: int = 6000
    min_duration_ms: int = 800
    linger_ms: int = 400
    gap_ms: int = 0
    pause_ms: int = 250
    cps_latin: float = 20.0
    cps_cjk: float = 9.0
    balance_weight: float = 0.35
    max_words: int = 40
    min_chars: int = 0

    @classmethod
    def from_settings(cls, settings=None, preset=None, overrides=None):
        from ..project.model import default_settings
        settings = settings or default_settings()
        base_preset = preset or (settings.get("captions") or {}).get(
            "preset") or "standard"
        if base_preset not in PRESETS:
            base_preset = "standard"
        data = dict(PRESETS[base_preset])
        timing = settings.get("timing") or {}
        captions = settings.get("captions") or {}
        defaults = default_settings()
        data["min_duration_ms"] = int(timing.get("min_dur_ms", 800))
        data["linger_ms"] = int(timing.get("linger_ms", 400))
        data["gap_ms"] = int(timing.get("gap_ms", 0))
        if captions.get("max_primary", 42) != defaults["captions"]["max_primary"]:
            data["max_chars"] = int(captions["max_primary"])
        if captions.get("max_lines", 2) != defaults["captions"]["max_lines"]:
            data["max_lines"] = int(captions["max_lines"])
        data["min_chars"] = int(captions.get("min_len", 18) or 0)
        data["preset"] = base_preset
        if overrides:
            for key, value in overrides.items():
                if value is not None and key in cls.__dataclass_fields__:
                    data[key] = value
        return cls(**data)

    def as_dict(self):
        return {
            "preset": self.preset, "max_chars": self.max_chars,
            "max_lines": self.max_lines,
            "max_duration_ms": self.max_duration_ms,
            "min_duration_ms": self.min_duration_ms,
            "linger_ms": self.linger_ms, "gap_ms": self.gap_ms,
            "pause_ms": self.pause_ms, "cps_latin": self.cps_latin,
            "cps_cjk": self.cps_cjk, "balance_weight": self.balance_weight,
        }


def _cjk_word(text):
    return bool(CJK.search(text or ""))


def join_word_texts(words):
    out = ""
    for word in words:
        text = (word.get("text") if isinstance(word, dict) else str(word)) or ""
        text = text.strip()
        if not text:
            continue
        if not out:
            out = text
        elif text[0] in NO_SPACE_START or out[-1] in NO_SPACE_AFTER:
            out += text
        elif CJK.match(text[0]) and CJK.match(out[-1]):
            out += text
        else:
            out += " " + text
    return out


def _is_cjk_text(text):
    return is_cjk_script([text])


def _line_units(text, is_cjk):
    if is_cjk:
        units = []
        pending_open = ""
        for ch in text:
            if ch in OPEN_PUNCT:
                pending_open += ch
                continue
            if ch in CLOSE_PUNCT and units and not pending_open:
                units[-1] += ch
                continue
            units.append(pending_open + ch)
            pending_open = ""
        if pending_open:
            if units:
                units[-1] += pending_open
            else:
                units.append(pending_open)
        return units, ""
    words = text.split()
    return words, " "


def _wrap_lines(text, max_chars, max_lines, is_cjk):
    """Return (lines, overflow, balance_cost, line_count) with balanced lines."""
    text = str(text or "")
    if not text:
        return [""], 0, 0.0, 1
    units, sep = _line_units(text, is_cjk)
    if not units:
        return [""], 0, 0.0, 1
    if len(text) <= max_chars:
        return [text], 0, 0.0, 1

    # DP over lines: cost is overflow penalty + squared unused width (balanced).
    inf = float("inf")
    dp = [[inf] * (len(units) + 1) for _ in range(max_lines + 1)]
    prev = [[None] * (len(units) + 1) for _ in range(max_lines + 1)]
    dp[0][0] = 0.0
    for lines in range(1, max_lines + 1):
        for i in range(1, len(units) + 1):
            # Try last line units[j:i], quickly stopping after passing max_chars.
            j = i - 1
            while j >= 0:
                if dp[lines - 1][j] == inf:
                    j -= 1
                    continue
                line = sep.join(units[j:i])
                length = len(line)
                if length > max_chars:
                    # A line over width is allowed only for a single long unit;
                    # multi-unit overflow is always worse than another line.
                    if i - j > 1:
                        break
                    overflow = length - max_chars
                    cost = dp[lines - 1][j] + 1000.0 + overflow * 50.0
                else:
                    unused = max_chars - length
                    cost = dp[lines - 1][j] + (unused * unused) * 0.01
                if cost < dp[lines][i] - 1e-9:
                    dp[lines][i] = cost
                    prev[lines][i] = j
                j -= 1
    best_lines = None
    best_cost = inf
    for lines in range(1, max_lines + 1):
        if dp[lines][len(units)] < best_cost - 1e-9:
            best_cost = dp[lines][len(units)]
            best_lines = lines
    if best_lines is None:
        # More text than max_lines can hold: greedy fallback, report overflow.
        out, cur = [], ""
        for unit in units:
            addition = unit if not cur else cur + sep + unit
            if cur and len(addition) > max_chars:
                out.append(cur)
                cur = unit
            else:
                cur = addition
        if cur:
            out.append(cur)
        overflow = sum(max(0, len(line) - max_chars) for line in out)
        balance = sum((max_chars - min(len(line), max_chars)) ** 2 for line in out)
        return out, overflow, balance, len(out)
    # Reconstruct lines.
    lines_out = []
    i = len(units)
    count = best_lines
    while count > 0:
        j = prev[count][i]
        lines_out.append(sep.join(units[j:i]))
        i = j
        count -= 1
    lines_out.reverse()
    lines_out = [line for line in lines_out if line != ""]
    overflow = sum(max(0, len(line) - max_chars) for line in lines_out)
    balance = sum((max_chars - min(len(line), max_chars)) ** 2
                  for line in lines_out)
    return lines_out or [text], overflow, balance, len(lines_out)


def _break_cost(words, index, opts, cjk_mode):
    if index <= 0 or index >= len(words):
        return 0.0
    prev = words[index - 1]
    nxt = words[index]
    ptext = prev["text"].rstrip()
    last_char = ptext[-1:] if ptext else ""
    gap = max(0, nxt["start_ms"] - prev["end_ms"])
    cost = 0.0
    if last_char in SENTENCE_END:
        cost += 0.0
    elif last_char in CLAUSE_END:
        cost += 0.65
    elif gap >= opts.pause_ms:
        cost += 0.85
    else:
        cost += 3.2
    if gap >= opts.pause_ms:
        cost = max(0.0, cost - 0.35)
    if not cjk_mode and last_char not in SENTENCE_END:
        token = ptext.rstrip(TRAILING_PUNCT).lower()
        if token in FUNC_END:
            cost += 4.0
    else:
        if last_char in CJK_LINE_END_BAD:
            cost += 2.0
        if any(nxt["text"].startswith(p) for p in CJK_PHRASE_START):
            cost += 0.8
    return max(0.0, cost)


def _group_metrics(words, start_i, end_i, opts, cjk_mode):
    group = words[start_i:end_i]
    text = join_word_texts(group)
    start = group[0]["start_ms"]
    end = group[-1]["end_ms"]
    dur = max(1, end - start)
    is_cjk = cjk_mode or _is_cjk_text(text)
    limit = opts.cps_cjk if is_cjk else opts.cps_latin
    lines, overflow, balance, line_count = _wrap_lines(
        text, opts.max_chars, opts.max_lines, is_cjk)
    display = display_chars(text)
    # Reading speed is judged with the linger/min-duration breathing room the
    # post-timing pass gives a cue; otherwise a single 100 ms word looks
    # impossibly fast and sentences get merged just to lower CPS.
    effective_dur = max(dur + max(0, opts.linger_ms), opts.min_duration_ms)
    cps = display / (effective_dur / 1000.0)
    cost = 0.0
    if overflow:
        cost += 25.0 + overflow * 12.0
    if line_count > opts.max_lines:
        cost += (line_count - opts.max_lines) * 18.0
    if line_count > 1:
        cost += 0.6
    cost += opts.balance_weight * (balance / max(1.0, opts.max_chars ** 2))
    # A cue that swallows an internal sentence/clause boundary should usually
    # be split; keep sentences together only when the extra cue would be worse.
    internal_sentences = sum(
        1 for item in group[:-1]
        if (item.get("text") or "").rstrip()[-1:] in SENTENCE_END)
    internal_clauses = sum(
        1 for item in group[:-1]
        if (item.get("text") or "").rstrip()[-1:] in CLAUSE_END)
    cost += internal_sentences * 2.6 + internal_clauses * 0.55
    if cps > limit:
        cost += 2.5 + (cps - limit) * 1.8
    if dur < opts.min_duration_ms:
        cost += 1.8 * (opts.min_duration_ms - dur) / max(1, opts.min_duration_ms)
    if dur > opts.max_duration_ms:
        cost += 3.2 * (dur - opts.max_duration_ms) / max(1, opts.max_duration_ms)
    if opts.min_chars and display < opts.min_chars and display < 8:
        cost += 0.3 * (8 - display)
    return {
        "text": text, "lines": lines, "start_ms": start, "end_ms": end,
        "duration_ms": dur, "cps": cps, "limit": limit, "is_cjk": is_cjk,
        "overflow": overflow, "line_count": line_count, "cost": cost,
        "display_chars": display,
    }


def _reason_for(words, group_words, opts, metrics, next_word):
    last = group_words[-1]["text"].rstrip() if group_words else ""
    if last[-1:] in SENTENCE_END:
        return "sentence"
    if last[-1:] in CLAUSE_END:
        return "clause"
    if next_word is not None:
        gap = next_word["start_ms"] - group_words[-1]["end_ms"]
        if gap >= opts.pause_ms:
            return "pause"
    if metrics["line_count"] > 1 or metrics["overflow"]:
        return "line-length"
    if metrics["duration_ms"] > opts.max_duration_ms:
        return "duration"
    return "length"


def _post_timing(groups, opts, media_duration_ms=None):
    """Apply linger/min-duration after grouping without moving neighbours."""
    out = []
    for index, group in enumerate(groups):
        metrics = group["metrics"]
        start = metrics["start_ms"]
        raw_end = metrics["end_ms"]
        next_start = (groups[index + 1]["metrics"]["start_ms"]
                      if index + 1 < len(groups) else None)
        end = raw_end + max(0, opts.linger_ms)
        if next_start is not None:
            cap = next_start
            if opts.gap_ms > 0 and next_start - opts.gap_ms >= raw_end:
                cap = next_start - opts.gap_ms
            end = min(end, cap)
        min_end = start + max(0, opts.min_duration_ms)
        if end < min_end:
            target = min_end
            if next_start is not None:
                target = min(target, next_start)
            end = max(end, target)
        if next_start is not None and end > next_start:
            end = next_start
        if end <= start:
            end = start + 1
            if next_start is not None and end > next_start:
                end = next_start
        if media_duration_ms and end > media_duration_ms and media_duration_ms > start:
            end = media_duration_ms
        group["end_ms"] = int(end)
        group["start_ms"] = int(start)
        out.append(group)
    return out


def segment_words(words, options=None, media_duration_ms=None):
    """Group word timings into caption proposals plus segmentation issues.

    Returns ``{"proposals": [...], "issues": [...], "options": ...}``.
    """
    opts = options or SegmentationOptions()
    if not isinstance(opts, SegmentationOptions):
        opts = SegmentationOptions(**dict(opts))
    prepared = normalize_words(words)
    if not prepared:
        return {"proposals": [], "issues": [],
                "options": opts.as_dict(), "word_count": 0}
    cjk_mode = is_cjk_script([w["text"] for w in prepared])
    n = len(prepared)

    # Precompute at least the start prefix join? Group costs are computed on
    # demand; the candidate window is bounded by duration/chars/max_words.
    inf = float("inf")
    dp = [inf] * (n + 1)
    prev = [None] * (n + 1)
    dp[0] = 0.0
    for i in range(n):
        if dp[i] == inf:
            continue
        break_cost = _break_cost(prepared, i, opts, cjk_mode)
        max_j = min(n, i + opts.max_words)
        chars = 0
        for j in range(i + 1, max_j + 1):
            word = prepared[j - 1]
            chars += len(word["text"]) + (0 if cjk_mode else 1)
            if j - i > 1:
                dur = word["end_ms"] - prepared[i]["start_ms"]
                if dur > opts.max_duration_ms * 2.5 and \
                        chars > opts.max_chars * opts.max_lines * 2:
                    break
            metrics = _group_metrics(prepared, i, j, opts, cjk_mode)
            cost = dp[i] + break_cost + metrics["cost"]
            # Deterministic tie-break: prefer the longer first group? Keep the
            # smaller predecessor index so reconstructing is stable.
            if cost < dp[j] - 1e-9:
                dp[j] = cost
                prev[j] = i
    # Reconstruct groups.
    groups = []
    cursor = n
    while cursor > 0:
        start = prev[cursor]
        if start is None:
            start = cursor - 1
        metrics = _group_metrics(prepared, start, cursor, opts, cjk_mode)
        groups.append({
            "start_index": start, "end_index": cursor,
            "words": prepared[start:cursor], "metrics": metrics,
        })
        cursor = start
    groups.reverse()
    _post_timing(groups, opts, media_duration_ms)
    proposals = []
    issues = []
    for index, group in enumerate(groups):
        gwords = group["words"]
        metrics = group["metrics"]
        next_word = prepared[group["end_index"]] \
            if group["end_index"] < n else None
        reason = _reason_for(prepared, gwords, opts, metrics, next_word)
        lines = metrics["lines"]
        text = "\n".join(lines)
        words_out = []
        for word in gwords:
            item = {"text": word["text"], "start_ms": word["start_ms"],
                    "end_ms": word["end_ms"]}
            if "confidence" in word:
                item["confidence"] = word["confidence"]
            words_out.append(item)
        confidences = [w["confidence"] for w in gwords
                       if isinstance(w.get("confidence"), (int, float))]
        proposal = {
            "start_ms": group["start_ms"],
            "end_ms": group["end_ms"],
            "text": text,
            "words": words_out,
            "reason": reason,
            "source": "transcription",
        }
        if confidences:
            proposal["confidence"] = sum(confidences) / len(confidences)
        proposals.append(proposal)
        metric = _group_metrics(prepared, group["start_index"],
                                group["end_index"], opts, cjk_mode)
        actual_dur = max(1, group["end_ms"] - group["start_ms"])
        actual_cps = metric["display_chars"] / (actual_dur / 1000.0)
        if metric["overflow"] or any(len(line) > opts.max_chars for line in lines):
            issues.append({"cue_index": index, "code": "over-limit",
                           "label": "%d chars" % max(len(l) for l in lines)})
        if actual_cps > metric["limit"]:
            issues.append({"cue_index": index, "code": "reading-speed",
                           "label": "%.0f cps" % actual_cps})
        if actual_dur + 1e-6 < opts.min_duration_ms:
            issues.append({"cue_index": index, "code": "too-short",
                           "label": "%.2fs" % (actual_dur / 1000.0)})
    return {
        "proposals": proposals,
        "issues": issues,
        "options": opts.as_dict(),
        "word_count": len(prepared),
        "source": "transcription",
    }


def segment_transcript(transcript, options=None):
    words = transcript.get("words") if isinstance(transcript, dict) else transcript
    media_duration = transcript.get("duration_ms") if isinstance(transcript, dict) else None
    return segment_words(words or [], options, media_duration_ms=media_duration)


def preset_names():
    return tuple(PRESETS)
