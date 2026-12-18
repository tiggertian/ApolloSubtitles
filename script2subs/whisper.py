"""Local transcription with whisper.cpp (an offline fallback for AutoSubs).

AutoSubs downloads its models from Hugging Face on first use; when there is no
network (or AutoSubs is not installed) a local ``whisper-cli`` with a ggml
model does the same job. This module finds the binary and model files, turns
any audio/video into the 16 kHz mono WAV whisper.cpp reads, and builds the
command line. Its JSON output is understood directly by ``timings.py``.
"""

import os
import shutil
import subprocess
import sys

from .errors import ScriptError

_BINARIES = ("whisper-cli", "whisper-cpp", "whisper")
_MODEL_DIRS = (
    "~/.config/atticus/whisper",
    "~/.cache/whisper",
    "~/.local/share/whisper",
    "~/.config/whisper.cpp",
    "~/Library/Application Support/whisper.cpp",
    "/opt/homebrew/share/whisper.cpp/models",
    "/usr/local/share/whisper.cpp/models",
)


def _embedded_candidates():
    exe = os.path.abspath(sys.executable)
    contents = os.path.dirname(os.path.dirname(exe))
    res = os.path.join(contents, "Resources")
    return [os.path.join(res, "bin", name) for name in _BINARIES]


def find_whisper():
    """Absolute path to a whisper.cpp CLI, or None."""
    env = os.environ.get("WHISPER_BIN")
    if env and os.path.isfile(env):
        return env
    for candidate in _embedded_candidates():
        if os.path.isfile(candidate):
            return candidate
    for name in _BINARIES:
        found = shutil.which(name)
        if found:
            return found
    return None


def find_ffmpeg():
    """Absolute path to ffmpeg, or None."""
    env = os.environ.get("FFMPEG_BIN")
    if env and os.path.isfile(env):
        return env
    for candidate in _embedded_candidates():
        sibling = os.path.join(os.path.dirname(candidate), "ffmpeg")
        if os.path.isfile(sibling):
            return sibling
    return shutil.which("ffmpeg")


def _model_name(filename):
    stem = os.path.splitext(filename)[0]
    if stem.lower().startswith("ggml-"):
        stem = stem[len("ggml-"):]
    return stem


def find_models():
    """List local ggml model files: [{'name', 'path', 'size'}], largest first."""
    seen, models = set(), []
    env = os.environ.get("WHISPER_MODEL")
    candidates = [env] if env else []
    dirs = [os.environ.get("WHISPER_MODEL_DIR")]
    dirs += list(_MODEL_DIRS)
    for raw in dirs:
        if not raw:
            continue
        folder = os.path.expanduser(raw)
        try:
            names = sorted(os.listdir(folder))
        except OSError:
            continue
        for name in names:
            if name.endswith(".bin"):
                candidates.append(os.path.join(folder, name))
    for path in candidates:
        if not path:
            continue
        path = os.path.abspath(os.path.expanduser(path))
        if path in seen or not os.path.isfile(path):
            continue
        seen.add(path)
        try:
            size = os.path.getsize(path)
        except OSError:
            size = 0
        models.append({
            "name": _model_name(os.path.basename(path)),
            "path": path,
            "size": size,
        })
    models.sort(key=lambda m: (-m["size"], m["name"]))
    return models


def pick_model(models, wanted):
    """Choose a model by name or path; fall back to the default model."""
    wanted = (wanted or "").strip()
    if wanted:
        for model in models:
            if model["path"] == wanted or model["name"] == wanted:
                return model
        stem = _model_name(os.path.basename(wanted))
        for model in models:
            if model["name"] == stem:
                return model
    for model in models:
        if "large-v3" in model["name"]:
            return model
    return models[0] if models else None


def engine_info():
    models = find_models()
    default = pick_model(models, None)
    return {
        "binary": find_whisper(),
        "ffmpeg": find_ffmpeg(),
        "models": models,
        "default": default["name"] if default else None,
    }


def extract_audio(media_path, workdir):
    """Convert any media file to 16 kHz mono WAV for whisper.cpp."""
    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        raise ScriptError(
            "ffmpeg is required to prepare audio for whisper.cpp but was not "
            "found on PATH.")
    os.makedirs(workdir, exist_ok=True)
    stem = os.path.splitext(os.path.basename(media_path))[0] or "audio"
    wav = os.path.join(workdir, stem + ".whisper.wav")
    proc = subprocess.run(
        [ffmpeg, "-y", "-i", media_path, "-vn", "-ac", "1", "-ar", "16000",
         "-c:a", "pcm_s16le", wav],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    if proc.returncode != 0 or not os.path.isfile(wav):
        tail = "\n".join((proc.stdout or "").splitlines()[-4:])
        raise ScriptError("ffmpeg could not decode %s: %s"
                          % (os.path.basename(media_path), tail or "unknown error"))
    return wav


def build_job(media_path, json_path, workdir, model_name=None, language=""):
    """Prepare audio and return (command, wav_path, model).

    Raises ScriptError when whisper.cpp, ffmpeg or a model is missing.
    """
    binary = find_whisper()
    if not binary:
        raise ScriptError(
            "whisper-cli was not found. Install whisper.cpp (e.g. "
            "`brew install whisper-cpp`) or set WHISPER_BIN.")
    models = find_models()
    model = pick_model(models, model_name)
    if not model:
        raise ScriptError(
            "No whisper.cpp model found. Set WHISPER_MODEL to a ggml .bin "
            "file or place one in ~/.config/atticus/whisper.")
    wav = extract_audio(media_path, workdir)
    prefix = os.path.splitext(json_path)[0]
    cmd = [binary, "-m", model["path"], "-f", wav, "-ojf", "-of", prefix]
    lang = (language or "").strip() or "auto"
    cmd += ["-l", lang]
    return cmd, wav, model


def transcribe_file(media_path, json_path, workdir, model_name=None,
                    language=""):
    """Synchronous transcription (used by the CLI)."""
    cmd, _wav, model = build_job(media_path, json_path, workdir, model_name,
                                 language)
    print("transcribing with whisper.cpp (%s)..." % model["name"])
    try:
        subprocess.run(cmd, check=True)
    except FileNotFoundError:
        raise ScriptError("whisper-cli not found on PATH")
    except subprocess.CalledProcessError as exc:
        raise ScriptError("whisper.cpp failed with exit code %d" % exc.returncode)
    if not os.path.isfile(json_path):
        raise ScriptError("whisper.cpp did not write %s" % json_path)
    return json_path
