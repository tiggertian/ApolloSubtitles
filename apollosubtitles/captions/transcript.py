"""Source transcripts with word timings and confidence.

Transcription engines write a JSON file; this module turns it into one
normalized word list that the segmenter (and later translators) can consume.
It never uses engine cue boundaries as caption boundaries.
"""

import json
import os
import re
import time

from ..errors import ScriptError
from ..langs import CJK
from ..timings import load as load_timings
from ..timings import parse_json

WHISPER_SPECIAL = re.compile(r"^\[.*\]$")
PUNCT_ATTACH = set(".,!?;:%)]}>，。！？；：、）】」』》”’…")


def _conf(item, *keys):
    for key in keys:
        value = item.get(key)
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            if 0 <= value <= 1:
                return float(value)
    return None


def _norm_word(text, start, end, confidence=None):
    text = str(text or "").strip()
    if not text:
        return None
    start_ms = int(round(float(start) * 1000)) if not _looks_ms(start) else int(round(float(start)))
    end_ms = int(round(float(end) * 1000)) if not _looks_ms(end) else int(round(float(end)))
    return _norm_word_ms(text, start_ms, end_ms, confidence)


def _looks_ms(value):
    try:
        return float(value) > 100000
    except (TypeError, ValueError):
        return False


def _norm_word_ms(text, start_ms, end_ms, confidence=None):
    text = str(text or "").strip()
    if not text:
        return None
    start_ms = max(0, int(start_ms))
    end_ms = int(end_ms)
    if end_ms <= start_ms:
        end_ms = start_ms + 1
    word = {"text": text, "start_ms": start_ms, "end_ms": end_ms}
    if confidence is not None:
        word["confidence"] = float(confidence)
    return word


def _parse_whisper_cpp(data):
    words = []
    for seg in data.get("transcription") or []:
        if not isinstance(seg, dict):
            continue
        tokens = [t for t in (seg.get("tokens") or []) if isinstance(t, dict)]
        current, cur_start, cur_end, confs = [], None, None, []

        def flush():
            if current and cur_start is not None:
                text = "".join(current).strip()
                word = _norm_word_ms(
                    text, int(round(cur_start * 1000)),
                    int(round(cur_end * 1000)),
                    (sum(confs) / len(confs)) if confs and len(confs) == len(current) else (
                        sum(confs) / len(confs) if confs else None))
                if word:
                    words.append(word)

        for tok in tokens:
            raw = str(tok.get("text") or "")
            piece = raw.strip()
            if not piece or WHISPER_SPECIAL.match(piece):
                continue
            offsets = tok.get("offsets") or {}
            left, right = offsets.get("from"), offsets.get("to")
            if not isinstance(left, (int, float)) or not isinstance(right, (int, float)):
                continue
            if raw[:1].isspace() and current:
                flush()
                current, cur_start, cur_end, confs = [], None, None, []
            if cur_start is None:
                cur_start = left / 1000.0
            cur_end = right / 1000.0
            current.append(raw if not raw[:1].isspace() else " " + raw.strip())
            p = tok.get("p", tok.get("probability", tok.get("confidence")))
            confs.append(float(p) if isinstance(p, (int, float)) else 0.0)
        flush()
    return words


def _extract_autosubs_words(data):
    words = []
    if isinstance(data, dict):
        segments = None
        for key in ("segments", "originalSegments"):
            if isinstance(data.get(key), list) and data[key]:
                segments = data[key]
                break
        if segments is None and isinstance(data.get("words"), list):
            segments = [{"words": data["words"]}]
        if segments:
            for seg in segments:
                if not isinstance(seg, dict):
                    continue
                for item in seg.get("words") or []:
                    if not isinstance(item, dict):
                        continue
                    text = item.get("word", item.get("text"))
                    start = item.get("start", item.get("start_time"))
                    end = item.get("end", item.get("end_time"))
                    if not isinstance(text, str) or not text.strip():
                        continue
                    if not isinstance(start, (int, float)) or not isinstance(end, (int, float)):
                        continue
                    word = _norm_word(
                        text, start, end,
                        _conf(item, "confidence", "probability", "score"))
                    if word:
                        words.append(word)
    return words


def _split_segment_text(text):
    text = str(text or "").strip()
    if not text:
        return []
    if any(ch.isspace() for ch in text):
        return [part for part in text.split() if part]
    # No spaces: keep CJK characters/punctuation together in small chunks.
    units = []
    current = ""
    for ch in text:
        if CJK.match(ch):
            if current:
                units.append(current)
                current = ""
            units.append(ch)
        elif ch in PUNCT_ATTACH:
            if current and not CJK.match(current[-1:]):
                current += ch
            elif units:
                units[-1] += ch
            else:
                current += ch
        else:
            current += ch
            if len(current) >= 3:
                units.append(current)
                current = ""
    if current:
        units.append(current)
    return units


def _words_from_segments(units):
    words = []
    for start, end, text in units:
        start_ms = int(round(start * 1000))
        end_ms = int(round(end * 1000))
        if end_ms <= start_ms:
            end_ms = start_ms + 1
        pieces = _split_segment_text(text)
        if not pieces:
            continue
        total = max(1, end_ms - start_ms)
        weights = [max(1, len(p)) for p in pieces]
        weight_sum = float(sum(weights))
        cursor = start_ms
        for index, (piece, weight) in enumerate(zip(pieces, weights)):
            if index == len(pieces) - 1:
                piece_end = end_ms
            else:
                step = int(round(total * weight / weight_sum))
                piece_end = min(end_ms, cursor + max(1, step))
            if piece_end <= cursor:
                piece_end = cursor + 1
            words.append({"text": piece, "start_ms": cursor, "end_ms": piece_end})
            cursor = piece_end
    return words


def normalize_words(words):
    """Sort words and make their times non-overlapping integer ms."""
    out = []
    for word in words or []:
        if not isinstance(word, dict):
            continue
        text = str(word.get("text") or "").strip()
        if not text:
            continue
        start = word.get("start_ms")
        end = word.get("end_ms")
        if not isinstance(start, (int, float)) or not isinstance(end, (int, float)):
            continue
        start_ms = max(0, int(round(start)))
        end_ms = int(round(end))
        if end_ms <= start_ms:
            end_ms = start_ms + 1
        item = {"text": text, "start_ms": start_ms, "end_ms": end_ms}
        if isinstance(word.get("confidence"), (int, float)):
            item["confidence"] = float(word["confidence"])
        out.append(item)
    out.sort(key=lambda w: (w["start_ms"], w["end_ms"]))
    prev_end = None
    for word in out:
        if prev_end is not None and word["start_ms"] < prev_end:
            word["start_ms"] = prev_end
        if word["end_ms"] <= word["start_ms"]:
            word["end_ms"] = word["start_ms"] + 1
        prev_end = word["end_ms"]
    return out


def load_transcript(path, language=None):
    """Read a transcript JSON/SRT/VTT into normalized source words."""
    path = os.path.abspath(os.path.expanduser(str(path or "")))
    if not os.path.isfile(path):
        raise ScriptError("Transcript not found: %s" % path)
    words = []
    provider = "import"
    model = None
    raw_language = language
    ext = os.path.splitext(path)[1].lower()
    if ext == ".json":
        try:
            with open(path, encoding="utf-8-sig") as handle:
                data = json.load(handle)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ScriptError("Could not read transcript JSON: %s" % exc)
        if isinstance(data, dict) and isinstance(data.get("transcription"), list):
            words = _parse_whisper_cpp(data)
            provider = "whisper.cpp"
        else:
            words = _extract_autosubs_words(data)
            if words:
                provider = "autosubs"
            else:
                units, kind = parse_json(path)
                if kind == "word":
                    words = [{"text": text, "start_ms": int(round(s * 1000)),
                              "end_ms": int(round(e * 1000))}
                             for s, e, text in units]
                    provider = "transcript"
                else:
                    words = _words_from_segments(units)
                    provider = "transcript-segments"
            if isinstance(data, dict) and not raw_language:
                raw_language = data.get("language")
    else:
        units, kind = load_timings(path)
        if kind == "word":
            words = [{"text": text, "start_ms": int(round(s * 1000)),
                      "end_ms": int(round(e * 1000))}
                     for s, e, text in units]
            provider = "transcript"
        else:
            words = _words_from_segments(units)
            provider = "transcript-segments"
    words = normalize_words(words)
    if not words:
        raise ScriptError("No words found in %s" % os.path.basename(path))
    return {
        "version": 1,
        "path": path,
        "language": str(raw_language or "").strip() or None,
        "provider": provider,
        "model": model,
        "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "word_count": len(words),
        "words": words,
    }


def save_transcript(path, transcript):
    """Persist a normalized source transcript JSON."""
    path = os.path.abspath(os.path.expanduser(str(path or "")))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        json.dump(transcript, handle, ensure_ascii=False, indent=2)
        handle.write("\n")
    return path
