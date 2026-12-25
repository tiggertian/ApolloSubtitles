"""Locate the AutoSubs CLI, including one embedded in the macOS app bundle.

AutoSubs is an external MIT project; nothing here imports it. We only find the
``autosubs`` executable to run headlessly. When ApolloSubtitles is packaged as a
macOS app with BUNDLE_AUTOSUBS=1, the ``autosubs`` and ``ffmpeg`` binaries are
copied into ``Contents/Resources/bin`` and used automatically (see
packaging/build_app.sh). An ``AutoSubs.app`` placed in ``Contents/Resources``
is also honored.
"""

import os
import shutil
import sys

_BIN = "autosubs"


def _embedded_candidates():
    # Frozen layout: .../ApolloSubtitles.app/Contents/MacOS/ApolloSubtitles
    exe = os.path.abspath(sys.executable)
    contents = os.path.dirname(os.path.dirname(exe))  # .../Contents
    res = os.path.join(contents, "Resources")
    return [
        os.path.join(res, "AutoSubs.app", "Contents", "MacOS", _BIN),
        os.path.join(res, "bin", _BIN),
        os.path.join(res, _BIN),
    ]


def find_autosubs():
    """Absolute path to the AutoSubs CLI, or None if it cannot be found."""
    env = os.environ.get("AUTOSUBS_BIN")
    if env and os.path.isfile(env):
        return env
    for candidate in _embedded_candidates():
        if os.path.isfile(candidate):
            return candidate
    return shutil.which(_BIN)


def autosubs_command():
    """The path to execute, or the bare name so the OS reports a clear error."""
    return find_autosubs() or _BIN


def autosubs_env():
    """Environment for running AutoSubs, with its directory on PATH.

    When AutoSubs is bundled we drop ``autosubs`` and its sibling ``ffmpeg``
    into the app's ``Resources/bin``; prepending that directory lets the CLI
    find ``ffmpeg`` (and any other sidecars) the same way the stock app does.
    """
    env = dict(os.environ)
    binary = find_autosubs()
    if binary and os.path.isabs(binary):
        folder = os.path.dirname(binary)
        env["PATH"] = folder + os.pathsep + env.get("PATH", "")
    return env
