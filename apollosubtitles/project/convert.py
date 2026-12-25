"""Compatibility conversion between legacy alignment results and projects."""

import copy
import os

from ..diagnostics import cue_flags, summarize
from ..langs import display_chars, is_cjk_script
from .model import (
    default_settings, new_cue, new_media, new_project, new_track,
    options_to_settings, primary_track, secondary_track, settings_to_options,
    validate_project,
)


def _infer_language(cjk):
    return "zh" if cjk else "en"


def project_from_result(result, primary_path=None, secondary_path=None,
                        media=None, name=None, primary_language=None,
                        secondary_language=None):
    """Build a project from an alignment result (one conversion path)."""
    if not result or not result.get("cues"):
        raise ValueError("Cannot build a project without cues.")
    from ..pipeline import Options
    opts = Options.from_dict(result.get("options") or {})
    settings = options_to_settings(opts)
    summary = result.get("summary") or {}
    primary_cjk = bool(summary.get("primary_cjk"))
    secondary_cjk = bool(summary.get("secondary_cjk"))

    if isinstance(media, dict):
        media_doc = new_media(**media)
    else:
        media_path = media if isinstance(media, str) and media else None
        media_doc = new_media(path=media_path or "")
        if media_path and os.path.isfile(media_path):
            media_doc["size"] = os.path.getsize(media_path)
            media_doc["mtime"] = os.path.getmtime(media_path)
                # kind is filled from the extension without probing here

    proj_name = name or _default_name(primary_path, media_doc.get("path"))
    project = new_project(name=proj_name, media=media_doc)
    project["settings"] = settings

    rows = result["cues"]
    primary_cues = []
    secondary_cues = []
    has_secondary = bool(secondary_path) or any(
        (row.get("secondary") or "") for row in rows)
    for row in rows:
        start_ms = int(round(float(row["start"]) * 1000))
        end_ms = int(round(float(row["end"]) * 1000))
        primary_cues.append(new_cue(
            start_ms, end_ms, row.get("primary") or "",
            provenance="script",
            words=row.get("words") or None,
            confidence=row.get("confidence"),
            source_id=row.get("source_id"),
        ))
        if has_secondary:
            secondary_cues.append(new_cue(
                start_ms, end_ms, row.get("secondary") or "",
                provenance="script",
                source_id=row.get("source_id"),
            ))
    project["tracks"].append(new_track(
        language=primary_language or _infer_language(primary_cjk),
        role="primary", name="Primary", cues=primary_cues))
    if has_secondary:
        project["tracks"].append(new_track(
            language=secondary_language or _infer_language(secondary_cjk),
            role="secondary", name="Secondary", cues=secondary_cues))
    project["metadata"] = {
        "source": "alignment",
        "summary": copy.deepcopy(summary),
        "primary_path": primary_path,
        "secondary_path": secondary_path,
        "timings_path": result.get("timings_path"),
    }
    validate_project(project)
    return project


def _default_name(primary_path, media_path):
    for path in (media_path, primary_path):
        if path:
            return os.path.splitext(os.path.basename(path))[0]
    return "Untitled"


def _pair_secondary(primary_cues, secondary_cues):
    """Pair primary and secondary texts by index when counts match, else overlap."""
    if not secondary_cues:
        return [""] * len(primary_cues)
    if len(primary_cues) == len(secondary_cues):
        return [c.get("text") or "" for c in secondary_cues]
    out = []
    for cue in primary_cues:
        best = None
        best_overlap = -1
        for other in secondary_cues:
            overlap = min(cue["end_ms"], other["end_ms"]) - \
                max(cue["start_ms"], other["start_ms"])
            if overlap > best_overlap:
                best_overlap = overlap
                best = other
        out.append((best or {}).get("text") or "")
    return out


def project_tracks(project):
    return primary_track(project), secondary_track(project)


def project_to_result(project):
    """Legacy result view for old UI/Resolve paths and tests."""
    opts = settings_to_options(project.get("settings") or default_settings())
    primary = primary_track(project)
    secondary = secondary_track(project) if primary else None
    pcues = (primary or {}).get("cues") or []
    scues = (secondary or {}).get("cues") or [] if secondary and \
        secondary.get("id") != (primary or {}).get("id") else []
    second_lines = _pair_secondary(pcues, scues)
    primary_cjk = is_cjk_script([c.get("text") or "" for c in pcues])
    secondary_cjk = is_cjk_script([c.get("text") or "" for c in pcues]) if not scues \
        else is_cjk_script(second_lines)
    rows = []
    for i, cue in enumerate(pcues):
        start = cue["start_ms"] / 1000.0
        end = cue["end_ms"] / 1000.0
        dur = end - start
        second = second_lines[i] if i < len(second_lines) else ""
        flags = cue_flags(cue.get("text") or "", second, dur, opts,
                          primary_cjk, secondary_cjk)
        if cue.get("review"):
            flags.append({"code": "review", "track": "primary",
                          "label": str(cue["review"].get("reason") or
                                       "needs review")})
        rows.append({
            "id": cue.get("id"),
            "n": i + 1,
            "start": round(start, 3),
            "end": round(end, 3),
            "dur": round(dur, 3),
            "primary": cue.get("text") or "",
            "secondary": second,
            "cps": round(display_chars(cue.get("text") or "") / dur, 1)
                   if dur > 0 else None,
            "gap_after": None,
            "flags": flags,
            "provenance": cue.get("provenance"),
            "edited": bool(cue.get("edited")),
            "confidence": cue.get("confidence"),
            "review": cue.get("review"),
        })
    for i, row in enumerate(rows):
        if i + 1 < len(rows):
            row["gap_after"] = round(rows[i + 1]["start"] - row["end"], 3)
    summary = {
        "cues": len(rows),
        "first": round(rows[0]["start"], 3) if rows else 0.0,
        "last": round(rows[-1]["end"], 3) if rows else 0.0,
        "primary_cjk": primary_cjk,
        "secondary_cjk": secondary_cjk,
        "script_tokens": 0,
        "transcript_tokens": 0,
        "matched": 0,
        "match_pct": 100.0,
        "transcript_kind": "project",
        "pauses_bridged": 0,
    }
    counts, flicker, warnings = summarize(rows, summary, opts)
    summary["counts"] = counts
    summary["flicker_risks"] = flicker
    summary["warnings"] = warnings
    return {
        "cues": rows,
        "summary": summary,
        "options": {
            "offset": opts.offset, "min_dur": opts.min_dur, "gap": opts.gap,
            "hold": opts.hold, "linger": opts.linger,
            "max_primary": opts.max_primary,
            "max_secondary": opts.max_secondary, "min_len": opts.min_len,
        },
        "timings_path": (project.get("metadata") or {}).get("timings_path"),
        "primary_path": (project.get("metadata") or {}).get("primary_path"),
        "secondary_path": (project.get("metadata") or {}).get("secondary_path"),
    }
