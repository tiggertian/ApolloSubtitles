"""Self-contained local transcription with whisper.cpp.

whisper.cpp is a permissively licensed C/C++ port of Whisper; it needs no
AutoSubs install. This module finds the ``whisper-cli`` binary, downloads
ggml models from Hugging Face into ApolloSubtitles's own model folder, turns any
audio/video into the 16 kHz mono WAV whisper.cpp reads, and builds the command
line. Its JSON output is understood directly by ``timings.py``.
"""

import os
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request

from .errors import ScriptError

_BINARIES = ("whisper-cli", "whisper-cpp", "whisper")
MODEL_DIRS = (
    "~/.local/share/apollosubtitles/models",
    "~/.cache/apollosubtitles/models",
)
_MODEL_DIRS = tuple(MODEL_DIRS) + (
    "~/.config/atticus/whisper",
    "~/.cache/whisper",
    "~/.local/share/whisper",
    "~/.config/whisper.cpp",
    "~/Library/Application Support/whisper.cpp",
    "/opt/homebrew/share/whisper.cpp/models",
    "/usr/local/share/whisper.cpp/models",
)


# Downloadable ggml models: request name -> (file on Hugging Face, approx MB).
MODEL_CATALOG = {
    "tiny": ("ggml-tiny-q5_1.bin", 32),
    "base": ("ggml-base-q5_1.bin", 60),
    "small": ("ggml-small-q5_1.bin", 190),
    "medium": ("ggml-medium-q5_0.bin", 540),
    "large-v3-turbo": ("ggml-large-v3-turbo-q5_0.bin", 575),
    "large-v3": ("ggml-large-v3-q5_0.bin", 1100),
    "turbo": ("ggml-large-v3-turbo-q5_0.bin", 575),
}
DEFAULT_MODEL = "large-v3-turbo"
MODEL_BASE = os.environ.get(
    "WHISPER_MODEL_BASE",
    "https://huggingface.co/ggerganov/whisper.cpp/resolve/main")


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
        low = wanted.lower()
        # Match quantized variants, e.g. "large-v3-turbo" -> large-v3-turbo-q5_0
        for model in models:
            name = model["name"].lower()
            if name.startswith(low) or low in name:
                return model
    for model in models:
        if "large-v3-turbo" in model["name"]:
            return model
    for model in models:
        if "large-v3" in model["name"]:
            return model
    return models[0] if models else None


def model_dir():
    """Folder ApolloSubtitles downloads models into (created on demand)."""
    env = os.environ.get("WHISPER_MODEL_DIR")
    raw = env or MODEL_DIRS[0]
    return os.path.abspath(os.path.expanduser(raw))


def _catalog_entry(name):
    key = _model_name(os.path.basename((name or "").strip()))
    if key.lower().startswith("ggml-"):
        key = key[5:]
    low = key.lower()
    if low in MODEL_CATALOG:
        return MODEL_CATALOG[low]
    for entry_key, entry in MODEL_CATALOG.items():
        if low.startswith(entry_key) or entry_key in low:
            return entry
    return None


def download_model(name=DEFAULT_MODEL, dest_dir=None, progress=None):
    """Download a ggml model from Hugging Face; returns its local path."""
    entry = _catalog_entry(name)
    if not entry:
        raise ScriptError(
            "Unknown model: %s. Choose one of: %s"
            % (name, ", ".join(sorted(MODEL_CATALOG))))
    filename, approx_mb = entry
    folder = os.path.abspath(os.path.expanduser(dest_dir or model_dir()))
    os.makedirs(folder, exist_ok=True)
    target = os.path.join(folder, filename)
    if os.path.isfile(target) and os.path.getsize(target) > 0:
        return target
    url = MODEL_BASE.rstrip("/") + "/" + filename
    part = target + ".part"
    req = urllib.request.Request(url, headers={"User-Agent": "apollosubtitles"})
    try:
        with urllib.request.urlopen(req) as res, open(part, "wb") as out:
            total = 0
            try:
                total = int(res.headers.get("Content-Length") or 0)
            except (TypeError, ValueError):
                total = 0
            got = 0
            last_pct = -10
            while True:
                chunk = res.read(1024 * 256)
                if not chunk:
                    break
                out.write(chunk)
                got += len(chunk)
                if progress:
                    pct = int(100 * got / total) if total else 0
                    if pct - last_pct >= 5:
                        last_pct = pct
                        progress(filename, got, total)
        os.replace(part, target)
    except (urllib.error.URLError, OSError) as exc:
        try:
            os.remove(part)
        except OSError:
            pass
        raise ScriptError(
            "Could not download %s (%s). Check your connection, install "
            "whisper.cpp and download a model manually, or set "
            "WHISPER_MODEL_BASE to a mirror." % (filename, exc))
    return target


def ensure_model(wanted=None, allow_download=True, progress=None):
    """Pick an installed model, downloading one on first use if needed.

    Returns a model dict like those from find_models(), or None when no model
    is installed and download is disabled.
    """
    models = find_models()
    wanted = (wanted or "").strip()
    if wanted:
        low = wanted.lower()
        stem = _model_name(os.path.basename(wanted)).lower()
        for model in models:
            name = model["name"].lower()
            if (model["path"] == wanted or model["path"] == os.path.abspath(
                    os.path.expanduser(wanted))
                    or name == low or name == stem or name.startswith(low)
                    or low in name):
                return model
        if not allow_download:
            return None
    else:
        model = pick_model(models, None)
        if model:
            return model
        if not allow_download:
            return None
        wanted = DEFAULT_MODEL
    entry = _catalog_entry(wanted)
    if not entry:
        # No catalog match: let pick_model's fallback choose any installed
        # model; if there are none, fail clearly.
        model = pick_model(models, wanted)
        if model and not allow_download:
            return model
        raise ScriptError(
            "No whisper.cpp model found. Run `apollosubtitles models download %s` "
            "or set WHISPER_MODEL to a ggml .bin file." % DEFAULT_MODEL)
    filename, approx_mb = entry
    print("downloading whisper.cpp model %s (~%d MB)..." % (filename, approx_mb))
    path = download_model(wanted, progress=progress)
    return {"name": _model_name(os.path.basename(path)),
            "path": path, "size": os.path.getsize(path)}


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
            "No whisper.cpp model found. Run `apollosubtitles models download` or set "
            "WHISPER_MODEL to a ggml .bin file.")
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
