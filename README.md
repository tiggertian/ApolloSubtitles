# ApolloSubtitles

**Free, open-source subtitles — verbatim, timed to your narration.**

You write the script. You record the narration. ApolloSubtitles transcribes any audio
or video locally, lines your hand-authored script up against the word-level
timings, and exports subtitles that say exactly what you wrote — in one
language or two — as SRT, WebVTT, or ASS files.

- **Verbatim.** Your script text is never rewritten, paraphrased, or
  auto-corrected. Alignment only decides *when* each line appears.
- **Bilingual by design.** Keep a primary and a secondary script as a strict
  line-for-line pair and get a single stacked track with both languages.
- **CJK-aware.** Line re-flow and reading-speed checks understand Chinese
  (and other CJK scripts) — character-based wrapping, punctuation-aware breaks.
- **One cue per script line.** Re-flow at phrase boundaries instead of
  guessing breaks that split words.
- **Review built in.** A local desktop app plays the audio, highlights each
  cue, flags lines that are too fast or too long, and lets you tweak timing
  without leaving the window.
- **Editable projects and automatic captions.** The project workspace saves a
  portable `.apollo` document with caption tracks, media references, settings,
  and styles. Media alone can be transcribed and segmented into editable
  captions with undo/redo, autosave, diagnostics, and SRT/WebVTT/ASS export.
- **Local-first and self-contained.** The macOS app bundles the AutoSubs CLI
  and `ffmpeg`, so transcription works with no separate install (models
  download once on first use) — no account, API key, or upload required.
  whisper.cpp is also supported when installed.

ApolloSubtitles is an independent project. whisper.cpp and
[AutoSubs](https://github.com/tmoroney/auto-subs) are external MIT projects (the
macOS app bundles the AutoSubs CLI); ApolloSubtitles calls their command-line
tools and reads their JSON output, and does
all of the alignment, re-flow, pairing, diagnostics, UI, and subtitle
generation itself. See [NOTICE](NOTICE).

---

## How it works

```
narration audio/video ──▶ whisper.cpp (or AutoSubs) ──▶ word timings (JSON)
                                                                 │
your primary script ─┐                                           ▼
your secondary script ┴──▶ ApolloSubtitles ── sequence-align ──▶ time each line ──▶ SRT/VTT/ASS + report
```

1. **A local engine listens.** AutoSubs (bundled in the macOS app) or
   whisper.cpp transcribes any audio or video; AutoSubs can also refine with
   MMS forced alignment.
2. **ApolloSubtitles aligns.** Your script's words are matched against the
   transcript with a global (Needleman–Wunsch) sequence alignment. Exact matches
   anchor the timing; words that were paraphrased or mis-heard are interpolated
   between their neighbours.
3. **One cue per line.** Each script line becomes one cue, timed from its first
   and last matched word. Short pauses are bridged so the text doesn't blink
   off and on; very short cues are lengthened; optional offsets line the result
   up with a timeline that doesn't start at zero.
4. **Export.** Primary, secondary, and bilingual files as SRT, WebVTT, or
   ASS (any combination), plus a `timing_report.csv` you can open while
   reviewing.

## Install

### macOS app (no Python required)

Download the latest `ApolloSubtitles-*.dmg` from the
[Releases](https://github.com/tiggertian/apollosubtitles/releases) page, open it,
drag **ApolloSubtitles** to Applications, and double-click it. Release builds
are Developer ID signed and notarized by Apple, so there is no quarantine flag
to clear and no Terminal command to run.

The app bundles Python, the frontend, and the AutoSubs CLI with its `ffmpeg`
sidecar, so transcription works with no separate install. Models download on
first use, and AutoSubs' optional MMS forced-alignment weights are **CC BY-NC
4.0 (non-commercial)**; see [NOTICE](NOTICE). You can also feed ApolloSubtitles
existing timings JSON/SRT/VTT.

The same bundle exposes the CLI:

```bash
ln -sf "/Applications/ApolloSubtitles.app/Contents/MacOS/apollosubtitles-cli" /usr/local/bin/apollosubtitles
apollosubtitles --version
```

To build without the embedded engine (roughly 136 MB smaller), pass
`BUNDLE_AUTOSUBS=0`; then install whisper.cpp (`brew install whisper-cpp`) or
AutoSubs, or bring your own timings.

### From source or PyPI

ApolloSubtitles needs **Python 3.10+**. For transcription, install whisper.cpp
(`brew install whisper-cpp`, or set `WHISPER_BIN`) or AutoSubs on your `PATH`.
ApolloSubtitles downloads a whisper.cpp model on first use (`apollosubtitles models download`).
If you already have word timings (JSON) or any SRT/VTT of the narration, you
can use ApolloSubtitles without either transcription engine.

```bash
git clone <your-repo-url> apollosubtitles
cd apollosubtitles
python -m pip install -e .
```

That installs the `apollosubtitles` command. For the desktop window, install the
optional UI dependency (recommended):

```bash
python -m pip install -e ".[ui]"      # adds pywebview
```

**No install needed.** The CLI and server are stdlib-only, so you can run
straight from a checkout. On macOS, double-click `ApolloSubtitles.command` to open
the dashboard, or run `python3 -m apollosubtitles ui`.

Without `pywebview`, `apollosubtitles ui` still works: it looks for a Chrome,
Chromium, or Edge install and opens a chromeless app window, and falls back to
your default browser. The server always binds to `127.0.0.1`.

## Quickstart

```bash
# 1. transcribe any audio/video locally, then time your scripts to it
apollosubtitles --audio narration.mp4

# 2. or reuse AutoSubs/whisper.cpp JSON, SRT, or VTT you already have
apollosubtitles --timings narration.json

# 3. export SRT + WebVTT + ASS together
apollosubtitles --audio narration.mp4 --formats srt,vtt,ass

# 4. open the desktop app
apollosubtitles ui
```

Defaults: primary `english.txt`, secondary `chinese.txt`, output `.`. Override
with `--en`, `--zh`, `--outdir`.

By default you get four files (add `--formats vtt,ass` for WebVTT and ASS
copies of each):

| File | What it is |
| --- | --- |
| `english.srt` | Primary-language cues |
| `chinese.srt` | Secondary-language cues (same timings) |
| `bilingual.srt` | Both languages stacked in one cue — **use this one in Resolve** |
| `timing_report.csv` | Per-cue timing, CPS, gaps, and flags for review |

| Format | Best for |
| --- | --- |
| SRT | Editors (Resolve, Premiere, etc.) and most players |
| WebVTT `.vtt` | HTML5 video and web players |
| ASS `.ass` | Styled subtitle tracks (fonts, outline, positioning) |

## The script contract

- Two plain-text files, one line per cue.
- They must have **exactly the same number of lines** — line *N* in one is line
  *N* in the other. Blank lines are dropped, so leave no gaps in either file.
- Write the text the way you want it to read on screen. ApolloSubtitles will not
  change a single character of it. If a re-flow step would, it refuses.

If the line counts differ, ApolloSubtitles stops with a message telling you which
file has how many lines.

## Re-flowing long lines

Aligned scripts often have lines too long to read comfortably. `apollosubtitles
reflow` re-breaks both files at phrase boundaries — **without changing the
text** — and writes `.orig` backups the first time. Preview it before writing:

```bash
apollosubtitles reflow --dry-run          # show what would change
apollosubtitles reflow                    # apply, keeping .orig copies
apollosubtitles reflow --max-chars 38 --max-chars-secondary 18 --min-len 16
```

The re-flow keeps every character: it strips whitespace and compares the
original and re-broken text, and aborts if anything would change. For CJK
scripts it wraps by character at sentence and clause punctuation; for
space-delimited scripts it wraps at word boundaries. You can also do this as
part of alignment with `apollosubtitles align --rebreak`.

## Diagnostics

The report and the UI flag cues worth a second look:

- **over-limit** — a line longer than `--max-chars` (primary) or
  `--max-chars-secondary`.
- **reading-speed** — above 20 characters/second (Latin) or 9 characters/second
  (CJK), Netflix-style thresholds.
- **too-short** — a cue shorter than `--min-dur`.
- **dangling** — the line ends on an English function word ("the", "and", …).
- **low-match** / **unmatched** — the script and the transcript disagree in
  enough places that the timing may be wrong; usually means the audio and
  script don't correspond.

The CLI prints a one-line summary plus any warnings after each run.

## Timing options

| Flag | Default | Effect |
| --- | --- | --- |
| `--offset SECONDS` | `0` | Added to every cue. Use when the timeline doesn't start at `00:00:00:00`. |
| `--min-dur SECONDS` | `0.8` | Cue is stretched to at least this long. |
| `--gap SECONDS` | `0` | Blank left between cues. `0` butt-joins them, which avoids a one-frame flicker at 24 fps. |
| `--hold SECONDS` | `1.0` | Pauses up to this long are bridged — text stays up instead of blinking. |
| `--linger SECONDS` | `0.4` | Each cue holds this long past its last word. |
| `--max-chars N` | `42` | Primary line length target. |
| `--max-chars-secondary N` | `20` | Secondary line length target. |
| `--min-len N` | `18` | Minimum characters per primary re-flow line. |

Transcription flags for `--audio`: `--engine auto|whisper|autosubs`
(default `auto`, prefers local whisper.cpp), `--model` (default
`large-v3-turbo`), `--lang` (default `en`, or `auto`), `--no-download`
(never fetch a model automatically), `--json`, `--force`,
`--no-forced-alignment`, `--no-backup`.

## Models and transcription engines

```bash
apollosubtitles models list                    # installed + downloadable models
apollosubtitles models download small          # fetch a smaller/faster model
apollosubtitles models path                    # where models live
```

Available downloads: `tiny` (~32 MB), `base` (~60 MB), `small` (~190 MB),
`medium` (~540 MB), `large-v3-turbo` (~575 MB, default), `large-v3`
(~1.1 GB). Models come from `ggerganov/whisper.cpp` on Hugging Face; set
`WHISPER_MODEL_BASE` to use a mirror, or `WHISPER_MODEL` to point at an
existing ggml `.bin`. whisper.cpp is used automatically whenever its
`whisper-cli` binary is on `PATH` (or `WHISPER_BIN`); AutoSubs is used when
whisper.cpp is not available, or force either with `--engine`.

## Using it in DaVinci Resolve

1. Import `bilingual.srt` into the Media Pool (**File → Import → Subtitle**).
2. Drag it onto the timeline, or right-click → **Insert Selected Subtitles to
   Timeline Using Timecode**.
3. The timeline's start timecode must match where the narration starts. If the
   timeline starts at `00:00:00:00`, no offset is needed. If it starts later
   (say `01:00:00:00`), add `--offset 3600` when aligning.
4. The bilingual file is one stacked track, so both languages stay in sync and
   move together.

For social cuts you can also burn the subtitles in directly for a consistent
look across platforms.

## The desktop app

`apollosubtitles ui` opens the classic four-step script workflow in a native
window:

1. **Source** — pick any audio or video. Don't have timings yet? Transcribe
   from the app with whisper.cpp (or AutoSubs): choose a model and language,
   run it, and its log streams in the window.
2. **Scripts** — pick the primary/secondary pair. The app checks they're 1:1
   and lets you preview and apply re-flow with a live diff.
3. **Review** — run the alignment, then scrub the audio with the cue table
   highlighted in time. Tweak timing knobs and see the stale-result banner until
   you re-run.
4. **Export** — choose SRT, WebVTT, ASS, or all of them, an output folder,
   write the files, and reveal them in your file manager.

### Project workspace

`apollosubtitles ui --workspace` (or the **Classic wizard** link in the
workspace) opens the all-in-one project workspace at `/workspace`:

- create a project from media, or open an existing `.apollo` file;
- import SRT/VTT/ASS subtitles, add tracks, or generate captions locally from
  media alone (transcription → deterministic caption segmenter → proposals);
- preview media with an active-caption overlay, edit text and timing, split or
  merge cues, nudge timings, and review flagged lines (over-limit, reading
  speed, too-short, dangling, low confidence, regeneration conflicts);
- undo/redo every semantic operation, with autosaved projects and history that
  survive a server restart; external on-disk changes raise a conflict instead
  of being overwritten;
- export SRT, WebVTT, and ASS from the same project path used by the CLI.

Every POST on the local server requires the per-session token and a same-origin
`Origin` header; binding stays on `127.0.0.1`. Useful flags:
`--no-window` (headless), `--browser`, `--workspace`, `--port N`,
`--project DIR`.

## Project layout

```
apollosubtitles/
  cli.py          command line entry point (align, reflow, ui)
  pipeline.py     shared alignment pipeline used by the CLI and UI
  align.py        Needleman–Wunsch sequence alignment + interpolation
  timings.py      AutoSubs/whisper.cpp JSON, SRT and VTT loading → tokens
  cues.py         per-line cue timing (hold, linger, min-dur, gap)
  rebreak.py      text-preserving re-flow (Latin + CJK)
  langs.py        CJK detection, joiners, CPS thresholds
  diagnostics.py  per-cue flags and run-level warnings
  srt.py          SRT, WebVTT, ASS and timing-report writers
  text.py         tokenizer and line reader
  tools.py        reflow preview/apply with the verbatim guarantee
  errors.py       user-facing error type
  project/        .apollo project model, operations, undo history, atomic storage, export
  captions/       transcript loading, deterministic segmentation, proposals/reconciliation
  ui/             local HTTP server, desktop launcher, classic static SPA
  ui/workspace/   typed Vite workspace frontend (separate state/commands/views)
  ui/static/workspace/  built workspace assets shipped in the package
site/             Vite landing page (GitHub Pages: actions/deploy-pages)
tests/            unit and integration tests (fixtures generated at runtime)
```

Build the workspace frontend after changing `apollosubtitles/ui/workspace/`:

```bash
npm ci
npm run build:workspace
```

`packaging/build_app.sh` runs the same Vite build before PyInstaller.

## Packaging a macOS app

`packaging/build_app.sh` builds `dist/ApolloSubtitles.app` with PyInstaller. The
bundle opens the dashboard on double-click **and** works as the `apollosubtitles`
CLI — no Python needed on the target machine:

```bash
./packaging/build_app.sh                  # build dist/ApolloSubtitles.app
open "dist/ApolloSubtitles.app"               # GUI dashboard
dist/ApolloSubtitles.app/Contents/MacOS/apollosubtitles-cli --version   # CLI

# optional: put the CLI on your PATH
ln -sf "$PWD/dist/ApolloSubtitles.app/Contents/MacOS/apollosubtitles-cli" /usr/local/bin/apollosubtitles
```

For release artifacts, run `./packaging/make_dist.sh` — it builds the app and
writes a DMG (drag-to-Applications installer) plus a `.zip` under `dist/`, named
with the version and architecture.

Releases are automated: push a version tag and
[`.github/workflows/release.yml`](.github/workflows/release.yml) builds on a
macOS runner, runs the tests, and attaches the DMG + zip to the GitHub Release.

```bash
git tag v0.5.0 && git push origin v0.5.0
```

The build defaults to `python3.14` (override with `PYTHON=/path/to/python3.14`)
and installs PyInstaller + pywebview into `.build-venv/`. The bundle includes
Python, the `ui/static` frontend, and by default the AutoSubs CLI with its
`ffmpeg` sidecar in `Contents/Resources/bin` (about 136 MB), so transcription
works with no separate install. Pass `BUNDLE_AUTOSUBS=0` to build without it
and rely on an external `whisper-cli` or `autosubs`, or bring existing timings
JSON/SRT/VTT.

```bash
./packaging/build_app.sh                      # embeds AutoSubs (fetches it once)
BUNDLE_AUTOSUBS=0 ./packaging/build_app.sh    # smaller build, no embedded engine
./packaging/fetch_autosubs.sh                 # prefetch AutoSubs into .cache/
```

Only the AutoSubs **CLI** is embedded — the `autosubs` and `ffmpeg` binaries,
not the whole GUI app — and the build ships the MIT notices for the bundled
components. The binary is found automatically (you can override the path with
`AUTOSUBS_BIN`). Models are **not** bundled; AutoSubs downloads them on first
use. **Licensing:** AutoSubs itself is MIT, but its optional MMS
forced-alignment weights are **CC BY-NC 4.0** (non-commercial) — do not
distribute builds that use those weights commercially.

Release builds are Developer ID signed and notarized when these GitHub Actions
secrets are configured (tagged releases refuse to publish without them):

- `APPLE_CERTIFICATE_P12` — base64 of a Developer ID Application `.p12`
  certificate, plus `APPLE_CERTIFICATE_PASSWORD` and `APPLE_TEAM_ID`
- Notarization credentials: either `APPLE_ID` +
  `APPLE_APP_SPECIFIC_PASSWORD`, or an App Store Connect API key
  (`APPLE_API_KEY_P8` with the `.p8` contents, `APPLE_API_KEY_ID`, and
  `APPLE_API_ISSUER_ID`)

To build and notarize locally, pass the same values through the environment:

```bash
SIGN_IDENTITY="Developer ID Application: Your Name (TEAMID)" NOTARIZE=1 \
  APPLE_ID="you@example.com" APPLE_APP_SPECIFIC_PASSWORD="xxxx-xxxx-xxxx-xxxx" \
  APPLE_TEAM_ID="TEAMID" ./packaging/make_dist.sh
```

Locally built apps without `SIGN_IDENTITY` are only ad-hoc signed, so Gatekeeper
will still warn when opening them.

## Development

```bash
python -m pip install -e ".[dev]"
python -m unittest discover -s tests -v
```

The suite covers alignment, re-flow (Latin and CJK), diagnostics, SRT/VTT/ASS
export, whisper.cpp model selection, the full demo pipeline, and a live local
server (routes, token/origin checks, Range requests, align → export). CI runs
it on Python 3.10–3.13.

## License and attribution

MIT — see [LICENSE](LICENSE). ApolloSubtitles is an independent project that
invokes [whisper.cpp](https://github.com/ggerganov/whisper.cpp) (MIT) and
[AutoSubs](https://github.com/tmoroney/auto-subs) (MIT) by tmoroney and
contributors for local transcription (the macOS app bundles the AutoSubs CLI);
it reads their JSON output and includes no source from either project. See
[NOTICE](NOTICE).
