"""Validated, invertible semantic operations on an Apollo project.

Every operation mutates the project in place and returns an inverse change
list. The inverse only snapshots the values that changed (usually one cue),
so history does not keep a full copy of the project for each edit.
"""

import copy

from .errors import OperationError, ProjectError
from .model import (
    LANGUAGE_RE, PROVENANCES, SEGMENT_PRESETS, find_cue, find_track,
    new_cue, new_id, new_style_id, new_track as make_track, require_track,
    touch_project, validate_project, validate_settings, settings_to_options,
)
from ..langs import CJK, FUNC_END, TRAILING_PUNCT


def _ms(value, label):
    if isinstance(value, bool):
        raise OperationError("%s must be an integer number of milliseconds" % label)
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    raise OperationError("%s must be an integer number of milliseconds" % label)


def _validate_words(words):
    if words is None:
        return []
    if not isinstance(words, list):
        raise OperationError("Cue words must be a list.")
    out = []
    prev_end = None
    for index, word in enumerate(words):
        if not isinstance(word, dict):
            raise OperationError("Word %d is malformed." % (index + 1))
        text = word.get("text")
        if not isinstance(text, str) or not text.strip():
            raise OperationError("Word %d needs text." % (index + 1))
        ws = _ms(word.get("start_ms"), "word start_ms")
        we = _ms(word.get("end_ms"), "word end_ms")
        if ws < 0 or we <= ws:
            raise OperationError("Word %d has an invalid time range." % (index + 1))
        if prev_end is not None and ws < prev_end:
            raise OperationError("Words overlap or are out of order.")
        item = {"text": text, "start_ms": ws, "end_ms": we}
        for key in ("confidence", "speaker"):
            if key in word and word[key] is not None:
                item[key] = word[key]
        out.append(item)
        prev_end = we
    return out


def _validate_cues(project, cues):
    duration = (project.get("media") or {}).get("duration_ms")
    if not isinstance(cues, list):
        raise OperationError("Track cues must be a list.")
    seen = set()
    prev_end = None
    for cue in cues:
        if not isinstance(cue, dict):
            raise OperationError("A cue must be an object.")
        cid = cue.get("id")
        if not isinstance(cid, str) or not cid:
            raise OperationError("Every cue needs an id.")
        if cid in seen:
            raise OperationError("Duplicate cue id: %s" % cid)
        seen.add(cid)
        start = cue.get("start_ms")
        end = cue.get("end_ms")
        if isinstance(start, bool) or not isinstance(start, int) \
                or isinstance(end, bool) or not isinstance(end, int):
            raise OperationError("Cue times must be integer milliseconds.")
        if start < 0:
            raise OperationError("A cue cannot start before zero.")
        if end <= start:
            raise OperationError("A cue's end must be after its start.")
        if duration and end > duration:
            raise OperationError(
                "Cue %s ends after the media duration (%.3fs > %.3fs)."
                % (cid, end / 1000.0, duration / 1000.0))
        if not isinstance(cue.get("text"), str):
            raise OperationError("Cue %s has no text." % cid)
        if cue.get("provenance", "transcription") not in PROVENANCES:
            raise OperationError("Cue %s has an unknown provenance." % cid)
        cue["words"] = _validate_words(cue.get("words"))
        if prev_end is not None and start < prev_end:
            raise OperationError(
                "Cues would overlap or leave order near %s (%.3fs < %.3fs)."
                % (cid, start / 1000.0, prev_end / 1000.0))
        prev_end = end


def _snapshot(path, value):
    return {"path": list(path), "value": copy.deepcopy(value)}


def _inverse(*snapshots):
    return {"changes": list(snapshots)}


def _get_path(project, path):
    node = project
    for key in path:
        node = node[key]
    return node


def _set_path(project, path, value):
    if len(path) == 1:
        project[path[0]] = value
        return
    parent = _get_path(project, path[:-1])
    parent[path[-1]] = value


def apply_inverse(project, inverse):
    """Apply an inverse change list (used by undo)."""
    for change in inverse.get("changes") or []:
        _set_path(project, change["path"], copy.deepcopy(change["value"]))
    validate_project(project)
    return project


def _track_index(project, track_id):
    for index, track in enumerate(project.get("tracks") or []):
        if track.get("id") == track_id:
            return index
    raise OperationError("Unknown track: %s" % track_id)


def _cue_index(track, cue_id):
    index, cue = find_cue(track, cue_id)
    if index is None:
        raise OperationError("Unknown cue: %s" % cue_id)
    return index, cue


def _propagate_timings_cue(cue):
    """Cue shape already validated; nothing else needed on the cue itself."""
    return cue


def execute(project, operation):
    """Apply a semantic operation.

    Returns ``{"result": ..., "inverse": ..., "op": normalized_op,
    "changed": bool}``. The project is always left valid; rejected operations
    raise :class:`OperationError` before changing anything.
    """
    if not isinstance(operation, dict):
        raise OperationError("Operation must be an object.")
    op = copy.deepcopy(operation)
    kind = str(op.get("type") or op.get("op") or "").strip()
    if not kind:
        raise OperationError("Operation is missing its type.")
    op["type"] = kind
    handler = _HANDLERS.get(kind)
    if not handler:
        raise OperationError("Unknown operation: %s" % kind)
    try:
        result, inverse, changed = handler(project, op)
    except OperationError:
        raise
    except ProjectError as exc:
        raise OperationError(str(exc)) from exc
    if changed:
        touch_project(project)
    return {"result": result, "inverse": inverse, "op": op, "changed": changed}


# ----------------------------------------------------------------- cue edits
def _op_update_cue(project, op):
    tie = _track_index(project, op.get("track_id"))
    track = project["tracks"][tie]
    cie, old = _cue_index(track, op.get("cue_id"))
    patch = op.get("patch")
    if patch is None:
        patch = {k: op[k] for k in
                 ("text", "start_ms", "end_ms", "words", "speaker",
                  "provenance", "confidence", "review", "source_id")
                 if k in op}
    if not isinstance(patch, dict):
        raise OperationError("Cue patch must be an object.")
    allowed = {"text", "start_ms", "end_ms", "words", "speaker",
               "provenance", "confidence", "review", "source_id"}
    unknown = set(patch) - allowed
    if unknown:
        raise OperationError("Unknown cue field(s): %s"
                             % ", ".join(sorted(unknown)))
    new = copy.deepcopy(old)
    touched = False
    for key, value in patch.items():
        if key == "text":
            if not isinstance(value, str) or (value != "" and not value.strip()):
                raise OperationError("Cue text cannot be blank space.")
            if value != new.get("text"):
                touched = True
            new["text"] = value
        elif key in ("start_ms", "end_ms"):
            value = _ms(value, key)
            if value != new.get(key):
                touched = True
            new[key] = value
        elif key == "words":
            value = _validate_words(value)
            if value != new.get("words", []):
                touched = True
            new["words"] = value
        elif key == "speaker":
            new["speaker"] = value
        elif key == "confidence":
            new["confidence"] = value
        elif key == "source_id":
            if value is None:
                new.pop("source_id", None)
            else:
                new["source_id"] = value
        elif key == "review":
            if value is None:
                new.pop("review", None)
            else:
                new["review"] = copy.deepcopy(value)
        elif key == "provenance":
            if value not in PROVENANCES:
                raise OperationError("Unknown provenance: %s" % value)
            new["provenance"] = value
    if touched:
        if "provenance" not in patch:
            new["provenance"] = "edited"
        new["edited"] = True
        # A manual edit resolves any pending review flag unless explicitly set.
        if "review" not in patch:
            new.pop("review", None)
    if new == old:
        return {"cue": copy.deepcopy(old)}, _inverse(), False
    cues = copy.deepcopy(track["cues"])
    cues[cie] = new
    _validate_cues(project, cues)
    track["cues"] = cues
    return (
        {"cue": copy.deepcopy(new)},
        _inverse(_snapshot(["tracks", tie, "cues", cie], old)),
        True,
    )


def _op_insert_cue(project, op):
    tie = _track_index(project, op.get("track_id"))
    track = project["tracks"][tie]
    cue_id = op.get("cue_id") or new_id("cue")
    if find_cue(track, cue_id)[1] is not None:
        raise OperationError("Duplicate cue id: %s" % cue_id)
    start = _ms(op.get("start_ms"), "start_ms")
    end = _ms(op.get("end_ms"), "end_ms")
    text = op.get("text")
    if not isinstance(text, str) or not text.strip():
        raise OperationError("Cue text cannot be empty.")
    provenance = op.get("provenance") or "edited"
    if provenance not in PROVENANCES:
        raise OperationError("Unknown provenance: %s" % provenance)
    cue = {
        "id": cue_id,
        "start_ms": start,
        "end_ms": end,
        "text": text,
        "words": _validate_words(op.get("words") or []),
        "speaker": op.get("speaker"),
        "provenance": provenance,
        "edited": bool(op.get("edited", provenance == "edited")),
    }
    if op.get("source_id"):
        cue["source_id"] = op["source_id"]
    if op.get("confidence") is not None:
        cue["confidence"] = op["confidence"]
    cues = copy.deepcopy(track["cues"])
    index = op.get("index")
    if index is not None:
        if isinstance(index, bool) or not isinstance(index, int) \
                or not 0 <= index <= len(cues):
            raise OperationError("Insert index is out of range.")
        cues.insert(index, cue)
    else:
        index = 0
        while index < len(cues) and cues[index]["start_ms"] <= start:
            index += 1
        # If the new cue shares a time with an existing cue, prefer the gap
        # before/after based on exact ordering; validation below catches overlap.
        cues.insert(index, cue)
    _validate_cues(project, cues)
    old = copy.deepcopy(track["cues"])
    track["cues"] = cues
    op["cue_id"] = cue_id
    return (
        {"cue_id": cue_id, "cue": copy.deepcopy(cue)},
        _inverse(_snapshot(["tracks", tie, "cues"], old)),
        True,
    )


def _op_delete_cues(project, op):
    tie = _track_index(project, op.get("track_id"))
    track = project["tracks"][tie]
    ids = op.get("cue_ids")
    if ids is None:
        ids = [op.get("cue_id")]
    if not isinstance(ids, list) or not ids:
        raise OperationError("Choose at least one cue to delete.")
    ids = list(dict.fromkeys(ids))
    for cid in ids:
        _cue_index(track, cid)
    old = copy.deepcopy(track["cues"])
    track["cues"] = [c for c in old if c["id"] not in set(ids)]
    _validate_cues(project, track["cues"])
    return (
        {"deleted": ids},
        _inverse(_snapshot(["tracks", tie, "cues"], old)),
        True,
    )


def _join_word_texts(words):
    out = ""
    for index, word in enumerate(words):
        text = word["text"].strip()
        if not text:
            continue
        if index and not out:
            out = text
            continue
        if not out:
            out = text
            continue
        prev = out[-1]
        if CJK.match(text[0]) and CJK.match(prev):
            out += text
        elif text[0] in ".,!?;:%)]}" or text[0] in "，。！？；：、）】」』":
            out += text
        else:
            out += " " + text
    return out


def _split_text(cue, at_ms, char_index, left_text, right_text):
    if left_text is not None or right_text is not None:
        left = str(left_text or "").strip()
        right = str(right_text or "").strip()
        if not left or not right:
            raise OperationError("Both halves of a split cue need text.")
        return left, right
    text = cue.get("text") or ""
    if char_index is not None:
        if isinstance(char_index, bool) or not isinstance(char_index, int) \
                or not 0 < char_index < len(text):
            raise OperationError("Split character index is out of range.")
        left, right = text[:char_index].strip(), text[char_index:].strip()
        if not left or not right:
            raise OperationError("Split would leave an empty half.")
        return left, right
    duration = cue["end_ms"] - cue["start_ms"]
    ratio = (at_ms - cue["start_ms"]) / float(duration) if duration else 0.5
    ratio = min(max(ratio, 0.05), 0.95)
    target = int(round(len(text) * ratio))
    # Prefer splitting at a whitespace boundary near the proportional point.
    best = None
    for i, ch in enumerate(text):
        if ch.isspace():
            if best is None or abs(i - target) < abs(best - target):
                best = i
    if best is not None:
        left, right = text[:best].strip(), text[best:].strip()
    else:
        left, right = text[:target].strip(), text[target:].strip()
    if not left or not right:
        raise OperationError("Split would leave an empty half; give left_text/right_text.")
    return left, right


def _op_split_cue(project, op):
    tie = _track_index(project, op.get("track_id"))
    track = project["tracks"][tie]
    cie, old = _cue_index(track, op.get("cue_id"))
    words = copy.deepcopy(old.get("words") or [])
    word_index = op.get("word_index")
    at_ms = op.get("at_ms")
    if at_ms is not None:
        at_ms = _ms(at_ms, "at_ms")
    if word_index is not None:
        if isinstance(word_index, bool) or not isinstance(word_index, int):
            raise OperationError("word_index must be an integer.")
        if not words:
            raise OperationError("This cue has no word timings to split at.")
        if not 1 <= word_index < len(words):
            raise OperationError("word_index must fall inside the cue's words.")
        left_words, right_words = words[:word_index], words[word_index:]
        boundary = left_words[-1]["end_ms"]
        if at_ms is None:
            at_ms = right_words[0]["start_ms"]
        if not old["start_ms"] < at_ms < old["end_ms"]:
            at_ms = right_words[0]["start_ms"]
    else:
        left_words, right_words = [], []
    if at_ms is None:
        raise OperationError("Split needs at_ms or word_index.")
    at_ms = _ms(at_ms, "at_ms")
    if not old["start_ms"] < at_ms < old["end_ms"]:
        raise OperationError("Split time must fall inside the cue.")
    left_text, right_text = _split_text(
        old, at_ms, op.get("char_index"), op.get("left_text"),
        op.get("right_text"))
    new_id_value = op.get("new_cue_id") or new_id("cue")
    if find_cue(track, new_id_value)[1] is not None:
        raise OperationError("Duplicate split cue id: %s" % new_id_value)
    left = copy.deepcopy(old)
    left["end_ms"] = at_ms
    left["text"] = left_text
    left["words"] = left_words
    left["provenance"] = "edited"
    left["edited"] = True
    left.pop("review", None)
    right = {
        "id": new_id_value,
        "start_ms": at_ms,
        "end_ms": old["end_ms"],
        "text": right_text,
        "words": right_words,
        "speaker": old.get("speaker"),
        "provenance": "edited",
        "edited": True,
    }
    if old.get("source_id"):
        right["source_id"] = old["source_id"]
    cues = copy.deepcopy(track["cues"])
    cues[cie:cie + 1] = [left, right]
    _validate_cues(project, cues)
    old_cues = copy.deepcopy(track["cues"])
    track["cues"] = cues
    op["new_cue_id"] = new_id_value
    return (
        {"cue_id": old["id"], "new_cue_id": new_id_value},
        _inverse(_snapshot(["tracks", tie, "cues"], old_cues)),
        True,
    )


def _merge_separator(left, right):
    if CJK.match(left[-1:]) and CJK.match(right[:1]):
        return ""
    return " "


def _op_merge_cues(project, op):
    tie = _track_index(project, op.get("track_id"))
    track = project["tracks"][tie]
    ids = op.get("cue_ids")
    if ids is None:
        ids = [op.get("cue_id"), op.get("next_cue_id")]
    if not isinstance(ids, list) or len(ids) != 2 or not all(ids):
        raise OperationError("Merge needs two adjacent cue ids.")
    first_index, first = _cue_index(track, ids[0])
    second_index, second = _cue_index(track, ids[1])
    if abs(first_index - second_index) != 1:
        raise OperationError("Only adjacent cues can be merged.")
    if first_index > second_index:
        first_index, second_index = second_index, first_index
        first, second = second, first
    if second["start_ms"] != first["end_ms"]:
        # Allow merging cues with a gap; timings span both cues. Cues between
        # don't exist because they are adjacent in the ordered list.
        pass
    left = first.get("text") or ""
    right = second.get("text") or ""
    text = op.get("text")
    if text is None:
        sep = _merge_separator(left, right)
        text = left + (sep if left and right else "") + right
    if not isinstance(text, str) or not text.strip():
        raise OperationError("Merged cue text cannot be empty.")
    words = copy.deepcopy(first.get("words") or []) + \
        copy.deepcopy(second.get("words") or [])
    merged = copy.deepcopy(first)
    merged["end_ms"] = second["end_ms"]
    merged["text"] = text
    merged["words"] = words
    merged["provenance"] = "edited"
    merged["edited"] = True
    merged.pop("review", None)
    if any(w.get("start_ms") is not None for w in words):
        # Ensure concatenated words remain ordered; if they conflict, keep the
        # cue text and timings without word timings when unavoidable.
        prev = None
        conflict = False
        for word in words:
            if prev is not None and word.get("start_ms", 0) < prev:
                conflict = True
                break
            prev = word.get("end_ms", 0)
        if conflict:
            merged["words"] = []
    cues = copy.deepcopy(track["cues"])
    cues[first_index:second_index + 1] = [merged]
    _validate_cues(project, cues)
    old_cues = copy.deepcopy(track["cues"])
    track["cues"] = cues
    return (
        {"cue_id": merged["id"], "removed": [second["id"]]},
        _inverse(_snapshot(["tracks", tie, "cues"], old_cues)),
        True,
    )


def _op_shift_cues(project, op):
    tie = _track_index(project, op.get("track_id"))
    track = project["tracks"][tie]
    ids = op.get("cue_ids")
    if ids is None:
        ids = [op.get("cue_id")]
    if not isinstance(ids, list) or not ids:
        raise OperationError("Choose at least one cue to shift.")
    delta = _ms(op.get("delta_ms"), "delta_ms")
    if delta == 0:
        return {"moved": []}, _inverse(), False
    selected = set(ids)
    cues = copy.deepcopy(track["cues"])
    moved = []
    for cue in cues:
        if cue["id"] in selected:
            cue["start_ms"] += delta
            cue["end_ms"] += delta
            if cue["id"] not in moved:
                moved.append(cue["id"])
            # Shift word timings with the cue too.
            for word in cue.get("words") or []:
                word["start_ms"] += delta
                word["end_ms"] += delta
    missing = selected - {c["id"] for c in track["cues"]}
    if missing:
        raise OperationError("Unknown cue(s): %s" % ", ".join(sorted(missing)))
    if not moved:
        raise OperationError("No cues were moved.")
    _validate_cues(project, cues)
    old = copy.deepcopy(track["cues"])
    track["cues"] = cues
    op["cue_ids"] = moved
    return (
        {"moved": moved, "delta_ms": delta},
        _inverse(_snapshot(["tracks", tie, "cues"], old)),
        True,
    )


def _op_apply_proposals(project, op):
    from ..captions.proposals import reconcile_track
    proposals = op.get("proposals")
    if not isinstance(proposals, list):
        raise OperationError("proposals must be a list.")
    track_id = op.get("track_id")
    created = False
    if track_id is None or (find_track(project, track_id) is None
                            and op.get("create_track")):
        if track_id is not None and find_track(project, track_id) is not None:
            raise OperationError("Track already exists: %s" % track_id)
        old_tracks = copy.deepcopy(project["tracks"])
        track_id = track_id or new_id("trk")
        if find_track(project, track_id) is not None:
            raise OperationError("Duplicate track id: %s" % track_id)
        track = make_track(language=op.get("language") or "en",
                           role=op.get("role") or "primary",
                           name=op.get("name"),
                           style_id=op.get("style_id"),
                           track_id=track_id)
        new_cues, report = reconcile_track(
            [], proposals, selected_range=op.get("range"),
            source=op.get("source"))
        _validate_cues(project, new_cues)
        track["cues"] = new_cues
        project["tracks"].append(track)
        try:
            validate_project(project)
        except ProjectError:
            project["tracks"] = old_tracks
            raise
        op["track_id"] = track_id
        op["create_track"] = True
        return (
            {"track_id": track_id, "report": report},
            _inverse(_snapshot(["tracks"], old_tracks)),
            True,
        )
    tie = _track_index(project, track_id)
    track = project["tracks"][tie]
    new_cues, report = reconcile_track(
        track.get("cues") or [], proposals,
        selected_range=op.get("range"), source=op.get("source"))
    _validate_cues(project, new_cues)
    old_cues = copy.deepcopy(track["cues"])
    track["cues"] = new_cues
    return (
        {"track_id": track_id, "report": report},
        _inverse(_snapshot(["tracks", tie, "cues"], old_cues)),
        True,
    )


# ---------------------------------------------------------------- track ops
def _validate_track_fields(project, patch):
    if "language" in patch:
        language = str(patch["language"] or "").strip()
        if not LANGUAGE_RE.match(language):
            raise OperationError("Invalid language code: %s" % language)
        patch["language"] = language
    if "role" in patch:
        if patch["role"] not in ("primary", "secondary", "translation", "caption"):
            raise OperationError("Unknown track role: %s" % patch["role"])
    if "style_id" in patch and patch["style_id"] is not None:
        if patch["style_id"] not in {s.get("id") for s in project.get("styles") or []}:
            raise OperationError("Unknown style: %s" % patch["style_id"])
    if "name" in patch:
        patch["name"] = str(patch["name"] or "")
    return patch


def _op_add_track(project, op):
    track_id = op.get("track_id") or new_id("trk")
    if find_track(project, track_id):
        raise OperationError("Duplicate track id: %s" % track_id)
    track = make_track(language=op.get("language") or "en",
                       role=op.get("role") or "primary",
                       name=op.get("name"),
                       style_id=op.get("style_id"),
                       track_id=track_id)
    raw_cues = op.get("cues") or []
    if not isinstance(raw_cues, list):
        raise OperationError("Track cues must be a list.")
    cues = []
    for item in raw_cues:
        if not isinstance(item, dict):
            raise OperationError("Each cue must be an object.")
        cue = {
            "id": item.get("id") or new_id("cue"),
            "start_ms": _ms(item.get("start_ms"), "start_ms"),
            "end_ms": _ms(item.get("end_ms"), "end_ms"),
            "text": item.get("text"),
            "words": item.get("words") or [],
            "speaker": item.get("speaker"),
            "provenance": item.get("provenance") or "import",
            "edited": bool(item.get("edited", False)),
        }
        if not isinstance(cue["text"], str):
            raise OperationError("Every cue needs text.")
        for key in ("source_id", "confidence", "review"):
            if key in item and item[key] is not None:
                cue[key] = copy.deepcopy(item[key])
        cues.append(cue)
    track["cues"] = cues
    index = op.get("index")
    if index is not None:
        if isinstance(index, bool) or not isinstance(index, int) \
                or not 0 <= index <= len(project["tracks"]):
            raise OperationError("Track index is out of range.")
    old_tracks = copy.deepcopy(project["tracks"])
    if index is None:
        project["tracks"].append(track)
    else:
        project["tracks"].insert(index, track)
    try:
        validate_project(project)
    except ProjectError:
        project["tracks"] = old_tracks
        raise
    op["track_id"] = track_id
    return (
        {"track_id": track_id, "track": copy.deepcopy(track)},
        _inverse(_snapshot(["tracks"], old_tracks)),
        True,
    )


def _op_update_track(project, op):
    tie = _track_index(project, op.get("track_id"))
    patch = op.get("patch")
    if patch is None:
        patch = {k: op[k] for k in ("language", "role", "name", "style_id")
                 if k in op}
    if not isinstance(patch, dict):
        raise OperationError("Track patch must be an object.")
    allowed = {"language", "role", "name", "style_id"}
    unknown = set(patch) - allowed
    if unknown:
        raise OperationError("Unknown track field(s): %s"
                             % ", ".join(sorted(unknown)))
    patch = _validate_track_fields(project, copy.deepcopy(patch))
    old = copy.deepcopy(project["tracks"][tie])
    if all(old.get(k) == v for k, v in patch.items()):
        return {"track": copy.deepcopy(old)}, _inverse(), False
    project["tracks"][tie].update(patch)
    try:
        validate_project(project)
    except Exception:
        project["tracks"][tie] = old
        raise
    return (
        {"track": copy.deepcopy(project["tracks"][tie])},
        _inverse(_snapshot(["tracks", tie], old)),
        True,
    )


def _op_remove_track(project, op):
    tie = _track_index(project, op.get("track_id"))
    old_tracks = copy.deepcopy(project["tracks"])
    removed = old_tracks.pop(tie)
    project["tracks"] = copy.deepcopy(old_tracks)
    validate_project(project)
    return (
        {"removed": removed["id"]},
        _inverse(_snapshot(["tracks"], old_tracks)),
        True,
    )


# ---------------------------------------------------------------- style ops
from .model import default_style as all_styles_default


def _style_defaults(project, style_id, patch):
    style = copy.deepcopy(all_styles_default())
    style.update(copy.deepcopy(patch or {}))
    style["id"] = style_id
    style["name"] = str(style.get("name") or "Style")
    return style


def _op_add_style(project, op):
    style_id = op.get("style_id") or new_style_id()
    if any(s.get("id") == style_id for s in project["styles"]):
        raise OperationError("Duplicate style id: %s" % style_id)
    style_fields = set(all_styles_default().keys())
    patch = op.get("style") if isinstance(op.get("style"), dict) else {
        k: op[k] for k in style_fields if k in op}
    style = _style_defaults(project, style_id, patch)
    old = copy.deepcopy(project["styles"])
    project["styles"].append(style)
    validate_project(project)
    op["style_id"] = style_id
    return (
        {"style_id": style_id, "style": copy.deepcopy(style)},
        _inverse(_snapshot(["styles"], old)),
        True,
    )


def _op_update_style(project, op):
    style_id = op.get("style_id")
    index = next((i for i, s in enumerate(project["styles"])
                  if s.get("id") == style_id), None)
    if index is None:
        raise OperationError("Unknown style: %s" % style_id)
    patch = op.get("patch")
    if patch is None:
        patch = {k: op[k] for k in set(all_styles_default().keys()) if k in op}
    if not isinstance(patch, dict):
        raise OperationError("Style patch must be an object.")
    if "id" in patch and patch["id"] != style_id:
        raise OperationError("A style's id cannot be changed.")
    old = copy.deepcopy(project["styles"][index])
    updated = copy.deepcopy(old)
    updated.update(copy.deepcopy(patch))
    updated["id"] = style_id
    if updated.get("name") is not None:
        updated["name"] = str(updated["name"])
    if updated == old:
        return {"style": copy.deepcopy(old)}, _inverse(), False
    project["styles"][index] = updated
    validate_project(project)
    return (
        {"style": copy.deepcopy(updated)},
        _inverse(_snapshot(["styles", index], old)),
        True,
    )


def _op_remove_style(project, op):
    style_id = op.get("style_id")
    index = next((i for i, s in enumerate(project["styles"])
                  if s.get("id") == style_id), None)
    if index is None:
        raise OperationError("Unknown style: %s" % style_id)
    if len(project["styles"]) <= 1:
        raise OperationError("Keep at least one style.")
    in_use = [t["id"] for t in project["tracks"]
              if t.get("style_id") == style_id]
    if in_use:
        raise OperationError(
            "Style is in use by track(s): %s" % ", ".join(in_use))
    old = copy.deepcopy(project["styles"])
    del project["styles"][index]
    validate_project(project)
    return (
        {"removed": style_id},
        _inverse(_snapshot(["styles"], old)),
        True,
    )


# ------------------------------------------------------------ project ops
def _deep_merge(base, patch):
    out = copy.deepcopy(base)
    for key, value in (patch or {}).items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _deep_merge(out[key], value)
        else:
            out[key] = copy.deepcopy(value)
    return out


def _op_update_settings(project, op):
    patch = op.get("patch") if isinstance(op.get("patch"), dict) else op.get("settings")
    if not isinstance(patch, dict):
        raise OperationError("Settings patch must be an object.")
    old = copy.deepcopy(project["settings"])
    updated = _deep_merge(old, patch)
    validate_settings(updated)
    if updated == old:
        return {"settings": copy.deepcopy(old)}, _inverse(), False
    project["settings"] = updated
    validate_project(project)
    return (
        {"settings": copy.deepcopy(updated)},
        _inverse(_snapshot(["settings"], old)),
        True,
    )


def _op_rename_project(project, op):
    name = str(op.get("name") or "").strip()
    if not name:
        raise OperationError("Project name cannot be empty.")
    old = project.get("name")
    if name == old:
        return {"name": name}, _inverse(), False
    project["name"] = name
    touch_project(project)
    return (
        {"name": name},
        _inverse(_snapshot(["name"], old)),
        True,
    )


def _op_set_media(project, op):
    from .media import probe_media
    old = copy.deepcopy(project.get("media") or {})
    raw = op.get("media")
    if raw is None:
        raw = {k: op[k] for k in
               ("path", "kind", "name", "duration_ms", "width", "height",
                "fps", "timeline_start_ms", "size", "mtime") if k in op}
    if not isinstance(raw, dict):
        raise OperationError("Media must be an object.")
    if op.get("probe") or (raw.get("path") and set(raw) <= {"path", "timeline_start_ms"}):
        path = raw.get("path")
        try:
            probed = probe_media(path)
        except FileNotFoundError as exc:
            raise OperationError(str(exc))
        probed.update({k: v for k, v in raw.items() if v is not None})
        raw = probed
    media = copy.deepcopy(old)
    media.update(raw)
    project["media"] = media
    try:
        validate_project(project)
    except Exception:
        project["media"] = old
        raise
    return (
        {"media": copy.deepcopy(media)},
        _inverse(_snapshot(["media"], old)),
        True,
    )


def _op_add_source(project, op):
    from .model import new_id as _id
    source = copy.deepcopy(op.get("source") or {
        k: op[k] for k in ("kind", "path", "language", "provider", "model",
                           "created_at", "word_count") if k in op})
    if not isinstance(source, dict) or not source.get("kind"):
        raise OperationError("A source needs a kind.")
    source["id"] = source.get("id") or _id("src")
    if any(s.get("id") == source["id"] for s in project.get("sources") or []):
        raise OperationError("Duplicate source id: %s" % source["id"])
    old = copy.deepcopy(project.get("sources") or [])
    project.setdefault("sources", []).append(source)
    validate_project(project)
    return (
        {"source": copy.deepcopy(source)},
        _inverse(_snapshot(["sources"], old)),
        True,
    )


def _op_remove_source(project, op):
    source_id = op.get("source_id")
    old = copy.deepcopy(project.get("sources") or [])
    kept = [s for s in old if s.get("id") != source_id]
    if len(kept) == len(old):
        raise OperationError("Unknown source: %s" % source_id)
    project["sources"] = kept
    return (
        {"removed": source_id},
        _inverse(_snapshot(["sources"], old)),
        True,
    )


_HANDLERS = {
    "update_cue": _op_update_cue,
    "set_cue": _op_update_cue,
    "insert_cue": _op_insert_cue,
    "delete_cue": _op_delete_cues,
    "delete_cues": _op_delete_cues,
    "split_cue": _op_split_cue,
    "merge_cues": _op_merge_cues,
    "shift_cues": _op_shift_cues,
    "shift_cue": _op_shift_cues,
    "nudge_cues": _op_shift_cues,
    "nudge_cue": _op_shift_cues,
    "apply_proposals": _op_apply_proposals,
    "add_track": _op_add_track,
    "update_track": _op_update_track,
    "remove_track": _op_remove_track,
    "add_style": _op_add_style,
    "update_style": _op_update_style,
    "remove_style": _op_remove_style,
    "update_settings": _op_update_settings,
    "rename_project": _op_rename_project,
    "set_media": _op_set_media,
    "add_source": _op_add_source,
    "remove_source": _op_remove_source,
}
