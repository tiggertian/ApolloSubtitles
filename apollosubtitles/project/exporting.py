"""The single export path: projects -> SRT/VTT/ASS/report files."""

import os
import re

from ..errors import ScriptError
from ..srt import write_ass, write_report, write_srt, write_vtt
from .convert import _pair_secondary
from .model import primary_track, require_track, secondary_track

_WRITERS = {"srt": write_srt, "vtt": write_vtt, "ass": write_ass}


def _stem(path, fallback):
    if not path:
        return fallback
    return os.path.splitext(os.path.basename(path))[0]


def _slug(name):
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "-", str(name or "").strip()).strip("-")
    return cleaned or "subtitles"


def _cue_rows(track):
    return [((c["start_ms"] / 1000.0, c["end_ms"] / 1000.0, c.get("text") or ""))
            for c in (track or {}).get("cues") or []]


def _project_pairs(project, track_id=None):
    primary = primary_track(project)
    secondary = secondary_track(project)
    if secondary and primary and secondary.get("id") == primary.get("id"):
        secondary = None
    pcues = (primary or {}).get("cues") or []
    scues = (secondary or {}).get("cues") or []
    primary_rows = _cue_rows(primary)
    second_lines = _pair_secondary(pcues, scues)
    secondary_rows = [(c["start_ms"] / 1000.0, c["end_ms"] / 1000.0, text)
                      for c, text in zip(scues, second_lines)]
    return primary, secondary, primary_rows, second_lines, secondary_rows


def export_project(project, outdir, mode="all", media_path=None, media_name=False,
                   formats=None, primary_path=None, secondary_path=None,
                   track_id=None, include_report=False, stem=None):
    """Write subtitle files from a project.

    Legacy modes (``all``/``bilingual``/``primary``/``secondary``) keep the CLI
    and old-wizard file naming. ``project``/track exports use the project (or
    media) name and write one file per format.
    """
    from ..pipeline import EXPORT_MODES, normalize_formats
    if not project or not (project.get("tracks") or []):
        raise ScriptError("This project has no caption track to export.")
    if mode not in tuple(EXPORT_MODES) + ("project",):
        raise ScriptError("Unknown export mode: %s" % mode)
    formats = normalize_formats(formats)
    os.makedirs(outdir, exist_ok=True)

    if mode == "project" or track_id:
        if track_id:
            track = require_track(project, track_id)
            rows = _cue_rows(track)
            if not rows:
                raise ScriptError("The selected track has no cues.")
            second_lines = None
        else:
            primary = primary_track(project)
            secondary = secondary_track(project)
            if not primary:
                raise ScriptError("This project has no caption track to export.")
            if secondary and secondary.get("id") != primary.get("id"):
                pcues = primary.get("cues") or []
                scues = secondary.get("cues") or []
                rows = _cue_rows(primary)
                second_lines = _pair_secondary(pcues, scues)
            else:
                rows = _cue_rows(primary)
                second_lines = None
            track = primary
        if media_name and media_path:
            base_stem = _stem(media_path, "subtitles")
        else:
            base_stem = _slug(stem or project.get("name") or "subtitles")
        if len(project.get("tracks") or []) > 1 and not track_id:
            base_stem += ".bilingual" if second_lines else "." + (
                track.get("language") or "captions")
        files = []
        for fmt in formats:
            path = os.path.join(outdir, base_stem + "." + fmt)
            _WRITERS[fmt](path, rows, second=second_lines)
            files.append(path)
        if include_report:
            report = os.path.join(outdir, base_stem + ".timing_report.csv")
            write_report(report, rows, second_lines)
            files.append(report)
        return files

    primary, secondary, cue_primary, second_lines, cue_secondary = \
        _project_pairs(project)
    if not cue_primary:
        raise ScriptError("This project has no cues to export.")
    has_secondary = bool(secondary) or bool(secondary_path)
    if mode == "secondary" and not has_secondary:
        raise ScriptError("There is no second-language track to export.")

    if media_name and mode != "all":
        if not media_path:
            raise ScriptError("Choose the narration media to name the file after.")
        base = _stem(media_path, "subtitles")
        targets = []
        for fmt in formats:
            target = os.path.join(
                os.path.dirname(os.path.abspath(media_path)),
                base + "." + fmt)
            writer = _WRITERS[fmt]
            if mode == "bilingual":
                writer(target, cue_primary, second=second_lines)
            elif mode == "secondary":
                writer(target, cue_secondary)
            else:
                writer(target, cue_primary)
            targets.append(target)
        return targets

    files = []
    if mode == "bilingual":
        if not has_secondary:
            raise ScriptError("There is no second-language track to export.")
        for fmt in formats:
            path = os.path.join(outdir, "bilingual." + fmt)
            _WRITERS[fmt](path, cue_primary, second=second_lines)
            files.append(path)
        return files
    if mode == "primary":
        base = _stem(primary_path or (primary or {}).get("name"), "primary")
        for fmt in formats:
            path = os.path.join(outdir, base + "." + fmt)
            _WRITERS[fmt](path, cue_primary)
            files.append(path)
        return files
    if mode == "secondary":
        base = _stem(secondary_path or (secondary or {}).get("name"), "secondary")
        for fmt in formats:
            path = os.path.join(outdir, base + "." + fmt)
            _WRITERS[fmt](path, cue_secondary)
            files.append(path)
        return files

    primary_stem = _stem(primary_path, "primary")
    secondary_stem = _stem(secondary_path, "secondary")
    for fmt in formats:
        writer = _WRITERS[fmt]
        primary_out = os.path.join(outdir, primary_stem + "." + fmt)
        writer(primary_out, cue_primary)
        files.append(primary_out)
        if has_secondary:
            secondary_out = os.path.join(outdir, secondary_stem + "." + fmt)
            writer(secondary_out, cue_secondary)
            files.append(secondary_out)
        bilingual_out = os.path.join(outdir, "bilingual." + fmt)
        writer(bilingual_out, cue_primary,
               second=second_lines if has_secondary else None)
        files.append(bilingual_out)
    report_out = os.path.join(outdir, "timing_report.csv")
    write_report(report_out, cue_primary,
                 second_lines if has_secondary else None)
    files.append(report_out)
    return files
