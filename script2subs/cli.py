"""Command line entry point.

    script2subs --audio narration.wav
    script2subs --timings narration.json
    script2subs ui
    script2subs reflow --dry-run
    script2subs resolve status
    script2subs resolve import-audio --out .
    script2subs resolve send --timings narration.json

The flat form (no subcommand) aligns scripts; `ui` and `reflow` are
convenience entry points for the desktop app and for re-breaking scripts.
"""

import argparse
import json
import os
import subprocess
import sys

from . import __version__
from . import whisper
from .autosubs import autosubs_command, autosubs_env, find_autosubs
from .errors import ScriptError
from .pipeline import Options, align_scripts, export_files, read_pair
from .tools import reflow as apply_reflow

EPILOG = """\
examples:
  # transcribe the narration with AutoSubs, then time the script to it
  script2subs --audio narration.wav

  # reuse an existing AutoSubs JSON (or any SRT of the narration)
  script2subs --timings narration.json

  # audio starting 1h into the timeline (Resolve TC 01:00:00:00)
  script2subs --audio narration.wav --offset 3600

  # open the desktop app
  script2subs ui

DaVinci Resolve:
  1. Media Pool -> Import Subtitle -> bilingual.srt
  2. Select it -> Insert Selected Subtitles to Timeline Using Timecode
  3. Timeline start timecode must be 00:00:00:00, or pass --offset
"""


def _add_timing_args(p):
    p.add_argument("--en", default="english.txt",
                   help="primary script (default: english.txt)")
    p.add_argument("--zh", default="chinese.txt",
                   help="second script (default: chinese.txt)")
    p.add_argument("--outdir", default=".", help="output folder (default: .)")
    p.add_argument("--offset", type=float, default=0.0,
                   help="seconds added to every cue")
    p.add_argument("--min-dur", type=float, default=0.8,
                   help="minimum cue duration")
    p.add_argument("--gap", type=float, default=0.0,
                   help="blank to leave between consecutive cues (0 = butt-joined, "
                        "avoids 1-frame flicker when rendered at 24 fps)")
    p.add_argument("--hold", type=float, default=1.0,
                   help="bridge pauses up to this many seconds (default: 1.0)")
    p.add_argument("--linger", type=float, default=0.4,
                   help="hold each cue this long past its last word (default: 0.4)")


def _add_reflow_args(p):
    p.add_argument("--max-chars", type=int, default=42,
                   help="target max characters per primary line")
    p.add_argument("--max-chars-secondary", type=int, default=20,
                   help="target max characters per second-language line")
    p.add_argument("--min-len", type=int, default=18,
                   help="minimum characters per primary line")


def build_parser():
    p = argparse.ArgumentParser(
        prog="script2subs",
        description="Time hand-authored subtitle scripts to narration audio "
                    "using AutoSubs word timings.",
        epilog=EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter)
    src = p.add_mutually_exclusive_group(required=True)
    src.add_argument("--audio",
                     help="narration audio/video; transcribed with AutoSubs")
    src.add_argument("--timings",
                     help="AutoSubs .json or any .srt of the narration")

    _add_timing_args(p)
    _add_reflow_args(p)

    p.add_argument("--rebreak", action="store_true",
                   help="re-flow both scripts at phrase boundaries before timing "
                        "(text is never altered; .orig backups are written)")
    p.add_argument("--no-backup", action="store_true",
                   help="do not write .orig copies before --rebreak rewrites")

    p.add_argument("--json", help="transcript JSON path (default: alongside the audio)")
    p.add_argument("--model", default="large-v3-turbo",
                   help="AutoSubs model (default: large-v3-turbo)")
    p.add_argument("--lang", default="en", help="narration language (default: en)")
    p.add_argument("--force", action="store_true",
                   help="re-transcribe even if the JSON is up to date")
    p.add_argument("--no-forced-alignment", action="store_true",
                   help="skip AutoSubs' MMS word-level refinement")
    p.add_argument("--version", action="version", version="%(prog)s " + __version__)
    return p


def ensure_transcript(args):
    """Return the path of a transcript JSON, running a transcriber if needed.

    AutoSubs is preferred; when it is not installed (or cannot start) a local
    whisper.cpp binary with a ggml model is used instead.
    """
    audio = os.path.abspath(args.audio)
    if not os.path.exists(audio):
        raise ScriptError("Audio not found: %s" % audio)
    json_path = os.path.abspath(
        args.json or os.path.splitext(audio)[0] + ".json")

    if not args.force and os.path.exists(json_path) \
            and os.path.getmtime(json_path) >= os.path.getmtime(audio):
        print("reusing transcript %s" % json_path)
        return json_path

    if find_autosubs():
        cmd = [autosubs_command(), audio, "-m", args.model, "-f", "json",
               "-o", json_path]
        if args.lang:
            cmd += ["-l", args.lang]
        if not args.no_forced_alignment:
            cmd.append("--forced-alignment")
        print("transcribing with AutoSubs (%s)..." % args.model)
        try:
            subprocess.run(cmd, check=True, env=autosubs_env())
        except FileNotFoundError:
            raise ScriptError(
                "autosubs not found on PATH; install AutoSubs "
                "(https://github.com/tmoroney/auto-subs) or pass --timings")
        except subprocess.CalledProcessError as exc:
            raise ScriptError("AutoSubs failed with exit code %d" % exc.returncode)
        if not os.path.exists(json_path):
            raise ScriptError("AutoSubs did not write %s" % json_path)
        return json_path

    if not whisper.find_whisper():
        raise ScriptError(
            "Neither AutoSubs nor whisper-cli was found on PATH; install one "
            "of them or pass --timings")
    whisper.transcribe_file(
        audio, json_path, os.path.dirname(json_path), model_name=args.model,
        language=args.lang)
    return json_path


def _refowler(opts):
    return dict(max_primary=opts.max_primary,
                max_secondary=opts.max_secondary, min_len=opts.min_len)


def _print_reflow(data):
    before, after = data["before"], data["after"]
    print("reflowed %d -> %d cues | lines over %d chars: %d -> %d | "
          "dangling endings: %d -> %d"
          % (before["lines"], after["lines"], data["max_primary"],
             before["over_max"], after["over_max"],
             before["dangling"], after["dangling"]))


def align_main(argv):
    parser = build_parser()
    args = parser.parse_args(argv)
    opts = Options(offset=args.offset, min_dur=args.min_dur, gap=args.gap,
                   hold=args.hold, linger=args.linger,
                   max_primary=args.max_chars,
                   max_secondary=args.max_chars_secondary,
                   min_len=args.min_len)
    try:
        opts.validate()
        os.makedirs(args.outdir, exist_ok=True)
        if args.rebreak:
            _print_reflow(apply_reflow(
                args.en, args.zh, backup=not args.no_backup, **_refowler(opts)))

        primary, secondary = read_pair(args.en, args.zh)
        timings_path = args.timings if args.timings else ensure_transcript(args)
        result = align_scripts(primary, secondary, timings_path, opts)
        summary = result["summary"]
        print("tokens: script=%d transcript=%d matched=%d (%.1f%%)"
              % (summary["script_tokens"], summary["transcript_tokens"],
                 summary["matched"], summary["match_pct"]))
        for warning in summary["warnings"]:
            print("warning: " + warning["text"])
        paths = export_files(result, args.en, args.zh, args.outdir)
    except (ScriptError, ValueError) as exc:
        print("error: %s" % exc, file=sys.stderr)
        return 1

    print("cues: %d  |  first %.2fs  last %.2fs  |  text held through %d short pauses"
          % (summary["cues"], summary["first"], summary["last"],
             summary["pauses_bridged"]))
    print("wrote %s -> %s" % (", ".join(os.path.basename(p) for p in paths),
                              os.path.abspath(args.outdir)))
    return 0


def reflow_main(argv):
    parser = argparse.ArgumentParser(
        prog="script2subs reflow",
        description="Re-flow a 1:1 script pair at phrase boundaries. Text is "
                    "never changed; only line breaks move.")
    parser.add_argument("--en", default="english.txt", help="primary script")
    parser.add_argument("--zh", default="chinese.txt", help="second script")
    _add_reflow_args(parser)
    parser.add_argument("--dry-run", action="store_true",
                        help="print the summary without writing")
    parser.add_argument("--no-backup", action="store_true",
                        help="do not write .orig copies before rewriting")
    args = parser.parse_args(argv)
    try:
        if args.dry_run:
            from .tools import preview
            data = preview(args.en, args.zh, max_primary=args.max_chars,
                           max_secondary=args.max_chars_secondary,
                           min_len=args.min_len)
        else:
            data = apply_reflow(args.en, args.zh,
                                backup=not args.no_backup,
                                max_primary=args.max_chars,
                                max_secondary=args.max_chars_secondary,
                                min_len=args.min_len)
    except ScriptError as exc:
        print("error: %s" % exc, file=sys.stderr)
        return 1
    _print_reflow(data)
    if args.dry_run:
        print("dry run: nothing written")
    else:
        print("rewrote %s and %s" % (args.en, args.zh))
    return 0


def resolve_main(argv):
    """Talk to an open DaVinci Resolve: status, import audio, send captions."""
    from . import resolve as rs

    parser = argparse.ArgumentParser(
        prog="script2subs resolve",
        description="Read the current Resolve timeline, render its audio for "
                    "transcription, and place aligned captions back on it.")
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("status", help="report whether Resolve is reachable")
    sub.add_parser("timeline", help="print the current project and timeline")

    imp = sub.add_parser("import-audio", help="render the timeline audio to WAV")
    imp.add_argument("--out", default=".", help="folder for the WAV (default: .)")
    imp.add_argument("--track", type=int, action="append", dest="tracks",
                     help="audio track to include (repeatable; default: all)")
    imp.add_argument("--use-in-out", action="store_true",
                     help="render the timeline in/out range instead of all")

    send = sub.add_parser("send", help="align scripts and place captions")
    _add_timing_args(send)
    send.add_argument("--timings", required=True,
                      help="AutoSubs JSON or SRT of the narration")
    send.add_argument("--mode", choices=["bilingual", "primary", "secondary"],
                      default="bilingual", help="caption text (default: bilingual)")
    send.add_argument("--track", default="new",
                      help="1-based video track, or 'new' (default)")
    send.add_argument("--conflict",
                      choices=["new_track", "replace", "skip"],
                      default="new_track",
                      help="how to handle clips on the target track")

    args = parser.parse_args(argv)
    try:
        if args.action == "status":
            info = rs.status()
            print(json.dumps(info, indent=2))
            return 0 if info.get("available") else 1

        if args.action == "timeline":
            info = rs.timeline_info()
            print("%s / %s" % (info["project"], info["timeline"]))
            print("%.3f fps · start %s · %.2fs · %d video / %d audio tracks"
                  % (info["fps"], info["start_tc"], info["duration_seconds"],
                     info["video_tracks"], info["audio_tracks"]))
            return 0

        if args.action == "import-audio":
            last = {"pct": -10}

            def progress(phase, pct):
                if phase == "rendering" and pct - last["pct"] < 10:
                    return
                last["pct"] = pct
                print("  %s %d%%" % (phase, pct))

            result = rs.export_timeline_audio(
                os.path.abspath(os.path.expanduser(args.out)),
                args.tracks or [], args.use_in_out, progress=progress)
            if result.get("cancelled"):
                print("cancelled")
                return 2
            if not result.get("ok"):
                raise ScriptError(result.get("error") or "audio render failed")
            print("wrote %s" % result["path"])
            print("audio starts at the timeline's %.3fs mark — pass "
                  "--offset %.3f when aligning"
                  % (result["offset_seconds"], result["offset_seconds"]))
            return 0

        if args.action == "send":
            opts = Options(offset=args.offset, min_dur=args.min_dur,
                           gap=args.gap, hold=args.hold, linger=args.linger,
                           max_primary=args.max_chars,
                           max_secondary=args.max_chars_secondary,
                           min_len=args.min_len)
            primary, secondary = read_pair(args.en, args.zh)
            result = align_scripts(primary, secondary, args.timings, opts)
            sent = rs.insert_captions(result["cues"], mode=args.mode,
                                      track=args.track, conflict=args.conflict)
            print("placed %d caption(s) on video track %d%s"
                  % (sent["placed"], sent["track"],
                     " (new)" if sent["created_track"] else ""))
            if sent["skipped"]:
                print("skipped %d cue(s) outside the timeline or occupied"
                      % sent["skipped"])
            for warning in sent["errors"]:
                print("warning: %s" % warning)
            return 0
    except (ScriptError, ValueError) as exc:
        print("error: %s" % exc, file=sys.stderr)
        return 1
    return 0


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] in ("ui", "serve"):
        from .ui.app import main as ui_main
        return ui_main(argv[1:])
    if argv and argv[0] == "reflow":
        return reflow_main(argv[1:])
    if argv and argv[0] == "align":
        return align_main(argv[1:])
    if argv and argv[0] == "resolve":
        return resolve_main(argv[1:])
    return align_main(argv)


if __name__ == "__main__":
    sys.exit(main())
