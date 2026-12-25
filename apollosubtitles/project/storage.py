"""Versioned JSON persistence for ``.apollo`` projects.

Saving writes a temporary file in the same directory and atomically replaces
the target. A few recovery copies of the previous file are kept under
``.apollo-backups`` beside the project. Loading never writes to the source, so
a malformed or newer file is left untouched.
"""

import copy
import hashlib
import json
import os
import shutil
import tempfile
import time

from .errors import ProjectConflictError, ProjectFormatError, ProjectVersionError
from .model import SCHEMA_VERSION, new_id, touch_project, validate_project

PROJECT_EXT = ".apollo"
BACKUP_LIMIT = 3
BACKUP_DIR = ".apollo-backups"

# version -> callable(data) -> migrated data at version + 1
MIGRATIONS = {}


def register_migration(version):
    def decorator(fn):
        MIGRATIONS[version] = fn
        return fn
    return decorator


def migrate_project(data):
    """Bring parsed JSON up to SCHEMA_VERSION, or raise a clear error."""
    if not isinstance(data, dict):
        raise ProjectFormatError("Not an Apollo project: expected a JSON object.")
    version = data.get("schema_version")
    if isinstance(version, bool) or not isinstance(version, int):
        raise ProjectFormatError("Not an Apollo project: missing schema_version.")
    if version > SCHEMA_VERSION:
        raise ProjectVersionError(
            "This project was created by a newer version of ApolloSubtitles "
            "(schema %d); this app supports up to schema %d. Update "
            "ApolloSubtitles before opening it." % (version, SCHEMA_VERSION))
    if version < 0:
        raise ProjectFormatError("Invalid project schema version: %s" % version)
    while version < SCHEMA_VERSION:
        step = MIGRATIONS.get(version)
        if not step:
            raise ProjectVersionError(
                "No migration is available from project schema %d to %d."
                % (version, SCHEMA_VERSION))
        data = step(copy.deepcopy(data))
        next_version = data.get("schema_version")
        if next_version != version + 1:
            raise ProjectFormatError(
                "Project migration from schema %d did not set schema_version %d."
                % (version, version + 1))
        version = next_version
    return data


def _ensure_new_schema(data):
    # Old schema versions may predate generated fields; fill only missing bits.
    data.setdefault("id", new_id("prj"))
    data.setdefault("created_at", time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
    data.setdefault("updated_at", data["created_at"])
    data.setdefault("styles", [])
    data.setdefault("render_targets", [])
    data.setdefault("sources", [])
    return data


def load_project(path):
    """Load, migrate and validate a project; resolve relative media paths."""
    path = os.path.abspath(os.path.expanduser(str(path or "")))
    if not os.path.isfile(path):
        raise ProjectFormatError("Project not found: %s" % path)
    try:
        with open(path, encoding="utf-8") as handle:
            raw = json.load(handle)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ProjectFormatError(
            "Could not read %s: it is not valid Apollo project JSON (%s)."
            % (os.path.basename(path), exc))
    except OSError as exc:
        raise ProjectFormatError("Could not read %s: %s" % (path, exc))
    data = _ensure_new_schema(migrate_project(raw))
    validate_project(data)
    resolve_relative_paths(data, os.path.dirname(path))
    return data


def resolve_relative_paths(project, base_dir):
    """Resolve media/source paths relative to the project file's directory."""
    media = project.get("media") or {}
    raw = str(media.get("path") or "")
    if raw and not os.path.isabs(raw):
        media["path"] = os.path.normpath(os.path.join(base_dir, raw))
    for source in project.get("sources") or []:
        raw = str(source.get("path") or "")
        if raw and not os.path.isabs(raw):
            source["path"] = os.path.normpath(os.path.join(base_dir, raw))
    return project


def relative_paths_for_save(project, project_path):
    """Return a copy with paths under the project folder made relative."""
    out = copy.deepcopy(project)
    base = os.path.dirname(os.path.abspath(project_path))

    def rel(raw):
        if not raw or not os.path.isabs(raw):
            return raw
        try:
            common = os.path.commonpath([base, os.path.abspath(raw)])
        except ValueError:
            return raw
        if common != base:
            return raw
        return os.path.relpath(os.path.abspath(raw), base)

    media = out.get("media") or {}
    if media.get("path"):
        media["path"] = rel(media["path"])
    for source in out.get("sources") or []:
        if source.get("path"):
            source["path"] = rel(source["path"])
    return out


def history_sidecar_path(project_path):
    path = os.path.abspath(os.path.expanduser(str(project_path or "")))
    directory = os.path.join(os.path.dirname(path), ".apollo-cache")
    return os.path.join(directory, os.path.basename(path) + ".history.json")


def load_history_state(project_path):
    path = history_sidecar_path(project_path)
    if not os.path.isfile(path):
        return None
    try:
        with open(path, encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return None


def save_history_state(project_path, data):
    """Atomically persist undo/redo history beside the project (a cache)."""
    path = history_sidecar_path(project_path)
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        _write_json_atomic(path, data)
        return True
    except OSError:
        return False


def project_fingerprint(path):
    """A cheap identity for detecting on-disk changes (stat + sha256)."""
    if not path or not os.path.isfile(path):
        return None
    try:
        stat = os.stat(path)
        digest = hashlib.sha256()
        with open(path, "rb") as handle:
            for chunk in iter(lambda: handle.read(65536), b""):
                digest.update(chunk)
        return {
            "mtime_ns": stat.st_mtime_ns,
            "size": stat.st_size,
            "sha256": digest.hexdigest(),
        }
    except OSError:
        return None


def _write_json_atomic(path, data):
    directory = os.path.dirname(os.path.abspath(path))
    if not os.path.isdir(directory):
        raise ProjectFormatError("Project folder not found: %s" % directory)
    fd, temp_path = tempfile.mkstemp(
        prefix=".%s." % os.path.basename(path), suffix=".tmp", dir=directory)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            json.dump(data, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_path, path)
    except Exception:
        try:
            os.remove(temp_path)
        except OSError:
            pass
        raise


def _keep_recovery_copy(path):
    if not os.path.isfile(path):
        return
    directory = os.path.join(os.path.dirname(os.path.abspath(path)), BACKUP_DIR)
    try:
        os.makedirs(directory, exist_ok=True)
        stem = os.path.splitext(os.path.basename(path))[0]
        stamp = time.strftime("%Y%m%d-%H%M%S", time.gmtime())
        target = os.path.join(directory, "%s-%s-%d%s"
                              % (stem, stamp, int(time.time() * 1000) % 1000,
                                 PROJECT_EXT))
        shutil.copy2(path, target)
        copies = sorted(
            (name for name in os.listdir(directory)
             if name.startswith(stem + "-") and name.endswith(PROJECT_EXT)))
        for old in copies[:-BACKUP_LIMIT] if len(copies) > BACKUP_LIMIT else []:
            try:
                os.remove(os.path.join(directory, old))
            except OSError:
                pass
    except OSError:
        pass


def save_project(path, project, keep_backup=True, expected_fingerprint=None):
    """Validate, atomically save, and return the new fingerprint.

    If ``expected_fingerprint`` is supplied and the file changed since then,
    refuse with :class:`ProjectConflictError` instead of overwriting.
    """
    path = os.path.abspath(os.path.expanduser(str(path or "")))
    if not path.lower().endswith(PROJECT_EXT):
        path += PROJECT_EXT
    validate_project(project)
    if expected_fingerprint is not None:
        current = project_fingerprint(path)
        if current != expected_fingerprint:
            raise ProjectConflictError(
                "%s changed on disk since it was opened. Reload it or use "
                "Save As so the other changes are not overwritten."
                % os.path.basename(path))
    out = relative_paths_for_save(touch_project(project), path)
    if keep_backup:
        _keep_recovery_copy(path)
    try:
        _write_json_atomic(path, out)
    except OSError as exc:
        raise ProjectFormatError("Could not save %s: %s" % (path, exc))
    return project_fingerprint(path)
