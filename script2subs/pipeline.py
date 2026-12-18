"""The alignment pipeline, shared by the CLI and the desktop UI.

AutoSubs does the listening: it transcribes the narration and refines the
result to word-level timings (its JSON output, usually with
``--forced-alignment``). This module does the aligning: it matches the
hand-authored script against those timings, fills in paraphrased words, turns
one cue per script line, and reports where a reviewer should look.
"""

import os
from dataclasses import asdict, dataclass

from .align import align, interpolate
from .cues import line_spans, make_cues
from .diagnostics import cue_flags, summarize
from .errors import ScriptError
from .langs import display_chars, is_cjk_script
from .srt import write_report, write_srt
from .text import read_lines, tokenize
from .timings import build_transcript_tokens, load


@dataclass
class Options:
    """Timing and readability knobs shared by align and reflow."""

    offset: float = 0.0
    min_dur: float = 0.8
    gap: float = 0.0
    hold: float = 1.0
    linger: float = 0.4
    max_primary: int = 42
    max_secondary: int = 20
    min_len: int = 18

    @classmethod
    def from_dict(cls, data):
        out = cls()
        for key, value in (data or {}).items():
            if hasattr(out, key) and value is not None:
                setattr(out, key, value)
        out.validate()
        return out

    def validate(self):
        checks = {
            "offset": (0.0, 86400.0), "min_dur": (0.0, 10.0),
            "gap": (0.0, 5.0), "hold": (0.0, 10.0), "linger": (0.0, 10.0),
            "max_primary": (8, 120), "max_secondary": (8, 120),
            "min_len": (0, 100),
        }
        for name, (lo, hi) in checks.items():
            value = getattr(self, name)
            if not isinstance(value, (int, float)) or isinstance(value, bool):
                raise ValueError("%s must be a number" % name)
            if not lo <= value <= hi:
                raise ValueError("%s must be between %s and %s" % (name, lo, hi))


def read_pair(primary_path, secondary_path):
    """Read two scripts and enforce the line-for-line contract."""
    for path in (primary_path, secondary_path):
        if not os.path.isfile(path):
            raise ScriptError("Script not found: %s" % path)
    primary = read_lines(primary_path)
    secondary = read_lines(secondary_path)
    if not primary:
        raise ScriptError("Primary script is empty: %s" % primary_path)
    if len(primary) != len(secondary):
        raise ScriptError(
            "Line count mismatch: %s has %d lines, %s has %d. They must be a "
            "1:1 pair." % (os.path.basename(primary_path), len(primary),
                           os.path.basename(secondary_path), len(secondary)))
    return primary, secondary


def align_scripts(primary, secondary, timings_path, opts):
    """Time `primary` and `secondary` against AutoSubs timings.

    Returns a JSON-safe dict with per-cue rows, run statistics and warnings.
    Raises ScriptError for problems the user can fix.
    """
    if not os.path.isfile(timings_path):
        raise ScriptError("Timings not found: %s" % timings_path)

    units, kind = load(timings_path)
    transcript = build_transcript_tokens(units)
    if not transcript:
        raise ScriptError("No words found in %s" % timings_path)

    tokens, line_of = [], []
    for li, line in enumerate(primary):
        for tok in tokenize(line):
            tokens.append(tok)
            line_of.append(li)
    if not tokens:
        raise ScriptError("Primary script has no words")

    mapping = align(tokens, [t for t, _, _ in transcript])
    if not mapping:
        raise ScriptError(
            "No script word matched the transcript. Is this the right script "
            "for this audio?")

    times = [None] * len(tokens)
    for si, tj in mapping.items():
        _, start, end = transcript[tj]
        times[si] = (start, end)
    times = interpolate(times, transcript[0][1], transcript[-1][2])

    starts, ends = line_spans(times, line_of, len(primary))
    cues = make_cues(primary, starts, ends, offset=opts.offset,
                     min_dur=opts.min_dur, gap=opts.gap,
                     hold=opts.hold, linger=opts.linger)

    primary_cjk = is_cjk_script(primary)
    secondary_cjk = is_cjk_script(secondary)
    rows = []
    for i, (start, end, text) in enumerate(cues):
        dur = end - start
        gap_after = cues[i + 1][0] - end if i + 1 < len(cues) else None
        flags = cue_flags(text, secondary[i], dur, opts,
                          primary_cjk, secondary_cjk)
        rows.append({
            "n": i + 1,
            "start": round(start, 3),
            "end": round(end, 3),
            "dur": round(dur, 3),
            "primary": text,
            "secondary": secondary[i],
            "cps": round(display_chars(text) / dur, 1) if dur > 0 else None,
            "gap_after": round(gap_after, 3) if gap_after is not None else None,
            "flags": flags,
        })

    pauses = sum(1 for i in range(1, len(cues))
                 if cues[i][0] - cues[i - 1][1] <= opts.gap * 2)
    summary = {
        "cues": len(cues),
        "first": round(cues[0][0], 3),
        "last": round(cues[-1][1], 3),
        "script_tokens": len(tokens),
        "transcript_tokens": len(transcript),
        "matched": len(mapping),
        "match_pct": round(100.0 * len(mapping) / len(tokens), 1),
        "transcript_kind": kind,
        "pauses_bridged": pauses,
        "primary_cjk": primary_cjk,
        "secondary_cjk": secondary_cjk,
    }
    counts, flicker, warnings = summarize(rows, summary, opts)
    summary["counts"] = counts
    summary["flicker_risks"] = flicker
    summary["warnings"] = warnings

    return {
        "cues": rows,
        "summary": summary,
        "options": asdict(opts),
        "timings_path": timings_path,
        "primary_path": None,
        "secondary_path": None,
    }


EXPORT_MODES = ("all", "bilingual", "primary", "secondary")


def _stem(path, fallback):
    if not path:
        return fallback
    return os.path.splitext(os.path.basename(path))[0]


def export_files(result, primary_path, secondary_path, outdir, mode="all",
                 media_path=None, media_name=False):
    """Write SRTs from the aligned result.

    ``mode`` picks what to write: ``all`` (primary, secondary, bilingual SRTs
    and the timing report), ``bilingual``, ``primary`` or ``secondary``. With
    ``media_name`` the chosen SRT is written next to ``media_path`` as
    ``<media stem>.srt`` (replacing an existing file), which is what players
    and editors load automatically.

    Cue text comes from the result itself so text edits made in the review
    step are exported; script files are only checked for staleness when they
    still exist.
    """
    if not result or not result.get("cues"):
        raise ScriptError("Run the alignment before exporting.")
    if mode not in EXPORT_MODES:
        raise ScriptError("Unknown export mode: %s" % mode)
    os.makedirs(outdir, exist_ok=True)

    rows = result["cues"]
    for path, label in ((primary_path, "primary"), (secondary_path, "secondary")):
        if path and os.path.isfile(path):
            lines = read_lines(path)
            if len(lines) != len(rows):
                raise ScriptError(
                    "The %s script no longer matches the alignment; re-run "
                    "alignment." % label)

    cue_primary = [(c["start"], c["end"], c.get("primary") or "") for c in rows]
    second_lines = [c.get("secondary") or "" for c in rows]
    cue_secondary = [(c["start"], c["end"], text)
                     for c, text in zip(rows, second_lines)]
    has_secondary = bool(secondary_path) or any(second_lines)

    if mode == "secondary" and not has_secondary:
        raise ScriptError("There is no second-language script to export.")

    if media_name and mode != "all":
        if not media_path:
            raise ScriptError("Choose the narration media to name the SRT after.")
        target = os.path.join(
            os.path.dirname(os.path.abspath(media_path)),
            _stem(media_path, "subtitles") + ".srt")
        if mode == "bilingual":
            write_srt(target, cue_primary, second=second_lines)
        elif mode == "secondary":
            write_srt(target, cue_secondary)
        else:
            write_srt(target, cue_primary)
        return [target]

    primary_out = os.path.join(outdir, _stem(primary_path, "primary") + ".srt")
    secondary_out = os.path.join(outdir,
                                 _stem(secondary_path, "secondary") + ".srt")
    bilingual_out = os.path.join(outdir, "bilingual.srt")
    report_out = os.path.join(outdir, "timing_report.csv")

    if mode == "bilingual":
        if not has_secondary:
            raise ScriptError("There is no second-language script to export.")
        write_srt(bilingual_out, cue_primary, second=second_lines)
        return [bilingual_out]
    if mode == "primary":
        write_srt(primary_out, cue_primary)
        return [primary_out]
    if mode == "secondary":
        write_srt(secondary_out, cue_secondary)
        return [secondary_out]

    write_srt(primary_out, cue_primary)
    files = [primary_out]
    if has_secondary:
        write_srt(secondary_out, cue_secondary)
        files.append(secondary_out)
    write_srt(bilingual_out, cue_primary,
              second=second_lines if has_secondary else None)
    files.append(bilingual_out)
    write_report(report_out, cue_primary,
                 second_lines if has_secondary else None)
    files.append(report_out)
    return files
