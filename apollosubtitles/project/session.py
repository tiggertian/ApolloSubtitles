"""The open project session: document + history + autosave + disk conflict."""

import copy
import os
import threading
import time

from .errors import ProjectConflictError, ProjectError
from .history import History
from .model import new_project, touch_project, validate_project
from .operations import execute
from .storage import (
    PROJECT_EXT, load_history_state, load_project, project_fingerprint,
    save_history_state, save_project,
)


class ProjectSession:
    def __init__(self, project=None, path=None, autosave=True,
                 autosave_delay=0.4):
        self.lock = threading.RLock()
        self.project = project
        self.path = os.path.abspath(os.path.expanduser(path)) if path else None
        self.history = History()
        self.dirty = False
        self.saved_fingerprint = (project_fingerprint(self.path)
                                  if self.path else None)
        self.conflict = None
        self.saved_at = None
        self.autosave = autosave
        self.autosave_delay = autosave_delay
        self._timer = None
        self._closed = False

    # ----------------------------------------------------------- lifecycle
    def new(self, name="Untitled", media=None):
        with self.lock:
            self._cancel_timer()
            self._closed = False
            self.project = new_project(name=name, media=media)
            self.path = None
            self.history.clear()
            self.dirty = False
            self.saved_fingerprint = None
            self.conflict = None
            self.saved_at = None
            return self.payload()

    def open(self, path):
        with self.lock:
            loaded = load_project(path)
            self._cancel_timer()
            self._closed = False
            self.project = loaded
            self.path = os.path.abspath(os.path.expanduser(str(path)))
            self.history.clear()
            stored_history = load_history_state(self.path)
            if stored_history:
                self.history.import_state(stored_history, loaded.get("id"))
            self.dirty = False
            self.saved_fingerprint = project_fingerprint(self.path)
            self.conflict = None
            self.saved_at = None
            return self.payload()

    def close(self):
        with self.lock:
            self._cancel_timer()
            self._closed = True
            self.project = None
            self.path = None
            self.history.clear()
            self.dirty = False
            self.saved_fingerprint = None
            self.conflict = None

    @property
    def is_open(self):
        return self.project is not None

    def require_project(self):
        if self.project is None:
            raise ProjectError("Open or create a project first.")
        return self.project

    # ---------------------------------------------------------- operations
    def apply(self, operation, label=None, coalesce_key=None):
        with self.lock:
            project = self.require_project()
            applied = execute(project, operation)
            if applied["changed"]:
                key = coalesce_key
                if key is None and applied["op"].get("type") in (
                        "update_cue", "set_cue"):
                    patch = applied["op"].get("patch") or {
                        k: applied["op"][k]
                        for k in ("text", "start_ms", "end_ms", "words",
                                  "speaker")
                        if k in applied["op"]
                    }
                    if patch and set(patch) <= {"text", "speaker"} and \
                            "text" in patch:
                        key = "text:%s:%s" % (
                            applied["op"].get("track_id"),
                            applied["op"].get("cue_id"))
                self.history.record(applied, label=label, coalesce_key=key)
                self.dirty = True
                self._schedule_autosave(debounced=bool(key))
            return {
                "result": applied["result"],
                "changed": applied["changed"],
                "payload": self.payload(),
            }

    def undo(self):
        with self.lock:
            project = self.require_project()
            info = self.history.undo(project)
            self.dirty = True
            self._schedule_autosave(debounced=False)
            return {"undone": info, "payload": self.payload()}

    def redo(self):
        with self.lock:
            project = self.require_project()
            info = self.history.redo(project)
            self.dirty = True
            self._schedule_autosave(debounced=False)
            return {"redone": info, "payload": self.payload()}

    # ---------------------------------------------------------------- disk
    def normalize_target(self, path):
        path = os.path.abspath(os.path.expanduser(str(path or "")))
        if not path.lower().endswith(PROJECT_EXT):
            path += PROJECT_EXT
        return path

    def check_conflict(self, target=None):
        target = self.normalize_target(target) if target else self.path
        if not target:
            return None
        if target != self.path:
            return None
        current = project_fingerprint(target)
        if self.saved_fingerprint == current:
            return None
        if self.saved_fingerprint is None and current is None:
            return None
        return ("%s changed on disk since it was opened. Reload it or use "
                "Save As so the other changes are not overwritten."
                % os.path.basename(target))

    def save(self, path=None):
        with self.lock:
            project = self.require_project()
            self._cancel_timer()
            target = self.normalize_target(path) if path else self.path
            if not target:
                raise ProjectConflictError(
                    "Choose a file name to save this project.")
            if target == self.path:
                conflict = self.check_conflict(target)
                if conflict:
                    self.conflict = conflict
                    raise ProjectConflictError(conflict)
                expected = self.saved_fingerprint
            else:
                expected = None
            fingerprint = save_project(
                target, project, keep_backup=bool(os.path.isfile(target)),
                expected_fingerprint=expected)
            previous_path = self.path
            self.path = target
            self.saved_fingerprint = fingerprint
            save_history_state(
                target, self.history.export_state(project.get("id")))
            self.dirty = False
            self.conflict = None
            self.saved_at = time.time()
            touch_project(project)
            return self.payload()

    def reload(self):
        with self.lock:
            if not self.path:
                raise ProjectError("This project has not been saved yet.")
            loaded = load_project(self.path)
            self._cancel_timer()
            self.project = loaded
            self.history.clear()
            stored_history = load_history_state(self.path)
            if stored_history:
                self.history.import_state(stored_history, loaded.get("id"))
            self.dirty = False
            self.saved_fingerprint = project_fingerprint(self.path)
            self.conflict = None
            self.saved_at = None
            return self.payload()

    def _cancel_timer(self):
        if self._timer is not None:
            self._timer.cancel()
            self._timer = None

    def _schedule_autosave(self, debounced=False):
        if not self.autosave or not self.path or self._closed:
            return
        delay = self.autosave_delay if debounced else 0.0
        self._cancel_timer()
        if delay <= 0:
            self._autosave_due()
            return
        timer = threading.Timer(delay, self._autosave_timer)
        timer.daemon = True
        self._timer = timer
        timer.start()

    def _autosave_timer(self):
        with self.lock:
            self._timer = None
            self._autosave_due()

    def _autosave_due(self):
        if not self.autosave or not self.path or self._closed:
            return
        if not self.dirty or self.project is None:
            return
        target = self.path
        try:
            conflict = self.check_conflict(target)
            if conflict:
                self.conflict = conflict
                return
            expected = self.saved_fingerprint
            fingerprint = save_project(
                target, self.project,
                keep_backup=self.saved_fingerprint is not None,
                expected_fingerprint=expected)
            self.saved_fingerprint = fingerprint
            save_history_state(
                target, self.history.export_state(self.project.get("id")))
            self.dirty = False
            self.conflict = None
            self.saved_at = time.time()
        except ProjectConflictError as exc:
            self.conflict = str(exc)
        except (ProjectError, OSError) as exc:
            self.conflict = str(exc)

    def flush(self):
        """Save a pending debounced autosave now (used on shutdown/tests)."""
        with self.lock:
            self._cancel_timer()
            self._autosave_due()

    def wait_for_autosave(self, timeout=2.0):
        """Poll briefly so callers/tests can observe a debounced save."""
        deadline = time.time() + timeout
        while self._timer is not None and time.time() < deadline:
            time.sleep(0.01)
        return self.flush()

    # ------------------------------------------------------------- payload
    def payload(self, with_project=True):
        with self.lock:
            data = {
                "open": self.project is not None,
                "path": self.path,
                "dirty": self.dirty,
                "conflict": self.conflict,
                "saved_at": self.saved_at,
                "history": self.history.snapshot(),
                "can_undo": self.history.can_undo,
                "can_redo": self.history.can_redo,
            }
            if with_project:
                data["project"] = copy.deepcopy(self.project)
            return data
