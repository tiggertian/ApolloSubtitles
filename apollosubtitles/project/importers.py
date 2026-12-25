"""Import subtitle files (SRT/VTT/ASS) as caption tracks."""

import os
import re

from ..errors import ScriptError
from ..timings import parse_srt, parse_vtt
from .model import new_cue, new_id

ASS_PREFIX = re.compile(r"^Dialogue\s*:\s*(.*)$", re.IGNORECASE)


def _ass_time(value):
    m = re.match(r"^\s*(\d+):(\d{2}):(\d{2})[.:](\d{2})\s*$", value or "")
    if not m:
        return None
    h, mi, se, cs = (int(x) for x in m.groups())
    return h * 3600 + mi * 60 + se + cs / 100.0


def _parse_ass(path):
    with open(path, encoding="utf-8-sig") as handle:
        text = handle.read()
    cues = []
    in_events = False
    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith("["):
            in_events = line.lower() == "[events]"
            continue
        if not in_events:
            continue
        m = ASS_PREFIX.match(line)
        if not m:
            continue
        parts = m.group(1).split(",", 9)
        if len(parts) < 10:
            continue
        start, end = _ass_time(parts[1]), _ass_time(parts[2])
        body = parts[9]
        body = body.replace("\\N", "\n").replace("\\n", "\n")
        body = body.replace("\\{", "{").replace("\\}", "}")
        body = re.sub(r"\{[^}]*\}", "", body).strip()
        if start is not None and end is not None and end > start and body:
            cues.append((start, end, body))
    return cues


def import_subtitle_cues(path):
    """Return (cues, format) from an SRT, VTT or ASS file."""
    path = os.path.abspath(os.path.expanduser(str(path or "")))
    if not os.path.isfile(path):
        raise ScriptError("Subtitle file not found: %s" % path)
    ext = os.path.splitext(path)[1].lower()
    if ext == ".ass" or ext == ".ssa":
        units = _parse_ass(path)
        fmt = "ass"
    elif ext == ".vtt":
        units, _ = parse_vtt(path)
        fmt = "vtt"
    elif ext == ".srt":
        units, _ = parse_srt(path)
        fmt = "srt"
    else:
        raise ScriptError("Unsupported subtitle format: %s" % ext)
    cues = []
    for start, end, text in units:
        start_ms = int(round(start * 1000))
        end_ms = int(round(end * 1000))
        if end_ms <= start_ms:
            end_ms = start_ms + 1
        cues.append(new_cue(start_ms, end_ms, text, provenance="import"))
    if not cues:
        raise ScriptError("No cues found in %s" % os.path.basename(path))
    cues.sort(key=lambda c: (c["start_ms"], c["end_ms"]))
    # Reject overlaps on import rather than creating an invalid document.
    for i in range(1, len(cues)):
        if cues[i]["start_ms"] < cues[i - 1]["end_ms"]:
            cues[i]["start_ms"] = cues[i - 1]["end_ms"]
            if cues[i]["end_ms"] <= cues[i]["start_ms"]:
                cues[i]["end_ms"] = cues[i]["start_ms"] + 1
    return cues, fmt
