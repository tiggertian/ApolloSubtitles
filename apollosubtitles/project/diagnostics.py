"""Computed diagnostics for project tracks (never stored in the document)."""

from ..diagnostics import cue_flags
from ..langs import display_chars, is_cjk_script
from .model import default_settings, settings_to_options


def track_cue_flags(project, track, cue, opts, is_cjk):
    """Flags for a single-language track cue, honouring its role's line limit."""
    role = track.get("role") or "primary"
    max_chars = opts.max_secondary if role in ("secondary", "translation") \
        else opts.max_primary
    flags = []
    text = cue.get("text") or ""
    lines = text.splitlines() or [text]
    for line in lines:
        if len(line) > max_chars:
            flags.append({"code": "over-limit", "track": role,
                          "label": "%d chars" % len(line)})
            break
    dur = (cue["end_ms"] - cue["start_ms"]) / 1000.0
    if dur > 0:
        from ..langs import cps_limit
        cps = display_chars(text) / dur
        if cps > cps_limit(is_cjk):
            flags.append({"code": "reading-speed", "track": role,
                          "label": "%.0f cps" % cps})
    if dur + 1e-6 < opts.min_dur:
        flags.append({"code": "too-short", "track": role,
                      "label": "%.2fs" % dur})
    if not is_cjk:
        from ..langs import FUNC_END, TRAILING_PUNCT
        words = text.split()
        if words:
            last = words[-1].rstrip(TRAILING_PUNCT).lower()
            if last in FUNC_END:
                flags.append({"code": "dangling", "track": role,
                              "label": "ends on “%s”" % last})
    if cue.get("review"):
        flags.append({"code": "review", "track": role,
                      "label": str(cue["review"].get("reason") or
                                   "needs review")})
    confidence = cue.get("confidence")
    if isinstance(confidence, (int, float)) and confidence < 0.5:
        flags.append({"code": "low-confidence", "track": role,
                      "label": "%d%% confidence" % int(round(confidence * 100))})
    return flags


def project_diagnostics(project):
    settings = project.get("settings") or default_settings()
    opts = settings_to_options(settings)
    tracks_view = {}
    issues = []
    for track in project.get("tracks") or []:
        texts = [c.get("text") or "" for c in track.get("cues") or []]
        cjk = is_cjk_script(texts)
        counts = {}
        per_cue = {}
        for cue in track.get("cues") or []:
            flags = track_cue_flags(project, track, cue, opts, cjk)
            per_cue[cue["id"]] = flags
            for flag in flags:
                counts[flag["code"]] = counts.get(flag["code"], 0) + 1
                issues.append({
                    "track_id": track["id"],
                    "cue_id": cue["id"],
                    "code": flag["code"],
                    "label": flag["label"],
                    "track": flag["track"],
                })
        tracks_view[track["id"]] = {
            "cues": per_cue,
            "counts": counts,
            "cue_count": len(track.get("cues") or []),
            "cjk": cjk,
        }
    return {"tracks": tracks_view, "issues": issues}
