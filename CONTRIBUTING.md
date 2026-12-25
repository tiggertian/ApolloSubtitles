# Contributing to ApolloSubtitles

Thanks for helping. ApolloSubtitles is a small, dependency-free tool, and the
principles below keep it that way.

## Ground rules

- **Never change the user's script text.** Alignment and re-flow decide *when*
  and *where* lines break — never *what* they say. Any change that rewrites,
  trims, corrects, or normalizes script characters is a bug. The re-flow code
  already verifies this by comparing whitespace-stripped text and refusing to
  write if anything differs; keep that guarantee intact.
- **Stdlib only at runtime.** The server, CLI, and pipeline use the Python
  standard library. `pywebview` is an optional extra for the desktop window. Add
  a runtime dependency only if there is no reasonable stdlib path, and discuss
  it first.
- **One cue per script line.** Don't introduce cue merging or splitting that
  breaks the line-for-line contract with the paired script.
- **The local app stays local.** Bind to `127.0.0.1`, keep the per-session
  token and origin checks on state-changing requests, and never expose arbitrary
  file reads beyond the selected media.

## Getting set up

```bash
python -m pip install -e ".[dev]"
python -m unittest discover -s tests -v
```

The test suite generates its own synthetic fixtures — no example files are
checked in. And the app:

```bash
apollosubtitles ui            # native window / Chrome app / browser
apollosubtitles ui --no-window
```

## Where things live

- `apollosubtitles/pipeline.py` — the shared path both the CLI and UI call.
- `apollosubtitles/align.py` — sequence alignment; the heart of the timing.
- `apollosubtitles/rebreak.py` and `apollosubtitles/langs.py` — re-flow, including CJK
  rules. Changes here are the easiest to get subtly wrong; add tests.
- `apollosubtitles/project/` — `.apollo` document model, validated invertible
  operations, undo history, atomic persistence, migrations, diagnostics, and the
  single export path (the CLI/classic UI convert alignment results to projects).
- `apollosubtitles/captions/` — source transcript loading, deterministic
  segmentation presets, caption proposals, and non-destructive reconciliation
  that preserves manually edited cues.
- `apollosubtitles/ui/` — local server (`server.py`), launcher (`app.py`), the
  classic no-build SPA in `static/`, and the typed Vite workspace source in
  `workspace/` (build with `npm run build:workspace`; built assets live in
  `static/workspace/` and are checked in).
- `tests/` — unit tests plus live-server integration tests.

## Tests

- Add a test for every behavior change, especially in re-flow, alignment, and
  the server's request handling.
- The server tests start a real `ThreadingHTTPServer` on an ephemeral port and
  exercise real HTTP; prefer extending them over mocking.
- Keep tests hermetic: write to temporary directories, don't depend on the
  client narration files (they're gitignored).
- Run the full suite before opening a pull request; CI runs 3.10–3.13.

## Changing output format

The SRT, WebVTT, ASS, and timing-report formats are user-facing. If you change
them or add a format, update the writers, the CLI/UI format plumbing, the tests,
and the README together, and mention the change in your pull request.
Byte-stability of existing output is a feature — if a refactor shouldn't change
output, verify it didn't.

## Pull requests

- Keep changes focused; one concern per pull request.
- Describe *why*, not just *what*. Screenshots help for UI changes.
- Match the existing style: small modules, clear names, comments only where the
  logic isn't obvious.

## Attribution

ApolloSubtitles uses whisper.cpp (MIT) and AutoSubs (MIT, bundled in the macOS
app) for local transcription. Don't copy either project's source into this
repository — they are invoked as external tools. If you add a dependency or
borrow an algorithm, note its license and add it to [NOTICE](NOTICE).
