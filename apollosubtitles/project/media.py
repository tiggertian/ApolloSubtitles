"""Local media metadata via ffprobe, with a harmless extension fallback."""

import json
import os
import shutil
import subprocess

from .. import whisper
from .model import new_media


def find_ffprobe():
    env = os.environ.get("FFPROBE_BIN")
    if env and os.path.isfile(env):
        return env
    ffmpeg = whisper.find_ffmpeg()
    if ffmpeg:
        sibling = os.path.join(os.path.dirname(ffmpeg), "ffprobe")
        if os.path.isfile(sibling):
            return sibling
    return shutil.which("ffprobe")


def media_kind(path):
    ext = os.path.splitext(path)[1].lower()
    video = {".mp4", ".mov", ".m4v", ".mkv", ".webm", ".avi", ".mts",
             ".m2ts", ".ts", ".flv", ".wmv", ".mpg", ".mpeg", ".3gp"}
    audio = {".wav", ".mp3", ".m4a", ".aac", ".flac", ".ogg", ".oga",
             ".opus", ".aif", ".aiff", ".wma", ".m4b"}
    if ext in video:
        return "video"
    if ext in audio:
        return "audio"
    return None


def probe_media(path):
    """Return a project media dict. Never requires network access."""
    path = os.path.abspath(os.path.expanduser(str(path or "")))
    if not path or not os.path.isfile(path):
        raise FileNotFoundError("Media not found: %s" % path)
    try:
        stat = os.stat(path)
    except OSError:
        stat = None
    info = new_media(
        path=path,
        kind=media_kind(path),
        name=os.path.basename(path),
        size=stat.st_size if stat else None,
        mtime=stat.st_mtime if stat else None,
    )
    ffprobe = find_ffprobe()
    if not ffprobe:
        return info
    try:
        proc = subprocess.run(
            [ffprobe, "-v", "error", "-print_format", "json",
             "-show_format", "-show_streams", path],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
            timeout=15)
        if proc.returncode != 0:
            return info
        data = json.loads(proc.stdout or "{}")
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return info

    streams = data.get("streams") or []
    video = next((s for s in streams
                  if s.get("codec_type") == "video"
                  and not (s.get("disposition") or {}).get("attached_pic")), None)
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)
    fmt = data.get("format") or {}
    duration = _duration(fmt.get("duration"), (video or {}).get("duration"),
                         (audio or {}).get("duration"))
    if duration is not None:
        info["duration_ms"] = int(round(duration * 1000))
    if video:
        info["kind"] = "video"
        info["width"] = _int(video.get("width"))
        info["height"] = _int(video.get("height"))
        fps = _fps(video.get("avg_frame_rate")) or _fps(video.get("r_frame_rate"))
        info["fps"] = fps
    elif audio:
        info["kind"] = "audio"
    return info


def _fps(raw):
    if not raw or raw in ("0/0", "N/A"):
        return None
    if "/" in str(raw):
        left, right = str(raw).split("/", 1)
        try:
            return round(float(left) / float(right), 4)
        except (ValueError, ZeroDivisionError):
            return None
    try:
        return round(float(raw), 4)
    except ValueError:
        return None


def _duration(*values):
    for value in values:
        try:
            number = float(value)
            if number > 0:
                return number
        except (TypeError, ValueError):
            continue
    return None


def _int(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None
