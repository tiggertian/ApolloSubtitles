"""Command line entry point.

    apollosubtitles --audio narration.wav
    apollosubtitles --timings narration.json
    apollosubtitles ui
    apollosubtitles reflow --dry-run
    apollosubtitles resolve status
    apollosubtitles resolve import-audio --out .
    apollosubtitles resolve send --timings narration.json

The flat form (no subcommand) aligns scripts; `ui`, `reflow` and `models` are
convenience entry points for the desktop app, re-breaking scripts, and local
transcription models.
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
  # transcribe any audio/video locally (whisper.cpp), then time the script
  apollosubtitles --audio narration.mp4

  # reuse an existing AutoSubs JSON, or any SRT/VTT of the narration
  apollosubtitles --timings narration.json

  # export SRT, WebVTT and ASS subtitles together
  apollosubtitles --audio narration.mp4 --formats srt,vtt,ass

  # audio starting 1h into the timeline (Resolve TC 01:00:00:00)
  apollosubtitles --audio narration.wav --offset 3600

  # open the desktop app
  apollosubtitles ui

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
        prog="apollosubtitles",
        description="Time hand-authored subtitle scripts to any audio or "
                    "video using local word timings (whisper.cpp or AutoSubs).",
        epilog=EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter)
    src = p.add_mutually_exclusive_group(required=True)
    src.add_argument("--audio",
                     help="narration audio/video; transcribed locally with "
                          "whisper.cpp (or AutoSubs)")
    src.add_argument("--timings",
                     help="AutoSubs/whisper.cpp .json, or any .srt/.vtt of "
                          "the narration")

    _add_timing_args(p)
    _add_reflow_args(p)

    p.add_argument("--rebreak", action="store_true",
                   help="re-flow both scripts at phrase boundaries before timing "
                        "(text is never altered; .orig backups are written)")
    p.add_argument("--no-backup", action="store_true",
                   help="do not write .orig copies before --rebreak rewrites")

    p.add_argument("--json", help="transcript JSON path (default: alongside the audio)")
    p.add_argument("--model", default="large-v3-turbo",
                   help="whisper.cpp model name or AutoSubs model "
                        "(default: large-v3-turbo)")
    p.add_argument("--lang", default="en",
                   help="narration language code, or 'auto' (default: en)")
    p.add_argument("--force", action="store_true",
                   help="re-transcribe even if the JSON is up to date")
    p.add_argument("--engine", choices=["auto", "whisper", "autosubs"],
                   default="auto",
                   help="transcription engine (default: auto, prefers local "
                        "whisper.cpp when installed)")
    p.add_argument("--no-download", action="store_true",
                   help="do not download a whisper.cpp model automatically")
    p.add_argument("--formats", default="srt",
                   help="comma-separated subtitle formats: srt, vtt, ass "
                        "(default: srt)")
    p.add_argument("--no-forced-alignment", action="store_true",
                   help="skip AutoSubs' MMS word-level refinement")
    p.add_argument("--version", action="version", version="%(prog)s " + __version__)
    return p


def ensure_transcript(args):
    """Return the path of a transcript JSON, running a transcriber if needed.

    A local whisper.cpp binary is preferred when available because it needs no
    AutoSubs install and downloads its model on first use. AutoSubs remains a
    supported alternative.
    """
    audio = os.path.abspath(args.audio)
    if not os.path.exists(audio):
        raise ScriptError("Media not found: %s" % audio)
    json_path = os.path.abspath(
        args.json or os.path.splitext(audio)[0] + ".json")

    if not args.force and os.path.exists(json_path) \
            and os.path.getmtime(json_path) >= os.path.getmtime(audio):
        print("reusing transcript %s" % json_path)
        return json_path

    engine = getattr(args, "engine", "auto")
    whis_bin = whisper.find_whisper()
    if engine == "autosubs":
        use_whisper = False
    elif engine == "whisper":
        use_whisper = True
    else:
        use_whisper = bool(whis_bin)

    if use_whisper:
        if not whis_bin and engine == "whisper":
            raise ScriptError(
                "whisper-cli was not found. Install whisper.cpp (e.g. "
                "`brew install whisper-cpp`) or set WHISPER_BIN.")
        model = whisper.ensure_model(
            args.model, allow_download=not args.no_download,
            progress=lambda name, got, total: print(
                "  %s: %.0f%%" % (name, 100.0 * got / total)
                if total else "  %s: %.1f MB" % (name, got / 1048576.0)))
        if not model:
            raise ScriptError(
                "No whisper.cpp model found. Run `apollosubtitles models download` "
                "or pass --timings.")
        whisper.transcribe_file(
            audio, json_path, os.path.dirname(json_path),
            model_name=model["name"], language=args.lang)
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

    raise ScriptError(
        "No transcription engine found. Install whisper.cpp "
        "(`brew install whisper-cpp`) and run `apollosubtitles models download`, "
        "install AutoSubs, or pass --timings.")


def models_main(argv):
    """Manage local whisper.cpp models: list, download, path."""
    parser = argparse.ArgumentParser(
        prog="apollosubtitles models",
        description="List and download local whisper.cpp models for "
                    "transcription (no AutoSubs required).")
    sub = parser.add_subparsers(dest="action")
    sub.add_parser("list", help="show installed and downloadable models")
    dl = sub.add_parser("download", help="download a model")
    dl.add_argument("name", nargs="?", default=whisper.DEFAULT_MODEL,
                    help="model name (default: %s)" % whisper.DEFAULT_MODEL)
    sub.add_parser("path", help="print the model folder")
    args = parser.parse_args(argv)
    action = args.action or "list"
    try:
        if action == "path":
            print(whisper.model_dir())
            return 0
        if action == "download":
            def progress(name, got, total):
                if total:
                    print("  %s: %.0f%%" % (name, 100.0 * got / total))
            path = whisper.download_model(args.name, progress=progress)
            print("model ready: %s" % path)
            return 0
        installed = {m["name"]: m for m in whisper.find_models()}
        print("installed (%s):" % whisper.model_dir())
        if not installed:
            print("  (none)")
        for model in whisper.find_models():
            print("  %-28s %6.0f MB  %s"
                  % (model["name"], model["size"] / 1048576.0, model["path"]))
        print("downloadable:")
        for name in sorted(set(whisper.MODEL_CATALOG) - {"turbo"}):
            filename, mb = whisper.MODEL_CATALOG[name]
            print("  %-16s ~%5d MB  (%s)" % (name, mb, filename))
        return 0
    except ScriptError as exc:
        print("error: %s" % exc, file=sys.stderr)
        return 1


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
        paths = export_files(result, args.en, args.zh, args.outdir,
                             formats=args.formats)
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
        prog="apollosubtitles reflow",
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
        prog="apollosubtitles resolve",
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
    if argv and argv[0] == "models":
        return models_main(argv[1:])
    return align_main(argv)


if __name__ == "__main__":
    sys.exit(main())
