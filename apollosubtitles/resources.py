"""Locate bundled resources, both from the source tree and the frozen app."""

import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))


def resources_dir():
    """Path to the bundled resources directory."""
    base = getattr(sys, "_MEIPASS", None)
    if base:
        return os.path.join(base, "apollosubtitles", "resources")
    return os.path.join(_HERE, "resources")


def resource_path(name):
    return os.path.join(resources_dir(), name)


def caption_drb():
    """The media-pool bin holding the Fusion Text+ caption template."""
    return resource_path("caption-bin.drb")
