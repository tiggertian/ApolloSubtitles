"""Local HTTP server for the ApolloSubtitles desktop UI.

Exposes a small JSON API on 127.0.0.1:

    GET  /api/state           current paths, options, result and job
    POST /api/state           set paths and/or options
    GET  /api/browse          list a directory (path picker)
    POST /api/reflow          preview or apply a script reflow
    POST /api/align           run the alignment
    POST /api/transcribe      start an AutoSubs transcription job
    GET  /api/job             poll the transcription job
    POST /api/export          write the SRTs and timing report
    GET  /api/transcript      read the transcript as editable units
    POST /api/transcript      save edited units and point timings at them
    POST /api/cue             nudge one cue's in/out time
    POST /api/reveal          show a file in the OS file manager
    GET  /api/media           stream the selected audio/video (Range aware)
    GET  /api/resolve/status  is Resolve reachable, and its version
    GET  /api/resolve/timeline  current project/timeline details
    GET  /api/resolve/template  the caption Text+ template in the pool
    POST /api/resolve/import-audio  render the timeline audio to a WAV
    GET  /api/render          poll the audio-render job
    POST /api/render/cancel   stop the audio-render job
    POST /api/resolve/send    place the aligned captions on the timeline

Every POST needs the per-session token in `X-ApolloSubtitles-Token`. Requests
carrying a foreign `Origin` are rejected.
"""

import json
import mimetypes
import os
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import asdict
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from .. import __version__
from .. import resolve
from .. import whisper
from ..autosubs import autosubs_command, autosubs_env, find_autosubs
from ..diagnostics import cue_flags, summarize
from ..errors import ScriptError
from ..langs import display_chars, is_cjk_script
from ..pipeline import (EXPORT_MODES, Options, align_scripts, export_files,
                        normalize_formats, read_pair)
from ..timings import load
from ..tools import preview, reflow
from ..text import read_lines

STATIC_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")
AUDIO_EXT = {".wav", ".mp3", ".m4a", ".aac", ".flac", ".ogg", ".oga",
             ".opus", ".aif", ".aiff", ".wma", ".m4b"}
VIDEO_EXT = {".mp4", ".mov", ".m4v", ".mkv", ".webm", ".avi", ".mts",
             ".m2ts", ".ts", ".flv", ".wmv", ".mpg", ".mpeg", ".3gp"}
MEDIA_EXT = AUDIO_EXT | VIDEO_EXT
MODEL_RE = re.compile(r"^[A-Za-z0-9._-]{1,40}$")
LANG_RE = re.compile(r"^[A-Za-z][A-Za-z-]{0,11}$")
MAX_BODY = 1 << 20
CHUNK = 64 * 1024


def _media_info(path):
    path = os.path.expanduser(path or "")
    if not path or not os.path.isfile(path):
        return None
    ext = os.path.splitext(path)[1].lower()
    if ext in VIDEO_EXT:
        kind = "video"
    elif ext in AUDIO_EXT:
        kind = "audio"
    else:
        kind = None
    return {
        "path": os.path.abspath(path),
        "name": os.path.basename(path),
        "ext": ext,
        "kind": kind,
        "size": os.path.getsize(path),
        "mtime": os.path.getmtime(path),
    }


def _script_info(path):
    path = os.path.expanduser(path or "")
    if not path or not os.path.isfile(path):
        return None
    lines = read_lines(path)
    return {
        "path": os.path.abspath(path),
        "name": os.path.basename(path),
        "lines": len(lines),
        "cjk": is_cjk_script(lines),
        "bytes": os.path.getsize(path),
    }


def _file_info(path):
    path = os.path.expanduser(path or "")
    if not path or not os.path.isfile(path):
        return None
    return {
        "path": os.path.abspath(path),
        "name": os.path.basename(path),
        "bytes": os.path.getsize(path),
        "mtime": os.path.getmtime(path),
    }


def _sibling_timings(media_path):
    """Find a timings file beside the media: <stem>.json, .edited.json or .srt."""
    if not media_path:
        return ""
    stem = os.path.splitext(media_path)[0]
    for suffix in (".json", ".edited.json", ".srt", ".vtt"):
        candidate = stem + suffix
        if os.path.isfile(candidate):
            return os.path.abspath(candidate)
    return ""


class Job:
    """One transcription subprocess (AutoSubs or whisper.cpp), with a log tail."""

    def __init__(self):
        self.lock = threading.Lock()
        self.running = False
        self.lines = []
        self.exit_code = None
        self.command = None
        self.json_path = None
        self.started = None
        self.env = None
        self.missing = None

    def start(self, command, json_path, env=None, missing=None):
        with self.lock:
            if self.running:
                raise ScriptError("A transcription is already running.")
            self.running = True
            self.lines = []
            self.exit_code = None
            self.command = command
            self.json_path = json_path
            self.started = time.time()
            self.env = env
            self.missing = missing
        threading.Thread(target=self._run, args=(command,), daemon=True).start()

    def _append(self, line):
        with self.lock:
            self.lines.append(line.rstrip("\n"))
            if len(self.lines) > 800:
                del self.lines[:200]

    def _run(self, command):
        code = 0
        try:
            proc = subprocess.Popen(
                command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                text=True, bufsize=1, env=self.env or autosubs_env())
            for line in proc.stdout:
                self._append(line)
            code = proc.wait()
        except FileNotFoundError:
            self._append("error: %s" % (self.missing or
                         "autosubs not found on PATH. Install AutoSubs "
                         "from https://github.com/tmoroney/auto-subs"))
            code = 127
        except Exception as exc:  # pragma: no cover - defensive
            self._append("error: %s" % exc)
            code = 1
        finally:
            with self.lock:
                self.running = False
                self.exit_code = code
            if code == 0 and self.json_path and os.path.exists(self.json_path):
                self._append("wrote %s" % self.json_path)

    def snapshot(self):
        with self.lock:
            return {
                "running": self.running,
                "lines": list(self.lines[-200:]),
                "exit_code": self.exit_code,
                "command": self.command,
                "json_path": self.json_path,
                "json_ready": bool(self.json_path and os.path.exists(self.json_path)),
                "started": self.started,
            }


class RenderJob:
    """One timeline-audio render in Resolve, polled by the UI."""

    def __init__(self, on_done=None):
        self.lock = threading.Lock()
        self.on_done = on_done
        self.running = False
        self.phase = "idle"
        self.progress = 0
        self.lines = []
        self.started = None
        self.finished = None
        self.result = None
        self.error = None
        self.cancel_event = threading.Event()

    def start(self, session, workdir, audio_tracks, use_in_out):
        with self.lock:
            if self.running:
                raise resolve.ResolveBusy(
                    "An audio render is already running.")
            self.running = True
            self.phase = "setup"
            self.progress = 0
            self.lines = []
            self.result = None
            self.error = None
            self.started = time.time()
            self.finished = None
            self.cancel_event = threading.Event()
            cancel = self.cancel_event
        threading.Thread(
            target=self._run,
            args=(session, workdir, audio_tracks, use_in_out, cancel),
            daemon=True).start()

    def _progress(self, phase, pct):
        with self.lock:
            self.phase = phase
            if isinstance(pct, (int, float)):
                self.progress = max(0, min(100, int(pct)))

    def _run(self, session, workdir, audio_tracks, use_in_out, cancel):
        try:
            result = resolve.export_timeline_audio(
                workdir, audio_tracks, use_in_out, session=session,
                progress=self._progress, cancelled=cancel)
        except Exception as exc:  # surface Resolve errors in the job snapshot
            with self.lock:
                self.running = False
                self.phase = "failed"
                self.error = str(exc)
                self.finished = time.time()
            return
        with self.lock:
            self.result = result
            if result.get("cancelled"):
                self.phase = "cancelled"
            elif result.get("ok"):
                self.phase = "done"
                self.progress = 100
            else:
                self.phase = "failed"
                self.error = result.get("error") or "Audio render failed"
            self.running = False
            self.finished = time.time()
            callback = self.on_done
        if callback and result.get("ok"):
            try:
                callback(result)
            except Exception as exc:  # pragma: no cover - defensive
                with self.lock:
                    self.error = "Could not load the rendered audio: %s" % exc

    def cancel(self):
        self.cancel_event.set()
        return self.snapshot()

    def snapshot(self):
        with self.lock:
            return {
                "running": self.running,
                "phase": self.phase,
                "progress": self.progress,
                "lines": list(self.lines[-50:]),
                "started": self.started,
                "finished": self.finished,
                "result": self.result,
                "error": self.error,
            }


class AppState:
    def __init__(self, project_dir=None, resolve_session=None):
        self.lock = threading.RLock()
        self.token = secrets.token_urlsafe(24)
        self.paths = {"audio": "", "timings": "", "primary": "", "secondary": ""}
        self.options = Options()
        self.export = {"mode": "all", "media_name": True,
                       "formats": ["srt"]}
        self.result = None
        self.job = Job()
        self.outdir = ""
        self.resolve_session = (resolve_session if resolve_session is not None
                                else resolve.Session())
        self.resolve_cache = {}
        self.resolve_status = {
            "available": False, "running": False, "busy": False,
            "version": None, "product": None, "platform": sys.platform,
            "library": resolve.find_library(), "error": None, "checked": False,
        }
        self.render_job = RenderJob(on_done=self._after_render)
        self.audio_dir = tempfile.mkdtemp(prefix="apollosubtitles-audio-")
        self.audio_source = None
        self.last_send = None
        if project_dir:
            self._prefill(project_dir)

    def _after_render(self, result):
        """Adopt a finished timeline-audio render as the current narration."""
        path = result.get("path")
        if not path:
            return
        with self.lock:
            self.paths["audio"] = path
            self.paths["timings"] = ""
            self.result = None
            self.last_send = None
            self.options.offset = float(result.get("offset_seconds") or 0.0)
            self.audio_source = {
                "kind": "timeline",
                "path": path,
                "project": result.get("project"),
                "timeline": result.get("timeline"),
                "fps": result.get("fps"),
                "mark_in": result.get("mark_in"),
                "mark_out": result.get("mark_out"),
                "offset_seconds": result.get("offset_seconds"),
            }

    def _prefill(self, directory):
        directory = os.path.abspath(os.path.expanduser(directory))
        if not os.path.isdir(directory):
            return
        for key, name in (("primary", "english.txt"),
                          ("secondary", "chinese.txt")):
            path = os.path.join(directory, name)
            if os.path.isfile(path):
                self.paths[key] = path
        names = sorted(os.listdir(directory))
        for name in names:
            info = _media_info(os.path.join(directory, name))
            if info and info["kind"]:
                self.paths["audio"] = info["path"]
                break
        timings = _sibling_timings(self.paths["audio"])
        if not timings:
            for name in names:
                if name.lower().endswith(".json") and not name.startswith("."):
                    timings = os.path.join(directory, name)
                    break
        if timings:
            self.paths["timings"] = timings
        self.outdir = directory

    def snapshot(self):
        with self.lock:
            return {
                "version": __version__,
                "paths": dict(self.paths),
                "files": {
                    "audio": _media_info(self.paths["audio"]),
                    "timings": _file_info(self.paths["timings"]),
                    "primary": _script_info(self.paths["primary"]),
                    "secondary": _script_info(self.paths["secondary"]),
                },
                "options": asdict(self.options),
                "export": dict(self.export),
                "outdir": self.outdir,
                "result": self.result,
                "job": self.job.snapshot(),
                "engine": {
                    "autosubs": find_autosubs(),
                    "whisper": whisper.engine_info(),
                    "platform": sys.platform,
                },
                "resolve": dict(self.resolve_status),
                "render": self.render_job.snapshot(),
                "audio_source": dict(self.audio_source) if self.audio_source else None,
                "last_send": self.last_send,
            }


def _safe_child(base, name):
    path = os.path.abspath(os.path.join(base, name))
    if path != base and not path.startswith(base + os.sep):
        return None
    return path


def _edited_timings_candidates(original, fallback_dir):
    """Where to save an edited transcript: beside the source, then a temp dir.

    The stem strips any prior ``.edited`` suffix so repeated edits keep
    rewriting the same file instead of ``x.edited.edited.json``.
    """
    stem = os.path.splitext(os.path.basename(original or ""))[0]
    if stem.endswith(".edited"):
        stem = stem[:-len(".edited")]
    stem = stem or "transcript"
    candidates = []
    if original:
        directory = os.path.dirname(os.path.abspath(original))
        if directory:
            candidates.append(os.path.join(directory, stem + ".edited.json"))
    fallback = os.path.join(fallback_dir, stem + ".edited.json")
    if fallback not in candidates:
        candidates.append(fallback)
    return candidates


def _reveal(path):
    path = os.path.abspath(os.path.expanduser(path))
    if not os.path.exists(path):
        raise ScriptError("Path not found: %s" % path)
    if sys.platform == "darwin":
        cmd = ["open", "-R", path] if os.path.isfile(path) else ["open", path]
    elif os.name == "nt":
        cmd = ["explorer", "/select,", path] if os.path.isfile(path) else ["explorer", path]
    else:
        cmd = ["xdg-open", os.path.dirname(path) if os.path.isfile(path) else path]
    subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


class Handler(BaseHTTPRequestHandler):
    server_version = "ApolloSubtitles/" + __version__
    protocol_version = "HTTP/1.1"
    state = None  # set by make_server

    # ------------------------------------------------------------------ utils
    def log_message(self, fmt, *args):
        pass

    def _send_bytes(self, body, status=200, ctype="application/json; charset=utf-8",
                    extra=None):
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cache-Control", "no-store")
        for key, value in (extra or []):
            self.send_header(key, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, obj, status=200):
        self._send_bytes(json.dumps(obj, ensure_ascii=False).encode("utf-8"),
                         status=status)

    def _error(self, message, status=400):
        self._json({"error": str(message)}, status=status)

    def _read_json(self):
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            raise ScriptError("Invalid Content-Length")
        if length > MAX_BODY:
            raise ScriptError("Request body too large")
        raw = self.rfile.read(length) if length else b"{}"
        try:
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise ScriptError("Request body must be JSON")
        return data if isinstance(data, dict) else {}

    def _check_post(self):
        origin = self.headers.get("Origin")
        if origin:
            parsed = urlparse(origin)
            host = self.headers.get("Host", "")
            if parsed.netloc != host or parsed.scheme not in ("http", "https"):
                return False
        token = self.headers.get("X-ApolloSubtitles-Token", "")
        return secrets.compare_digest(token, self.state.token)

    # ------------------------------------------------------------------- GET
    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path
        try:
            if path == "/":
                return self._serve_index()
            if path.startswith("/static/"):
                return self._serve_static(path[len("/static/"):])
            if path == "/api/state":
                return self._json(self.state.snapshot())
            if path == "/api/health":
                return self._json({"ok": True, "version": __version__})
            if path == "/api/browse":
                return self._browse(parsed.query)
            if path == "/api/job":
                return self._job_status()
            if path == "/api/media":
                return self._serve_media(parsed.query)
            if path == "/api/transcript":
                return self._transcript_get()
            if path == "/api/resolve/status":
                return self._resolve_status()
            if path == "/api/resolve/timeline":
                return self._resolve_timeline()
            if path == "/api/resolve/template":
                return self._resolve_template()
            if path == "/api/render":
                return self._render_status()
            return self._error("Not found", 404)
        except resolve.ResolveBusy as exc:
            return self._error(exc, 409)
        except ScriptError as exc:
            return self._error(exc, 400)
        except Exception as exc:  # pragma: no cover - defensive
            self.log_error("GET %s failed: %r", path, exc)
            return self._error("Internal error: %s" % exc, 500)

    def _serve_index(self):
        path = os.path.join(STATIC_DIR, "index.html")
        with open(path, encoding="utf-8") as f:
            html = f.read()
        html = html.replace("__APOLLOSUBTITLES_TOKEN__", self.state.token)
        html = html.replace("__APOLLOSUBTITLES_VERSION__", __version__)
        self._send_bytes(html.encode("utf-8"), ctype="text/html; charset=utf-8")

    def _serve_static(self, name):
        if "/" in name or "\\" in name or name.startswith("."):
            return self._error("Not found", 404)
        path = _safe_child(STATIC_DIR, name)
        if not path or not os.path.isfile(path):
            return self._error("Not found", 404)
        ctype = mimetypes.guess_type(path)[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype in ("application/javascript",
                                                  "application/json"):
            ctype += "; charset=utf-8"
        with open(path, "rb") as f:
            body = f.read()
        self._send_bytes(body, ctype=ctype)

    def _browse(self, query):
        params = parse_qs(query)
        wanted = (params.get("path") or [""])[0]
        kind = (params.get("kind") or [""])[0]
        if wanted:
            path = os.path.abspath(os.path.expanduser(wanted))
        else:
            path = self.state.outdir or os.getcwd()
        if os.path.isfile(path):
            path = os.path.dirname(path)
        if not os.path.isdir(path):
            raise ScriptError("Not a folder: %s" % path)

        dirs, files = [], []
        try:
            names = sorted(os.listdir(path), key=str.lower)
        except PermissionError:
            raise ScriptError("Permission denied: %s" % path)
        for name in names:
            if name.startswith("."):
                continue
            full = os.path.join(path, name)
            try:
                if os.path.isdir(full):
                    dirs.append({"name": name, "path": full, "is_dir": True})
                    continue
            except OSError:
                continue
            ext = os.path.splitext(name)[1].lower()
            if kind == "media" and ext not in MEDIA_EXT:
                continue
            if kind == "json" and ext != ".json":
                continue
            if kind == "script" and ext not in (".txt", ".srt", ".vtt"):
                continue
            try:
                size = os.path.getsize(full)
            except OSError:
                size = 0
            files.append({"name": name, "path": full, "is_dir": False,
                          "ext": ext, "size": size})
            if len(files) + len(dirs) >= 500:
                break

        parent = os.path.dirname(path)
        return self._json({
            "path": path,
            "parent": parent if parent != path else None,
            "home": os.path.expanduser("~"),
            "dirs": dirs,
            "files": files,
        })

    def _job_status(self):
        snap = self.state.job.snapshot()
        with self.state.lock:
            if snap["json_ready"] and not self.state.paths["timings"]:
                self.state.paths["timings"] = snap["json_path"]
        snap["state"] = self.state.snapshot()
        return self._json(snap)

    def _resolve_status(self):
        info = resolve.status(self.state.resolve_session)
        info["checked"] = True
        with self.state.lock:
            self.state.resolve_status = info
        return self._json({"resolve": info, "state": self.state.snapshot()})

    def _resolve_timeline(self):
        info = resolve.timeline_info(self.state.resolve_session)
        with self.state.lock:
            self.state.resolve_status = {
                **self.state.resolve_status, "available": True,
                "running": True, "busy": False, "checked": True, "error": None,
            }
        return self._json({"timeline": info, "state": self.state.snapshot()})

    def _resolve_template(self):
        template = resolve.ensure_template(
            self.state.resolve_session, self.state.resolve_cache)
        payload = {key: template[key]
                   for key in ("name", "fps", "kind", "source")}
        return self._json({"template": payload})

    def _render_status(self):
        return self._json({"render": self.state.render_job.snapshot(),
                           "state": self.state.snapshot()})

    def _serve_media(self, query):
        params = parse_qs(query)
        which = (params.get("file") or ["audio"])[0]
        if which != "audio":
            return self._error("Unknown media", 404)
        path = self.state.paths.get("audio")
        if not path or not os.path.isfile(path):
            return self._error("No audio selected", 404)

        size = os.path.getsize(path)
        ctype = mimetypes.guess_type(path)[0] or "application/octet-stream"
        start, end = 0, size - 1
        status = HTTPStatus.OK
        rng = self.headers.get("Range")

        if rng:
            m = re.match(r"bytes=(\d*)-(\d*)$", rng.strip())
            if not m:
                return self._range_not_satisfiable(size)
            first, second = m.groups()
            if first == "" and second == "":
                return self._range_not_satisfiable(size)
            if first == "":
                length = int(second)
                if length <= 0:
                    return self._range_not_satisfiable(size)
                start = max(size - length, 0)
                end = size - 1
            else:
                start = int(first)
                end = int(second) if second else size - 1
                if start >= size or end < start:
                    return self._range_not_satisfiable(size)
                end = min(end, size - 1)
            status = HTTPStatus.PARTIAL_CONTENT

        length = end - start + 1
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(length))
        if status == HTTPStatus.PARTIAL_CONTENT:
            self.send_header("Content-Range", "bytes %d-%d/%d" % (start, end, size))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()

        remaining = length
        with open(path, "rb") as f:
            f.seek(start)
            while remaining > 0:
                chunk = f.read(min(CHUNK, remaining))
                if not chunk:
                    break
                try:
                    self.wfile.write(chunk)
                except (BrokenPipeError, ConnectionResetError):
                    return
                remaining -= len(chunk)

    def _range_not_satisfiable(self, size):
        self.send_response(HTTPStatus.REQUESTED_RANGE_NOT_SATISFIABLE)
        self.send_header("Content-Range", "bytes */%d" % size)
        self.send_header("Content-Length", "0")
        self.end_headers()

    # ------------------------------------------------------------------ POST
    def do_POST(self):
        path = urlparse(self.path).path
        if not self._check_post():
            self.close_connection = True
            return self._error("Forbidden", 403)
        try:
            data = self._read_json()
            if path == "/api/state":
                return self._update_state(data)
            if path == "/api/reflow":
                return self._reflow(data)
            if path == "/api/align":
                return self._align()
            if path == "/api/transcribe":
                return self._transcribe(data)
            if path == "/api/export":
                return self._export(data)
            if path == "/api/transcript":
                return self._transcript_save(data)
            if path == "/api/cue":
                return self._cue_edit(data)
            if path == "/api/reveal":
                return self._reveal_path(data)
            if path == "/api/resolve/import-audio":
                return self._resolve_import_audio(data)
            if path == "/api/render/cancel":
                return self._render_cancel()
            if path == "/api/resolve/send":
                return self._resolve_send(data)
            return self._error("Not found", 404)
        except resolve.ResolveBusy as exc:
            return self._error(exc, 409)
        except ScriptError as exc:
            return self._error(exc, 400)
        except ValueError as exc:
            return self._error(exc, 400)
        except Exception as exc:  # pragma: no cover - defensive
            self.log_error("POST %s failed: %r", path, exc)
            return self._error("Internal error: %s" % exc, 500)

    def _update_state(self, data):
        updates = {}
        incoming = data.get("paths") or {}
        for key in ("audio", "timings", "primary", "secondary"):
            if key not in incoming:
                continue
            value = str(incoming[key] or "").strip()
            if value:
                value = os.path.abspath(os.path.expanduser(value))
                if not os.path.isfile(value):
                    raise ScriptError("%s not found: %s" % (key, value))
            updates[key] = value

        options = None
        if "options" in data:
            merged = asdict(self.state.options)
            merged.update({k: v for k, v in (data["options"] or {}).items()
                           if k in merged})
            options = Options.from_dict(merged)

        outdir = None
        if "outdir" in data:
            value = str(data["outdir"] or "").strip()
            if value:
                value = os.path.abspath(os.path.expanduser(value))
                if not os.path.isdir(value):
                    raise ScriptError("Output folder not found: %s" % value)
                outdir = value

        export_update = None
        if isinstance(data.get("export"), dict):
            export_update = {}
            incoming_export = data["export"]
            if "mode" in incoming_export:
                mode = str(incoming_export["mode"] or "all")
                if mode not in EXPORT_MODES:
                    raise ScriptError("Unknown export mode: %s" % mode)
                export_update["mode"] = mode
            if "media_name" in incoming_export:
                export_update["media_name"] = bool(incoming_export["media_name"])
            if "formats" in incoming_export:
                export_update["formats"] = normalize_formats(
                    incoming_export["formats"])

        with self.state.lock:
            if updates:
                if "audio" in updates and "timings" not in updates:
                    updates["timings"] = _sibling_timings(updates["audio"])
                self.state.paths.update(updates)
                self.state.result = None
                self.state.last_send = None
                if "audio" in updates:
                    self.state.audio_source = None
                    if updates["audio"] and not self.state.outdir:
                        self.state.outdir = os.path.dirname(updates["audio"])
            if options is not None:
                self.state.options = options
                # Keep the result; the UI flags it as stale until re-run.
            if export_update is not None:
                self.state.export.update(export_update)
            if outdir is not None:
                self.state.outdir = outdir
        return self._json(self.state.snapshot())

    def _reflow(self, data):
        with self.state.lock:
            paths = dict(self.state.paths)
            opts = self.state.options
        kwargs = {}
        for key in ("max_primary", "max_secondary", "min_len"):
            if key in data:
                kwargs[key] = data[key]
        kwargs.setdefault("max_primary", opts.max_primary)
        kwargs.setdefault("max_secondary", opts.max_secondary)
        kwargs.setdefault("min_len", opts.min_len)
        merged = Options.from_dict({
            **asdict(opts), **kwargs})
        kwargs = {"max_primary": merged.max_primary,
                  "max_secondary": merged.max_secondary,
                  "min_len": merged.min_len}

        if data.get("dry_run"):
            result = preview(paths["primary"], paths["secondary"], **kwargs)
        else:
            result = reflow(paths["primary"], paths["secondary"], **kwargs)
            with self.state.lock:
                self.state.result = None
        return self._json({"reflow": result, "state": self.state.snapshot()})

    def _align(self):
        with self.state.lock:
            paths = dict(self.state.paths)
            opts = self.state.options
        if not paths["primary"]:
            if paths["secondary"]:
                raise ScriptError(
                    "Choose the script in the narration's language as the "
                    "Primary script; the second-language script is paired "
                    "with it line by line.")
            raise ScriptError("Choose a script first.")
        if not paths["timings"]:
            raise ScriptError(
                "No timings yet. Transcribe the narration or choose a "
                "JSON/SRT file first.")
        if paths["secondary"]:
            primary, secondary = read_pair(paths["primary"], paths["secondary"])
        else:
            primary = read_lines(paths["primary"])
            if not primary:
                raise ScriptError("Primary script is empty: %s" % paths["primary"])
            secondary = [""] * len(primary)
        result = align_scripts(primary, secondary, paths["timings"], opts)
        result["primary_path"] = paths["primary"]
        result["secondary_path"] = paths["secondary"]
        with self.state.lock:
            self.state.result = result
            self.state.last_send = None
        return self._json({"result": result, "state": self.state.snapshot()})

    def _transcribe(self, data):
        with self.state.lock:
            audio = self.state.paths["audio"]
        if not audio or not os.path.isfile(audio):
            raise ScriptError("Choose the narration audio first.")
        engine = str(data.get("engine") or "auto").lower()
        if engine not in ("auto", "autosubs", "whisper"):
            raise ScriptError("Unknown transcription engine: %s" % engine)
        model = str(data.get("model") or "large-v3-turbo").strip()
        lang = str(data.get("lang") or "").strip()
        if lang and not LANG_RE.match(lang):
            raise ScriptError("Invalid language code: %s" % lang)
        forced = data.get("forced_alignment", True)
        json_path = str(data.get("json") or "").strip()
        if json_path:
            json_path = os.path.abspath(os.path.expanduser(json_path))
        else:
            json_path = os.path.splitext(audio)[0] + ".json"

        autosubs = find_autosubs()
        whis = whisper.find_whisper()
        use_whisper = False
        if engine == "whisper":
            use_whisper = True
        elif engine == "autosubs":
            use_whisper = False
        else:  # auto: prefer local whisper.cpp, fall back to AutoSubs
            use_whisper = bool(whis) and bool(whisper.find_models())

        if use_whisper:
            cmd, _wav, picked = whisper.build_job(
                audio, json_path, self.state.audio_dir,
                model_name=model, language=lang)
            if os.path.exists(json_path):
                try:
                    os.remove(json_path)
                except OSError:
                    pass
            self.state.job.start(
                cmd, json_path, env=dict(os.environ),
                missing="%s not found; install whisper.cpp or set WHISPER_BIN"
                        % (whis or "whisper-cli"))
        else:
            if not autosubs and engine == "autosubs":
                raise ScriptError(
                    "AutoSubs was not found. Install AutoSubs or choose the "
                    "Whisper.cpp engine.")
            if not MODEL_RE.match(model):
                raise ScriptError("Invalid model name: %s" % model)
            if not autosubs and not (whis and whisper.find_models()):
                raise ScriptError(
                    "No transcription engine found. Install whisper.cpp "
                    "(e.g. `brew install whisper-cpp`), run "
                    "`apollosubtitles models download`, or install AutoSubs.")
            if not autosubs:
                cmd, _wav, picked = whisper.build_job(
                    audio, json_path, self.state.audio_dir,
                    model_name=model, language=lang)
                if os.path.exists(json_path):
                    try:
                        os.remove(json_path)
                    except OSError:
                        pass
                self.state.job.start(cmd, json_path, env=dict(os.environ))
            else:
                cmd = [autosubs_command(), audio, "-m", model, "-f", "json",
                       "-o", json_path]
                if lang:
                    cmd += ["-l", lang]
                if forced:
                    cmd.append("--forced-alignment")
                self.state.job.start(cmd, json_path)

        with self.state.lock:
            self.state.paths["timings"] = json_path
        return self._json({"job": self.state.job.snapshot(),
                           "state": self.state.snapshot()})

    def _export(self, data):
        with self.state.lock:
            result = self.state.result
            paths = dict(self.state.paths)
            outdir = (data.get("outdir") or self.state.outdir or "").strip()
            export_opts = dict(self.state.export)
        if isinstance(data.get("mode"), str) and data["mode"]:
            export_opts["mode"] = data["mode"]
        if "media_name" in data:
            export_opts["media_name"] = bool(data["media_name"])
        if "formats" in data:
            export_opts["formats"] = normalize_formats(data["formats"])
        mode = export_opts.get("mode") or "all"
        if mode not in EXPORT_MODES:
            raise ScriptError("Unknown export mode: %s" % mode)
        media_name = bool(export_opts.get("media_name"))
        if not result:
            raise ScriptError("Run the alignment before exporting.")
        if not outdir:
            outdir = os.path.dirname(paths["audio"] or paths["primary"]) or os.getcwd()
        outdir = os.path.abspath(os.path.expanduser(outdir))
        files = export_files(
            result, paths["primary"], paths["secondary"], outdir, mode=mode,
            media_path=paths["audio"] if media_name else None,
            media_name=media_name, formats=export_opts.get("formats"))
        with self.state.lock:
            self.state.outdir = outdir
            self.state.export.update(export_opts)
        return self._json({"files": files, "outdir": outdir,
                           "state": self.state.snapshot()})

    def _transcript_get(self):
        with self.state.lock:
            path = self.state.paths["timings"]
        if not path or not os.path.isfile(path):
            raise ScriptError("Load or transcribe a transcript first.")
        try:
            units, kind = load(path)
        except SystemExit as exc:
            raise ScriptError(str(exc))
        except OSError as exc:
            raise ScriptError("Could not read the transcript: %s" % exc)
        return self._json({
            "path": path,
            "kind": kind,
            "units": [{"start": round(s, 3), "end": round(e, 3), "text": text}
                      for s, e, text in units],
        })

    def _transcript_save(self, data):
        raw = data.get("units")
        if not isinstance(raw, list) or not raw:
            raise ScriptError("The transcript has no entries to save.")
        segments = []
        for i, item in enumerate(raw):
            if not isinstance(item, dict):
                raise ScriptError("Transcript entry %d is malformed." % (i + 1))
            try:
                start = float(item.get("start"))
                end = float(item.get("end"))
            except (TypeError, ValueError):
                raise ScriptError("Entry %d needs numeric start and end."
                                  % (i + 1))
            text = str(item.get("text") or "").strip()
            if not text:
                raise ScriptError("Entry %d has no text." % (i + 1))
            if start < 0 or end < start:
                raise ScriptError(
                    "Entry %d has an invalid range (%.3f–%.3f)."
                    % (i + 1, start, end))
            segments.append({"start": round(start, 3),
                             "end": round(end, 3), "text": text})

        with self.state.lock:
            original = self.state.paths["timings"]
        errors = []
        out_path = None
        for candidate in _edited_timings_candidates(original,
                                                    self.state.audio_dir):
            try:
                with open(candidate, "w", encoding="utf-8") as f:
                    json.dump({"segments": segments}, f, ensure_ascii=False,
                              indent=2)
                out_path = candidate
                break
            except OSError as exc:
                errors.append(str(exc))
        if not out_path:
            raise ScriptError("Could not write the edited transcript: %s"
                              % "; ".join(errors))

        with self.state.lock:
            self.state.paths["timings"] = out_path
            self.state.result = None
            self.state.last_send = None
        return self._json({"path": out_path, "state": self.state.snapshot()})

    def _cue_edit(self, data):
        try:
            num = int(data.get("n"))
        except (TypeError, ValueError):
            raise ScriptError("Which cue? Provide its number.")

        has_text = ("primary" in data) or ("secondary" in data)
        has_time = ("start" in data) or ("end" in data)

        with self.state.lock:
            result = self.state.result
            if not result or not result.get("cues"):
                raise ScriptError("Run the alignment first.")
            cues = result["cues"]
            index = next((i for i, c in enumerate(cues)
                          if c.get("n") == num), None)
            if index is None:
                raise ScriptError("Unknown cue %s." % num)
            cue = cues[index]

            if has_time:
                try:
                    start = float(data.get("start", cue["start"]))
                    end = float(data.get("end", cue["end"]))
                except (TypeError, ValueError):
                    raise ScriptError("Cue in/out times must be numbers.")
            else:
                start, end = cue["start"], cue["end"]
            if start < 0 or end <= start:
                raise ScriptError("A cue's end must be after its start (start ≥ 0).")

            if "primary" in data:
                text = str(data.get("primary") or "").strip()
                if not text and cue.get("primary"):
                    raise ScriptError("Cue text cannot be empty.")
                cue["primary"] = text
            if "secondary" in data:
                cue["secondary"] = str(data.get("secondary") or "").strip()

            summary = result.get("summary") or {}
            opts = Options.from_dict(result.get("options") or {})
            primary_cjk = bool(summary.get("primary_cjk"))
            secondary_cjk = bool(summary.get("secondary_cjk"))

            cue["start"] = round(start, 3)
            cue["end"] = round(end, 3)
            dur = cue["end"] - cue["start"]
            cue["dur"] = round(dur, 3)
            cue["cps"] = (round(display_chars(cue["primary"]) / dur, 1)
                          if dur > 0 else None)
            cue["flags"] = cue_flags(cue["primary"], cue["secondary"], dur,
                                     opts, primary_cjk, secondary_cjk)
            nxt = cues[index + 1] if index + 1 < len(cues) else None
            cue["gap_after"] = (round(nxt["start"] - cue["end"], 3)
                                if nxt else None)
            if index > 0:
                prev = cues[index - 1]
                prev["gap_after"] = round(cue["start"] - prev["end"], 3)

            summary["first"] = round(min(c["start"] for c in cues), 3)
            summary["last"] = round(max(c["end"] for c in cues), 3)
            counts, flicker, warnings = summarize(cues, summary, opts)
            summary["counts"] = counts
            summary["flicker_risks"] = flicker
            summary["warnings"] = warnings
            result["summary"] = summary
            snapshot = self.state.snapshot()
        return self._json({"result": result, "state": snapshot})

    def _resolve_import_audio(self, data):
        tracks = data.get("audio_tracks")
        if tracks is not None and not isinstance(tracks, list):
            raise ScriptError("audio_tracks must be a list")
        selected = []
        try:
            selected = [int(t) for t in (tracks or [])]
        except (TypeError, ValueError):
            raise ScriptError("Invalid audio track selection")
        use_in_out = bool(data.get("use_in_out"))

        with self.state.resolve_session.locked(timeout=3.0):
            project = self.state.resolve_session.project()
            try:
                rendering = bool(project.IsRenderingInProgress())
            except Exception:
                rendering = False
            if rendering:
                raise resolve.ResolveBusy(
                    "Resolve is already rendering; wait for it to finish.")

        self.state.render_job.start(
            self.state.resolve_session, self.state.audio_dir, selected,
            use_in_out)
        return self._json({"render": self.state.render_job.snapshot(),
                           "state": self.state.snapshot()})

    def _render_cancel(self):
        self.state.render_job.cancel()
        return self._json({"render": self.state.render_job.snapshot(),
                           "state": self.state.snapshot()})

    def _resolve_send(self, data):
        with self.state.lock:
            result = self.state.result
        if not result or not result.get("cues"):
            raise ScriptError("Run the alignment before sending to Resolve.")
        mode = str(data.get("mode") or "bilingual")
        track = data.get("track")
        conflict = str(data.get("conflict") or "new_track")
        sent = resolve.insert_captions(
            result["cues"], mode=mode, track=track, conflict=conflict,
            session=self.state.resolve_session, cache=self.state.resolve_cache)
        with self.state.lock:
            self.state.last_send = {
                "sent": sent,
                "mode": mode,
                "track": sent.get("track"),
                "at": time.time(),
            }
        return self._json({"sent": sent, "state": self.state.snapshot()})

    def _reveal_path(self, data):
        path = str(data.get("path") or "")
        if not path:
            raise ScriptError("No path to reveal")
        _reveal(path)
        return self._json({"ok": True})


def make_server(state, host="127.0.0.1", port=0):
    handler = type("BoundHandler", (Handler,), {"state": state})
    server = ThreadingHTTPServer((host, port), handler)
    server.daemon_threads = True
    return server
