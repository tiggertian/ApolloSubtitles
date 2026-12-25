"""Undo/redo command history with coalescing for rapid text edits."""

import copy
import time

from .operations import apply_inverse, execute


class History:
    def __init__(self, limit=200, coalesce_window=1.0):
        self.limit = limit
        self.coalesce_window = coalesce_window
        self.entries = []
        self.cursor = 0

    def clear(self):
        self.entries = []
        self.cursor = 0

    @property
    def can_undo(self):
        return self.cursor > 0

    @property
    def can_redo(self):
        return self.cursor < len(self.entries)

    def record(self, applied, label=None, coalesce_key=None, now=None):
        now = time.time() if now is None else now
        forward = copy.deepcopy(applied["op"])
        inverse = copy.deepcopy(applied["inverse"])
        if self.cursor < len(self.entries):
            del self.entries[self.cursor:]
        if (coalesce_key and self.entries and self.cursor == len(self.entries)):
            last = self.entries[-1]
            if (last.get("coalesce_key") == coalesce_key
                    and now - last.get("time", 0) <= self.coalesce_window):
                last["forward"] = forward
                last["time"] = now
                if label:
                    last["label"] = label
                return
        self.entries.append({
            "forward": forward,
            "inverse": inverse,
            "label": label or forward.get("type", "Edit"),
            "coalesce_key": coalesce_key,
            "time": now,
        })
        if len(self.entries) > self.limit:
            drop = len(self.entries) - self.limit
            del self.entries[:drop]
            self.cursor = max(0, self.cursor - drop)
        self.cursor = len(self.entries)

    def undo(self, project):
        if not self.can_undo:
            raise ValueError("Nothing to undo.")
        entry = self.entries[self.cursor - 1]
        apply_inverse(project, entry["inverse"])
        self.cursor -= 1
        return {"label": entry["label"], "type": entry["forward"].get("type")}

    def redo(self, project):
        if not self.can_redo:
            raise ValueError("Nothing to redo.")
        entry = self.entries[self.cursor]
        execute(project, entry["forward"])
        self.cursor += 1
        return {"label": entry["label"], "type": entry["forward"].get("type")}

    def snapshot(self):
        undo_label = (self.entries[self.cursor - 1]["label"]
                      if self.can_undo else None)
        redo_label = (self.entries[self.cursor]["label"]
                      if self.can_redo else None)
        return {
            "can_undo": self.can_undo,
            "can_redo": self.can_redo,
            "undo_label": undo_label,
            "redo_label": redo_label,
            "depth": self.cursor,
            "length": len(self.entries),
        }

    def export_state(self, project_id=None):
        return {
            "version": 1,
            "project_id": project_id,
            "entries": copy.deepcopy(self.entries),
            "cursor": self.cursor,
        }

    def import_state(self, data, project_id=None):
        """Restore persisted undo/redo history, ignoring corrupt sidecars."""
        self.clear()
        if not isinstance(data, dict) or data.get("version") != 1:
            return False
        if project_id and data.get("project_id") not in (None, project_id):
            return False
        entries = data.get("entries")
        cursor = data.get("cursor")
        if not isinstance(entries, list) or isinstance(cursor, bool) \
                or not isinstance(cursor, int) or not 0 <= cursor <= len(entries):
            return False
        clean = []
        for entry in entries:
            if not isinstance(entry, dict):
                return False
            if not isinstance(entry.get("forward"), dict) or \
                    not isinstance(entry.get("inverse"), dict):
                return False
            clean.append({
                "forward": copy.deepcopy(entry["forward"]),
                "inverse": copy.deepcopy(entry["inverse"]),
                "label": str(entry.get("label") or "Edit"),
                "coalesce_key": entry.get("coalesce_key"),
                "time": float(entry.get("time") or 0),
            })
        self.entries = clean[-self.limit:]
        self.cursor = min(cursor, len(self.entries))
        return True
