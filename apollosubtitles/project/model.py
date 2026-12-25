"""The editable Apollo project document.

All times in a project are integer milliseconds. Cue text and timing live on
cues; styles reference no text or timing so they can be reused independently.
The document is plain JSON data (dicts/lists) so it serialises directly to a
versioned ``.apollo`` file.
"""

import copy
import re
import time
import uuid

from .errors import ProjectFormatError, ProjectError

SCHEMA_VERSION = 1
PROVENANCES = ("script", "transcription", "import", "translation", "edited")
TRACK_ROLES = ("primary", "secondary", "translation", "caption")
SEGMENT_PRESETS = ("standard", "compact-social", "relaxed-reading")
LANGUAGE_RE = re.compile(r"^[A-Za-z][A-Za-z-]{0,15}$")


def new_id(prefix):
    return "%s_%s" % (prefix, uuid.uuid4().hex[:12])


def new_style_id():
    return new_id("sty")


def _now_iso():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def default_settings():
    """Generation/timing settings in integer ms and character limits."""
    return {
        "timing": {
            "offset_ms": 0,
            "min_dur_ms": 800,
            "gap_ms": 0,
            "hold_ms": 1000,
            "linger_ms": 400,
        },
        "captions": {
            "max_primary": 42,
            "max_secondary": 20,
            "min_len": 18,
            "max_lines": 2,
            "preset": "standard",
        },
        "transcription": {
            "engine": "auto",
            "model": "large-v3-turbo",
            "language": "",
        },
    }


def default_style():
    """The built-in style; mirrors the historical ASS default."""
    return {
        "id": "default",
        "name": "Default",
        "font": "Arial",
        "font_size": 64,
        "primary_color": "#FFFFFF",
        "secondary_color": "#0000FF",
        "outline_color": "#000000",
        "back_color": "#80000000",
        "bold": False,
        "italic": False,
        "underline": False,
        "alignment": 2,
        "outline": 3,
        "shadow": 1,
        "margin_left": 80,
        "margin_right": 80,
        "margin_vertical": 70,
        "wrap_style": 0,
    }


def default_render_targets():
    return [{
        "id": "sidecar",
        "name": "Sidecar subtitle files",
        "kind": "sidecar",
        "formats": ["srt"],
    }]


def new_media(path="", **meta):
    """A media reference plus the metadata the timeline needs."""
    import os
    raw = str(path or "")
    info = {
        "path": raw,
        "kind": meta.get("kind"),
        "name": meta.get("name") or (os.path.basename(raw) if raw else ""),
        "duration_ms": _int_or_none(meta.get("duration_ms")),
        "width": _int_or_none(meta.get("width")),
        "height": _int_or_none(meta.get("height")),
        "fps": _float_or_none(meta.get("fps")),
        "timeline_start_ms": _int_or_none(meta.get("timeline_start_ms")) or 0,
        "size": _int_or_none(meta.get("size")),
        "mtime": _float_or_none(meta.get("mtime")),
    }
    return info


def _int_or_none(value):
    if value is None or isinstance(value, bool):
        return None
    try:
        return int(round(float(value)))
    except (TypeError, ValueError):
        return None


def _float_or_none(value):
    if value is None or isinstance(value, bool):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def new_project(name="Untitled", media=None, project_id=None):
    media_doc = new_media(**(media or {})) if isinstance(media, dict) else new_media(media or "")
    stamp = _now_iso()
    return {
        "schema_version": SCHEMA_VERSION,
        "id": project_id or new_id("prj"),
        "name": str(name or "Untitled"),
        "created_at": stamp,
        "updated_at": stamp,
        "media": media_doc,
        "settings": default_settings(),
        "styles": [default_style()],
        "render_targets": default_render_targets(),
        "sources": [],
        "tracks": [],
    }


def new_track(language="en", role="primary", name=None, style_id=None,
              cues=None, track_id=None):
    language = str(language or "en").strip()
    if not LANGUAGE_RE.match(language):
        raise ProjectError("Invalid language code: %s" % language)
    if role not in TRACK_ROLES:
        raise ProjectError("Unknown track role: %s" % role)
    return {
        "id": track_id or new_id("trk"),
        "language": language,
        "role": role,
        "name": str(name or ""),
        "style_id": style_id,
        "cues": [copy.deepcopy(c) for c in (cues or [])],
    }


def new_cue(start_ms, end_ms, text, words=None, speaker=None, provenance="transcription",
            cue_id=None, edited=False, review=None, source_id=None, confidence=None):
    if provenance not in PROVENANCES:
        provenance = "transcription"
    cue = {
        "id": cue_id or new_id("cue"),
        "start_ms": _require_int(start_ms, "start_ms"),
        "end_ms": _require_int(end_ms, "end_ms"),
        "text": str(text or ""),
        "words": copy.deepcopy(words) if words is not None else [],
        "speaker": speaker,
        "provenance": provenance,
        "edited": bool(edited),
    }
    if source_id:
        cue["source_id"] = source_id
    if confidence is not None:
        cue["confidence"] = _float_or_none(confidence)
    if review:
        cue["review"] = copy.deepcopy(review)
    return cue


def _require_int(value, label):
    if isinstance(value, bool) or not isinstance(value, int):
        if isinstance(value, float) and value.is_integer():
            return int(value)
        raise ProjectError("%s must be an integer number of milliseconds" % label)
    return value


def find_track(project, track_id):
    for track in project.get("tracks") or []:
        if track.get("id") == track_id:
            return track
    return None


def require_track(project, track_id):
    track = find_track(project, track_id)
    if not track:
        raise ProjectError("Unknown track: %s" % track_id)
    return track


def find_cue(track, cue_id):
    for index, cue in enumerate(track.get("cues") or []):
        if cue.get("id") == cue_id:
            return index, cue
    return None, None


def primary_track(project):
    tracks = project.get("tracks") or []
    for track in tracks:
        if track.get("role") == "primary":
            return track
    return tracks[0] if tracks else None


def secondary_track(project):
    tracks = project.get("tracks") or []
    for track in tracks:
        if track.get("role") == "secondary":
            return track
    return tracks[1] if len(tracks) > 1 else None


def _validate_cue(cue, track, duration_ms, seen_ids):
    if not isinstance(cue, dict):
        raise ProjectFormatError("Each cue must be an object.")
    cid = cue.get("id")
    if not isinstance(cid, str) or not cid:
        raise ProjectFormatError("A cue is missing its id.")
    if cid in seen_ids:
        raise ProjectFormatError("Duplicate cue id: %s" % cid)
    seen_ids.add(cid)
    start = cue.get("start_ms")
    end = cue.get("end_ms")
    if isinstance(start, bool) or not isinstance(start, int) \
            or isinstance(end, bool) or not isinstance(end, int):
        raise ProjectFormatError("Cue %s has non-integer times." % cid)
    if start < 0:
        raise ProjectFormatError("Cue %s starts before zero." % cid)
    if end <= start:
        raise ProjectFormatError("Cue %s ends before it starts." % cid)
    if duration_ms and end > duration_ms:
        raise ProjectFormatError(
            "Cue %s ends after the media duration (%.3fs > %.3fs)."
            % (cid, end / 1000.0, duration_ms / 1000.0))
    if not isinstance(cue.get("text"), str):
        raise ProjectFormatError("Cue %s has no text field." % cid)
    prov = cue.get("provenance", "transcription")
    if prov not in PROVENANCES:
        raise ProjectFormatError("Cue %s has unknown provenance: %s" % (cid, prov))
    words = cue.get("words")
    if words is None:
        cue["words"] = []
    elif not isinstance(words, list):
        raise ProjectFormatError("Cue %s words must be a list." % cid)
    else:
        prev_end = None
        for word in words:
            if not isinstance(word, dict) or not isinstance(word.get("text"), str):
                raise ProjectFormatError("Cue %s has a malformed word." % cid)
            ws, we = word.get("start_ms"), word.get("end_ms")
            if isinstance(ws, bool) or not isinstance(ws, int) \
                    or isinstance(we, bool) or not isinstance(we, int):
                raise ProjectFormatError("Cue %s word times must be integer ms." % cid)
            if ws < 0 or we <= ws:
                raise ProjectFormatError("Cue %s has an invalid word range." % cid)
            if prev_end is not None and ws < prev_end:
                raise ProjectFormatError("Cue %s words overlap or are out of order." % cid)
            prev_end = we
    _validate_track_order(cue, track)


def _validate_track_order(cue, track):
    pass  # order is checked over the whole list below


def validate_project(project, require_media=False):
    """Validate the document; raises ProjectError with a clear message."""
    if not isinstance(project, dict):
        raise ProjectFormatError("Project data must be a JSON object.")
    if project.get("schema_version") != SCHEMA_VERSION:
        raise ProjectFormatError("Unsupported project schema version.")
    if not isinstance(project.get("name"), str):
        raise ProjectFormatError("Project name is missing.")
    media = project.get("media")
    if not isinstance(media, dict):
        raise ProjectFormatError("Project media reference is missing.")
    if require_media and not str(media.get("path") or "").strip():
        raise ProjectError("This project has no media selected.")
    duration_ms = media.get("duration_ms")
    if duration_ms is not None and (isinstance(duration_ms, bool)
                                    or not isinstance(duration_ms, int)
                                    or duration_ms < 0):
        raise ProjectFormatError("Media duration must be a non-negative integer ms.")
    settings = project.get("settings")
    if not isinstance(settings, dict):
        raise ProjectFormatError("Project settings are missing.")
    validate_settings(settings)

    styles = project.get("styles")
    if not isinstance(styles, list) or not styles:
        raise ProjectFormatError("Project styles are missing.")
    style_ids = set()
    for style in styles:
        if not isinstance(style, dict) or not isinstance(style.get("id"), str):
            raise ProjectFormatError("A style is missing its id.")
        if style["id"] in style_ids:
            raise ProjectFormatError("Duplicate style id: %s" % style["id"])
        style_ids.add(style["id"])

    tracks = project.get("tracks")
    if not isinstance(tracks, list):
        raise ProjectFormatError("Project tracks must be a list.")
    track_ids = set()
    cue_ids = set()
    for track in tracks:
        if not isinstance(track, dict) or not isinstance(track.get("id"), str):
            raise ProjectFormatError("A track is missing its id.")
        if track["id"] in track_ids:
            raise ProjectFormatError("Duplicate track id: %s" % track["id"])
        track_ids.add(track["id"])
        if track.get("role") not in TRACK_ROLES:
            raise ProjectFormatError("Track %s has an unknown role." % track["id"])
        style_id = track.get("style_id")
        if style_id is not None and style_id not in style_ids:
            raise ProjectFormatError(
                "Track %s references missing style %s." % (track["id"], style_id))
        cues = track.get("cues")
        if not isinstance(cues, list):
            raise ProjectFormatError("Track %s cues must be a list." % track["id"])
        prev_end = None
        for cue in cues:
            _validate_cue(cue, track, duration_ms, cue_ids)
            if prev_end is not None:
                if cue["start_ms"] < prev_end:
                    raise ProjectFormatError(
                        "Cues in track %s overlap or are out of order near %s."
                        % (track["id"], cue["id"]))
            prev_end = cue["end_ms"]

    if not isinstance(project.get("render_targets", []), list):
        raise ProjectFormatError("render_targets must be a list.")
    if not isinstance(project.get("sources", []), list):
        raise ProjectFormatError("sources must be a list.")
    project.setdefault("render_targets", [])
    project.setdefault("sources", [])
    for key in ("created_at", "updated_at"):
        project.setdefault(key, _now_iso())
    return project


def validate_settings(settings):
    timing = settings.get("timing") or {}
    captures = settings.get("captions") or {}
    checks = (
        ("timing", "offset_ms", timing, 0, 86400000, int),
        ("timing", "min_dur_ms", timing, 0, 10000, int),
        ("timing", "gap_ms", timing, 0, 5000, int),
        ("timing", "hold_ms", timing, 0, 10000, int),
        ("timing", "linger_ms", timing, 0, 10000, int),
        ("captions", "max_primary", captures, 8, 120, int),
        ("captions", "max_secondary", captures, 8, 120, int),
        ("captions", "min_len", captures, 0, 100, int),
        ("captions", "max_lines", captures, 1, 4, int),
    )
    for section, key, obj, lo, hi, kind in checks:
        value = obj.get(key)
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ProjectError("Setting %s.%s must be a number." % (section, key))
        if kind is int and not isinstance(value, int):
            raise ProjectError("Setting %s.%s must be an integer." % (section, key))
        if not lo <= value <= hi:
            raise ProjectError(
                "Setting %s.%s must be between %s and %s." % (section, key, lo, hi))
    preset = captures.get("preset", "standard")
    if preset not in SEGMENT_PRESETS:
        raise ProjectError("Unknown caption preset: %s" % preset)
    transcription = settings.get("transcription") or {}
    if not isinstance(transcription, dict):
        raise ProjectError("Settings transcription must be an object.")
    return settings


def settings_to_options(settings):
    """Convert project timing settings into the legacy pipeline Options."""
    from ..pipeline import Options
    timing = (settings or {}).get("timing") or {}
    captions = (settings or {}).get("captions") or {}
    return Options(
        offset=(timing.get("offset_ms", 0) or 0) / 1000.0,
        min_dur=(timing.get("min_dur_ms", 800) or 0) / 1000.0,
        gap=(timing.get("gap_ms", 0) or 0) / 1000.0,
        hold=(timing.get("hold_ms", 1000) or 0) / 1000.0,
        linger=(timing.get("linger_ms", 400) or 0) / 1000.0,
        max_primary=int(captions.get("max_primary", 42)),
        max_secondary=int(captions.get("max_secondary", 20)),
        min_len=int(captions.get("min_len", 18)),
    )


def options_to_settings(options):
    """Build default settings filled from a legacy Options object/namespace."""
    settings = default_settings()
    if options is None:
        return settings
    get = (lambda k, d=0: getattr(options, k, options.get(k, d))
           if isinstance(options, dict) else getattr(options, k, d))
    settings["timing"].update({
        "offset_ms": int(round(float(get("offset", 0.0)) * 1000)),
        "min_dur_ms": int(round(float(get("min_dur", 0.8)) * 1000)),
        "gap_ms": int(round(float(get("gap", 0.0)) * 1000)),
        "hold_ms": int(round(float(get("hold", 1.0)) * 1000)),
        "linger_ms": int(round(float(get("linger", 0.4)) * 1000)),
    })
    settings["captions"].update({
        "max_primary": int(get("max_primary", 42)),
        "max_secondary": int(get("max_secondary", 20)),
        "min_len": int(get("min_len", 18)),
    })
    return settings


def touch_project(project):
    project["updated_at"] = _now_iso()
    return project


def clone_project(project):
    return copy.deepcopy(project)
