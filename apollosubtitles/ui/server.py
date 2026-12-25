"""Local HTTP server for the ApolloSubtitles desktop UI.

Exposes a small JSON API on 127.0.0.1:

    GET  /                    serve the project workspace
    GET  /workspace           alias for /
    GET  /api/health          liveness/version probe
    GET  /api/browse          list a directory (path picker)
    GET  /api/project         current project snapshot, diagnostics and job
    GET  /api/project/job     transcription job + snapshot
    GET  /api/project/media   stream the project media (Range aware)
    POST /api/project/*       new/open/save/reload/close, operations, undo,
                              redo, tracks, import, export, transcribe,
                              proposals, apply proposals

Every POST needs the per-session token in `X-ApolloSubtitles-Token`. Requests
carrying a foreign `Origin` are rejected.
"""

import json
import mimetypes
import os
import re
import secrets
import subprocess
import sys
import tempfile
import threading
import time
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from .. import __version__
from .. import whisper
from ..autosubs import autosubs_command, autosubs_env, find_autosubs
from ..errors import ScriptError
from ..langs import is_cjk_script
from ..pipeline import EXPORT_MODES, normalize_formats
from ..captions import (
    PRESETS, SegmentationOptions, load_transcript, segment_transcript,
)
from ..captions.segmenter import preset_names
from ..project import ProjectConflictError, ProjectSession, new_media
from ..project.diagnostics import project_diagnostics
from ..project.exporting import export_project
from ..project.importers import import_subtitle_cues
from ..project.media import probe_media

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
        self.result = None
        self.error = None
        self.on_done = None

    def start(self, command, json_path, env=None, missing=None, on_done=None):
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
            self.result = None
            self.error = None
            self.on_done = on_done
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
            result, error = None, None
            if code == 0 and self.json_path and os.path.exists(self.json_path):
                self._append("wrote %s" % self.json_path)
                callback = self.on_done
                if callback:
                    try:
                        result = callback(self.json_path)
                    except Exception as exc:  # post-processing failure
                        error = str(exc)
                        code = 1
                        self._append("error: %s" % error)
            with self.lock:
                self.running = False
                self.exit_code = code
                self.result = result
                self.error = error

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
                "result": self.result,
                "error": self.error,
            }


class AppState:
    def __init__(self, project_dir=None):
        self.lock = threading.RLock()
        self.token = secrets.token_urlsafe(24)
        self.project_session = ProjectSession(autosave=True, autosave_delay=0.35)
        self.project_job = Job()
        self.project_transcript = None
        self.project_proposals = None
        self.outdir = ""
        self.audio_dir = tempfile.mkdtemp(prefix="apollosubtitles-audio-")
        if project_dir:
            self._prefill(project_dir)

    def _prefill(self, directory):
        directory = os.path.abspath(os.path.expanduser(directory))
        if os.path.isdir(directory):
            self.outdir = directory

    def project_snapshot(self):
        """Workspace snapshot: session + computed diagnostics + engine state."""
        data = self.project_session.payload()
        if data.get("project"):
            data["view"] = project_diagnostics(data["project"])
        data["engine"] = {
            "autosubs": find_autosubs(),
            "whisper": whisper.engine_info(),
            "platform": sys.platform,
        }
        data["job"] = self.project_job.snapshot()
        with self.lock:
            transcript = self.project_transcript
            proposals = self.project_proposals
        data["transcript"] = ({
            "path": transcript.get("path"),
            "language": transcript.get("language"),
            "provider": transcript.get("provider"),
            "word_count": transcript.get("word_count"),
            "model": transcript.get("model"),
        } if isinstance(transcript, dict) else None)
        data["proposal_count"] = len(proposals) if isinstance(proposals, list) else None
        data["presets"] = list(preset_names())
        data["segmentation_presets"] = list(PRESETS.keys())
        return data


def _safe_child(base, name):
    path = os.path.abspath(os.path.join(base, name))
    if path != base and not path.startswith(base + os.sep):
        return None
    return path


def _default_project_transcript_path(media_path, project_path, fallback_dir):
    """A cache path beside the project (output/cache, not project state)."""
    if project_path:
        base = os.path.dirname(os.path.abspath(project_path))
        cache = os.path.join(base, ".apollo-cache")
    else:
        base = os.path.dirname(os.path.abspath(media_path))
        cache = os.path.join(base, ".apollo-cache")
    try:
        os.makedirs(cache, exist_ok=True)
    except OSError:
        cache = os.path.join(fallback_dir, ".apollo-cache")
        os.makedirs(cache, exist_ok=True)
    stem = os.path.splitext(os.path.basename(media_path))[0] or "media"
    return os.path.join(cache, stem + ".transcript.json")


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
            if path in ("/", "/workspace", "/workspace/"):
                return self._serve_workspace()
            if path.startswith("/static/"):
                return self._serve_static(path[len("/static/"):])
            if path == "/api/project":
                return self._json(self.state.project_snapshot())
            if path == "/api/project/job":
                return self._json({"job": self.state.project_job.snapshot(),
                                   "snapshot": self.state.project_snapshot()})
            if path == "/api/project/media":
                return self._serve_project_media()
            if path == "/api/health":
                return self._json({"ok": True, "version": __version__})
            if path == "/api/browse":
                return self._browse(parsed.query)
            return self._error("Not found", 404)
        except ScriptError as exc:
            return self._error(exc, 400)
        except Exception as exc:  # pragma: no cover - defensive
            self.log_error("GET %s failed: %r", path, exc)
            return self._error("Internal error: %s" % exc, 500)

    def _serve_workspace(self):
        path = os.path.join(STATIC_DIR, "workspace", "index.html")
        if not os.path.isfile(path):
            return self._error(
                "Workspace frontend is not built. Run `npm run build:workspace`.",
                503)
        with open(path, encoding="utf-8") as f:
            html = f.read()
        html = html.replace("__APOLLOSUBTITLES_TOKEN__", self.state.token)
        html = html.replace("__APOLLOSUBTITLES_VERSION__", __version__)
        self._send_bytes(html.encode("utf-8"), ctype="text/html; charset=utf-8")

    def _serve_static(self, name):
        if not name or name.startswith(".") or "\\" in name:
            return self._error("Not found", 404)
        parts = name.split("/")
        if any(part in ("", ".", "..") or part.startswith(".") for part in parts):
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
            if kind == "project" and ext != ".apollo":
                continue
            if kind == "subtitle" and ext not in (".srt", ".vtt", ".ass", ".ssa"):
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

    def _serve_project_media(self):
        project = self.state.project_session.project
        path = ((project or {}).get("media") or {}).get("path")
        if not path or not os.path.isfile(path):
            return self._error("No media selected in this project", 404)
        return self._stream_file(path)

    def _stream_file(self, path):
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
            if path.startswith("/api/project/") or path == "/api/project":
                return self._project_post(path, data)
            return self._error("Not found", 404)
        except ProjectConflictError as exc:
            return self._error(exc, 409)
        except (ScriptError, ValueError) as exc:
            return self._error(exc, 400)
        except Exception as exc:  # pragma: no cover - defensive
            self.log_error("POST %s failed: %r", path, exc)
            return self._error("Internal error: %s" % exc, 500)

    # -------------------------------------------------------- project API
    def _project_post(self, path, data):
        if path in ("/api/project/new", "/api/project/new/"):
            return self._project_new(data)
        if path in ("/api/project/open", "/api/project/open/"):
            return self._project_open(data)
        if path in ("/api/project/save", "/api/project/save/"):
            return self._project_save(data)
        if path in ("/api/project/reload", "/api/project/reload/"):
            return self._project_reload()
        if path in ("/api/project/close", "/api/project/close/"):
            self.state.project_session.close()
            return self._json(self.state.project_snapshot())
        if path in ("/api/project/operations", "/api/project/op",
                    "/api/project/operations/"):
            return self._project_operation(data)
        if path in ("/api/project/undo", "/api/project/undo/"):
            result = self.state.project_session.undo()
            return self._json({**self.state.project_snapshot(),
                               "undone": result["undone"]})
        if path in ("/api/project/redo", "/api/project/redo/"):
            result = self.state.project_session.redo()
            return self._json({**self.state.project_snapshot(),
                               "redone": result["redone"]})
        if path in ("/api/project/tracks", "/api/project/tracks/"):
            op = {"type": "add_track"}
            for key in ("language", "role", "name", "style_id", "cues",
                        "index"):
                if key in data:
                    op[key] = data[key]
            result = self.state.project_session.apply(op, label="Add track")
            return self._json({**self.state.project_snapshot(),
                               "result": result["result"]})
        if path in ("/api/project/import", "/api/project/import/"):
            return self._project_import(data)
        if path in ("/api/project/export", "/api/project/export/"):
            return self._project_export(data)
        if path in ("/api/project/transcribe", "/api/project/transcribe/"):
            return self._project_transcribe(data)
        if path in ("/api/project/proposals", "/api/project/proposals/"):
            return self._project_proposals(data)
        if path in ("/api/project/proposals/apply",
                    "/api/project/proposals/apply/"):
            return self._project_apply_proposals(data)
        return self._error("Not found", 404)

    def _project_new(self, data):
        media_in = data.get("media")
        if media_in is None:
            media_in = data.get("media_path") or ""
        if isinstance(media_in, dict):
            media_path = str(media_in.get("path") or "").strip()
        else:
            media_path = str(media_in or "").strip()
        media_doc = None
        if media_path:
            media_path = os.path.abspath(os.path.expanduser(media_path))
            try:
                media_doc = probe_media(media_path)
            except FileNotFoundError as exc:
                raise ScriptError(str(exc))
        else:
            media_doc = new_media("")
        name = str(data.get("name") or "").strip()
        if not name:
            name = (os.path.splitext(os.path.basename(media_path))[0]
                    if media_path else "Untitled")
        self.state.project_session.new(name=name, media=media_doc)
        with self.state.lock:
            self.state.project_transcript = None
            self.state.project_proposals = None
        return self._json(self.state.project_snapshot())

    def _project_open(self, data):
        path = str(data.get("path") or "").strip()
        if not path:
            raise ScriptError("Choose an .apollo project file to open.")
        path = os.path.abspath(os.path.expanduser(path))
        self.state.project_session.open(path)
        with self.state.lock:
            self.state.project_transcript = None
            self.state.project_proposals = None
        return self._json(self.state.project_snapshot())

    def _project_save(self, data):
        path = str(data.get("path") or "").strip() or None
        if path:
            path = os.path.abspath(os.path.expanduser(path))
        self.state.project_session.save(path)
        return self._json(self.state.project_snapshot())

    def _project_reload(self):
        self.state.project_session.reload()
        with self.state.lock:
            self.state.project_proposals = None
        return self._json(self.state.project_snapshot())

    def _project_operation(self, data):
        op = data.get("operation")
        if op is None:
            op = data.get("op")
        if op is None and data.get("type"):
            op = {k: v for k, v in data.items()
                  if k not in ("label", "coalesce_key")}
        if not isinstance(op, dict):
            raise ScriptError("Provide an operation object.")
        result = self.state.project_session.apply(
            op, label=data.get("label"), coalesce_key=data.get("coalesce_key"))
        return self._json({**self.state.project_snapshot(),
                           "result": result["result"],
                           "changed": result["changed"]})

    def _project_import(self, data):
        path = str(data.get("path") or "").strip()
        if not path:
            raise ScriptError("Choose an SRT, VTT or ASS file to import.")
        path = os.path.abspath(os.path.expanduser(path))
        cues, fmt = import_subtitle_cues(path)
        project = self.state.project_session.require_project()
        language = str(data.get("language") or "").strip()
        if not language:
            language = "zh" if is_cjk_script([c["text"] for c in cues]) else "en"
        role = str(data.get("role") or "").strip()
        if role not in ("primary", "secondary", "translation", "caption"):
            existing = project.get("tracks") or []
            if not existing:
                role = "primary"
            elif len(existing) == 1 and not any(
                    t.get("role") == "secondary" for t in existing):
                role = "secondary"
            else:
                role = "translation"
        name = str(data.get("name") or os.path.basename(path))
        result = self.state.project_session.apply({
            "type": "add_track",
            "language": language,
            "role": role,
            "name": name,
            "cues": cues,
        }, label="Import subtitles")
        return self._json({**self.state.project_snapshot(),
                           "result": result["result"],
                           "imported": {"path": path, "format": fmt,
                                        "cues": len(cues),
                                        "language": language,
                                        "role": role}})

    def _project_export(self, data):
        project = self.state.project_session.require_project()
        formats = data.get("formats")
        if isinstance(formats, str):
            formats = normalize_formats(formats)
        elif formats is None:
            formats = ["srt"]
        else:
            formats = normalize_formats(formats)
        mode = str(data.get("mode") or "project")
        if mode not in tuple(EXPORT_MODES) + ("project",):
            raise ScriptError("Unknown export mode: %s" % mode)
        track_id = data.get("track_id")
        if track_id is not None:
            track_id = str(track_id)
        outdir = str(data.get("outdir") or "").strip()
        if not outdir:
            if self.state.project_session.path:
                outdir = os.path.dirname(self.state.project_session.path)
            else:
                media_path = ((project.get("media") or {}).get("path") or "")
                outdir = os.path.dirname(media_path) if media_path else os.getcwd()
        outdir = os.path.abspath(os.path.expanduser(outdir))
        media_path = (project.get("media") or {}).get("path") or None
        meta = project.get("metadata") or {}
        include_report = data.get("include_report")
        if include_report is None:
            include_report = mode != "project"
        files = export_project(
            project, outdir, mode=mode, media_path=media_path,
            media_name=bool(data.get("media_name")), formats=formats,
            primary_path=data.get("primary_path") or meta.get("primary_path"),
            secondary_path=data.get("secondary_path") or meta.get("secondary_path"),
            track_id=track_id, include_report=bool(include_report),
            stem=project.get("name"))
        return self._json({**self.state.project_snapshot(),
                           "files": files, "outdir": outdir,
                           "formats": formats})

    def _project_transcribe(self, data):
        project = self.state.project_session.require_project()
        audio = str((project.get("media") or {}).get("path") or "").strip()
        if not audio or not os.path.isfile(audio):
            raise ScriptError("Choose media in this project first.")
        settings = project.get("settings") or {}
        trans = settings.get("transcription") or {}
        engine = str(data.get("engine") or trans.get("engine") or "auto").lower()
        if engine not in ("auto", "autosubs", "whisper"):
            raise ScriptError("Unknown transcription engine: %s" % engine)
        model = str(data.get("model") or trans.get("model")
                    or "large-v3-turbo").strip()
        lang = str(data.get("lang") if "lang" in data else
                   trans.get("language") or "").strip()
        if lang and not LANG_RE.match(lang):
            raise ScriptError("Invalid language code: %s" % lang)
        forced = data.get("forced_alignment", True)
        requested_path = str(data.get("transcript_path")
                             or data.get("json") or "").strip()
        if requested_path:
            json_path = os.path.abspath(os.path.expanduser(requested_path))
            os.makedirs(os.path.dirname(json_path) or ".", exist_ok=True)
        else:
            json_path = _default_project_transcript_path(
                audio, self.state.project_session.path, self.state.audio_dir)
        force = bool(data.get("force"))
        if not force and os.path.isfile(json_path) \
                and os.path.getsize(json_path) > 0 \
                and os.path.getmtime(json_path) >= os.path.getmtime(audio):
            snap = self.state.project_snapshot()
            snap["job"] = {
                **self.state.project_job.snapshot(),
                "running": False, "exit_code": 0,
                "json_path": json_path, "json_ready": True,
                "lines": ["reusing transcript %s" % json_path],
                "reused": True,
            }
            snap["transcript_path"] = json_path
            return self._json(snap)

        autosubs = find_autosubs()
        whis = whisper.find_whisper()
        use_whisper = False
        if engine == "whisper":
            use_whisper = True
        elif engine == "autosubs":
            use_whisper = False
        else:
            use_whisper = bool(whis) and bool(whisper.find_models())
        if not use_whisper:
            if not autosubs:
                if whis:
                    use_whisper = True
                elif engine == "autosubs":
                    raise ScriptError(
                        "AutoSubs was not found. Install AutoSubs or choose the "
                        "Whisper.cpp engine.")
                else:
                    raise ScriptError(
                        "No transcription engine found. Install whisper.cpp "
                        "(e.g. `brew install whisper-cpp`), run "
                        "`apollosubtitles models download`, or install AutoSubs.")
        if use_whisper:
            cmd, _wav, _picked = whisper.build_job(
                audio, json_path, self.state.audio_dir,
                model_name=model, language=lang)
            if os.path.exists(json_path):
                try:
                    os.remove(json_path)
                except OSError:
                    pass
            self.state.project_job.start(
                cmd, json_path, env=dict(os.environ),
                missing="%s not found; install whisper.cpp or set WHISPER_BIN"
                        % (whis or "whisper-cli"))
        else:
            if not MODEL_RE.match(model):
                raise ScriptError("Invalid model name: %s" % model)
            cmd = [autosubs_command(), audio, "-m", model, "-f", "json",
                   "-o", json_path]
            if lang:
                cmd += ["-l", lang]
            if forced:
                cmd.append("--forced-alignment")
            self.state.project_job.start(cmd, json_path)
        with self.state.lock:
            self.state.project_transcript = None
            self.state.project_proposals = None
        snap = self.state.project_snapshot()
        snap["transcript_path"] = json_path
        return self._json(snap)

    def _project_proposals(self, data):
        project = self.state.project_session.require_project()
        path = str(data.get("transcript_path") or data.get("json") or "").strip()
        if path:
            path = os.path.abspath(os.path.expanduser(path))
        else:
            with self.state.lock:
                current = self.state.project_transcript
            if isinstance(current, dict) and current.get("path"):
                path = current["path"]
            else:
                job = self.state.project_job.snapshot()
                if job.get("json_path") and os.path.isfile(job["json_path"]):
                    path = job["json_path"]
        if not path:
            raise ScriptError("Transcribe the media or choose a transcript first.")
        language = data.get("language")
        if not language and isinstance(project.get("settings"), dict):
            language = (project["settings"].get("transcription") or {}).get("language")
        transcript = load_transcript(path, language=language or None)
        duration_ms = (project.get("media") or {}).get("duration_ms")
        if duration_ms:
            transcript["duration_ms"] = duration_ms
        overrides = data.get("options") if isinstance(data.get("options"), dict) else None
        try:
            opts = SegmentationOptions.from_settings(
                project.get("settings"), preset=data.get("preset"),
                overrides=overrides)
        except TypeError as exc:
            raise ScriptError("Invalid segmentation option: %s" % exc)
        result = segment_transcript(transcript, opts)
        with self.state.lock:
            self.state.project_transcript = transcript
            self.state.project_proposals = result["proposals"]
        snap = self.state.project_snapshot()
        return self._json({**snap,
                           "proposals": result["proposals"],
                           "issues": result["issues"],
                           "segmentation": result})

    def _project_apply_proposals(self, data):
        project = self.state.project_session.require_project()
        proposals = data.get("proposals")
        if proposals is None:
            with self.state.lock:
                proposals = self.state.project_proposals
        if not isinstance(proposals, list) or not proposals:
            raise ScriptError("Generate caption proposals before applying them.")
        track_id = data.get("track_id")
        create_track = False
        tracks = project.get("tracks") or []
        if track_id is None:
            if not tracks:
                create_track = True
                track_id = None
            else:
                primary = next((t for t in tracks if t.get("role") == "primary"),
                               tracks[0])
                track_id = primary["id"]
        elif not any(t.get("id") == track_id for t in tracks):
            create_track = True
        language = str(data.get("language") or "").strip()
        role = str(data.get("role") or "primary").strip()
        if not language:
            with self.state.lock:
                transcript = self.state.project_transcript
            language = (transcript or {}).get("language") or "en"
        if not LANG_RE.match(language):
            language = "en"
        op = {
            "type": "apply_proposals",
            "track_id": track_id,
            "create_track": create_track,
            "language": language,
            "role": role if role in ("primary", "secondary", "translation",
                                     "caption") else "primary",
            "proposals": proposals,
            "range": data.get("range"),
            "source": data.get("source") or "transcription",
        }
        result = self.state.project_session.apply(op, label="Apply captions")
        return self._json({**self.state.project_snapshot(),
                           "result": result["result"]})

def make_server(state, host="127.0.0.1", port=0):
    handler = type("BoundHandler", (Handler,), {"state": state})
    server = ThreadingHTTPServer((host, port), handler)
    server.daemon_threads = True
    return server
