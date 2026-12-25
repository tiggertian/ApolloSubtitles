"""Project model, operations, history and storage tests (Step 1)."""

import copy
import json
import os
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)

from apollosubtitles.pipeline import Options, align_scripts, export_files
from apollosubtitles.project import (
    BACKUP_LIMIT, MIGRATIONS, OperationError, ProjectConflictError,
    ProjectFormatError, ProjectSession, ProjectVersionError, SCHEMA_VERSION,
    apply_inverse, execute, load_project, migrate_project, new_cue, new_project,
    new_track, save_project, validate_project,
)
from apollosubtitles.project.convert import project_from_result, project_to_result
from apollosubtitles.project.exporting import export_project
from apollosubtitles.project.storage import history_sidecar_path, project_fingerprint
from tests.fixtures import write_demo


def make_project(duration_ms=None):
    project = new_project("Test project")
    if duration_ms is not None:
        project["media"]["duration_ms"] = duration_ms
    track = new_track(language="en", role="primary", name="English")
    track["cues"] = [
        new_cue(0, 1000, "First line", provenance="transcription", cue_id="c1"),
        new_cue(1200, 2200, "Second line", provenance="transcription", cue_id="c2"),
        new_cue(2500, 3500, "Third line", provenance="transcription", cue_id="c3"),
    ]
    project["tracks"] = [track]
    validate_project(project)
    return project, track["id"]


class MigrationTests(unittest.TestCase):
    def test_newer_schema_fails_clearly_without_touching_file(self):
        tmp = tempfile.mkdtemp()
        path = os.path.join(tmp, "future.apollo")
        future = {"schema_version": SCHEMA_VERSION + 5, "name": "Future"}
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(future, handle)
        before = open(path, "rb").read()
        with self.assertRaises(ProjectVersionError) as ctx:
            load_project(path)
        self.assertIn("newer version", str(ctx.exception))
        self.assertEqual(open(path, "rb").read(), before)

    def test_malformed_project_fails_clearly_without_touching_file(self):
        tmp = tempfile.mkdtemp()
        path = os.path.join(tmp, "broken.apollo")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("{not json")
        before = open(path, "rb").read()
        with self.assertRaises(ProjectFormatError) as ctx:
            load_project(path)
        self.assertIn("not valid Apollo project JSON", str(ctx.exception))
        self.assertEqual(open(path, "rb").read(), before)

        bad_shape = os.path.join(tmp, "shape.apollo")
        with open(bad_shape, "w", encoding="utf-8") as handle:
            json.dump({"schema_version": SCHEMA_VERSION, "tracks": "nope"}, handle)
        with self.assertRaises(ProjectFormatError):
            load_project(bad_shape)

    def test_unregistered_old_schema_is_rejected(self):
        with self.assertRaises(ProjectVersionError):
            migrate_project({"schema_version": 0})

    def test_registered_migration_runs(self):
        saved = copy.deepcopy(MIGRATIONS)
        try:
            def migrate_0(data):
                data["schema_version"] = 1
                data["name"] = str(data.get("name") or "Migrated")
                data["media"] = data.get("media") or {"path": ""}
                data["settings"] = {
                    "timing": {"offset_ms": 0, "min_dur_ms": 800, "gap_ms": 0,
                               "hold_ms": 1000, "linger_ms": 400},
                    "captions": {"max_primary": 42, "max_secondary": 20,
                                 "min_len": 18, "max_lines": 2,
                                 "preset": "standard"},
                    "transcription": {"engine": "auto",
                                      "model": "large-v3-turbo",
                                      "language": ""},
                }
                data["styles"] = [{"id": "default", "name": "Default"}]
                data["tracks"] = []
                return data
            MIGRATIONS[0] = migrate_0
            migrated = migrate_project({"schema_version": 0, "name": "Old"})
            self.assertEqual(migrated["schema_version"], SCHEMA_VERSION)
            self.assertEqual(migrated["name"], "Old")
        finally:
            MIGRATIONS.clear()
            MIGRATIONS.update(saved)


class OperationTests(unittest.TestCase):
    def test_update_cue_marks_edited_and_rejects_bad_timing(self):
        project, tid = make_project(5000)
        out = execute(project, {
            "type": "update_cue", "track_id": tid, "cue_id": "c1",
            "patch": {"text": "First line, revised"},
        })
        cue = project["tracks"][0]["cues"][0]
        self.assertEqual(cue["text"], "First line, revised")
        self.assertEqual(cue["provenance"], "edited")
        self.assertTrue(cue["edited"])
        apply_inverse(project, out["inverse"])
        self.assertEqual(project["tracks"][0]["cues"][0]["text"], "First line")
        self.assertEqual(project["tracks"][0]["cues"][0]["provenance"], "transcription")

        # Explicit overlap and out-of-bounds checks.
        with self.assertRaises(OperationError):
            execute(project, {
                "type": "update_cue", "track_id": tid, "cue_id": "c1",
                "patch": {"start_ms": 0, "end_ms": 1300},  # overlaps c2 at 1200
            })
        with self.assertRaises(OperationError):
            execute(project, {
                "type": "update_cue", "track_id": tid, "cue_id": "c1",
                "patch": {"start_ms": 0, "end_ms": 6001},  # beyond media
            })
        with self.assertRaises(OperationError):
            execute(project, {
                "type": "update_cue", "track_id": tid, "cue_id": "c1",
                "patch": {"text": "   "},
            })
        # Failed operations leave the project unchanged.
        self.assertEqual(project["tracks"][0]["cues"][0]["end_ms"], 1000)

    def test_insert_delete_and_inverse(self):
        project, tid = make_project(5000)
        out = execute(project, {
            "type": "insert_cue", "track_id": tid,
            "start_ms": 2250, "end_ms": 2450, "text": "Inserted",
        })
        self.assertEqual(len(project["tracks"][0]["cues"]), 4)
        self.assertEqual(project["tracks"][0]["cues"][2]["text"], "Inserted")
        apply_inverse(project, out["inverse"])
        self.assertEqual([c["id"] for c in project["tracks"][0]["cues"]],
                         ["c1", "c2", "c3"])

        out = execute(project, {
            "type": "delete_cues", "track_id": tid, "cue_ids": ["c2"],
        })
        self.assertEqual([c["id"] for c in project["tracks"][0]["cues"]],
                         ["c1", "c3"])
        apply_inverse(project, out["inverse"])
        self.assertEqual([c["id"] for c in project["tracks"][0]["cues"]],
                         ["c1", "c2", "c3"])

        with self.assertRaises(OperationError):
            execute(project, {
                "type": "insert_cue", "track_id": tid,
                "start_ms": 500, "end_ms": 1500, "text": "Overlap",
            })
        with self.assertRaises(OperationError):
            execute(project, {
                "type": "delete_cues", "track_id": tid, "cue_ids": ["nope"],
            })

    def test_split_at_word_and_merge_back(self):
        project, tid = make_project(5000)
        project["tracks"][0]["cues"][0]["words"] = [
            {"text": "First", "start_ms": 0, "end_ms": 400},
            {"text": "line", "start_ms": 400, "end_ms": 1000},
        ]
        out = execute(project, {
            "type": "split_cue", "track_id": tid, "cue_id": "c1",
            "word_index": 1,
        })
        cues = project["tracks"][0]["cues"]
        self.assertEqual(len(cues), 4)
        self.assertEqual(cues[0]["text"], "First")
        self.assertEqual(cues[1]["text"], "line")
        self.assertEqual(cues[0]["end_ms"], cues[1]["start_ms"])
        self.assertEqual(cues[1]["words"][0]["text"], "line")
        self.assertTrue(cues[0]["edited"] and cues[1]["edited"])
        apply_inverse(project, out["inverse"])
        self.assertEqual(len(project["tracks"][0]["cues"]), 3)

        out = execute(project, {
            "type": "split_cue", "track_id": tid, "cue_id": "c1",
            "at_ms": 500, "left_text": "First", "right_text": "half",
        })
        self.assertEqual(len(project["tracks"][0]["cues"]), 4)
        merged = execute(project, {
            "type": "merge_cues", "track_id": tid,
            "cue_ids": ["c1", project["tracks"][0]["cues"][1]["id"]],
        })
        self.assertEqual(len(project["tracks"][0]["cues"]), 3)
        self.assertEqual(project["tracks"][0]["cues"][0]["text"], "First half")
        self.assertEqual(project["tracks"][0]["cues"][0]["end_ms"], 1000)
        apply_inverse(project, merged["inverse"])
        self.assertEqual(len(project["tracks"][0]["cues"]), 4)

    def test_shift_and_nudge_validate_neighbours(self):
        project, tid = make_project(5000)
        out = execute(project, {
            "type": "shift_cues", "track_id": tid,
            "cue_ids": ["c1"], "delta_ms": 100,
        })
        self.assertEqual(project["tracks"][0]["cues"][0]["start_ms"], 100)
        apply_inverse(project, out["inverse"])
        self.assertEqual(project["tracks"][0]["cues"][0]["start_ms"], 0)

        with self.assertRaises(OperationError):
            execute(project, {
                "type": "nudge_cues", "track_id": tid,
                "cue_ids": ["c1"], "delta_ms": 300,  # end 1300 > c2 start 1200
            })
        with self.assertRaises(OperationError):
            execute(project, {
                "type": "shift_cues", "track_id": tid,
                "cue_ids": ["c1"], "delta_ms": -10,
            })
        self.assertEqual(project["tracks"][0]["cues"][0]["start_ms"], 0)

    def test_track_and_style_operations(self):
        project, tid = make_project(5000)
        out = execute(project, {
            "type": "add_track", "language": "zh", "role": "secondary",
            "name": "Chinese",
        })
        self.assertEqual(len(project["tracks"]), 2)
        second_id = project["tracks"][1]["id"]
        apply_inverse(project, out["inverse"])
        self.assertEqual(len(project["tracks"]), 1)

        out = execute(project, {
            "type": "add_style", "style_id": "bold", "name": "Bold",
            "bold": True,
        })
        self.assertEqual(project["styles"][-1]["id"], "bold")
        execute(project, {
            "type": "update_track", "track_id": tid,
            "patch": {"style_id": "bold"},
        })
        # style is now in use; removing it is rejected
        with self.assertRaises(OperationError):
            execute(project, {"type": "remove_style", "style_id": "bold"})
        execute(project, {
            "type": "update_track", "track_id": tid,
            "patch": {"style_id": None},
        })
        execute(project, {"type": "remove_style", "style_id": "bold"})
        self.assertNotIn("bold", [s["id"] for s in project["styles"]])
        apply_inverse(project, out["inverse"])
        self.assertEqual([s["id"] for s in project["styles"]], ["default"])

        with self.assertRaises(OperationError):
            execute(project, {"type": "update_settings",
                              "patch": {"timing": {"min_dur_ms": -5}}})
        execute(project, {"type": "update_settings",
                          "patch": {"captions": {"preset": "compact-social"}}})
        self.assertEqual(project["settings"]["captions"]["preset"], "compact-social")
        execute(project, {"type": "rename_project", "name": "Renamed"})
        self.assertEqual(project["name"], "Renamed")


class HistoryAndSessionTests(unittest.TestCase):
    def test_undo_redo_and_coalesced_text_edits(self):
        project, tid = make_project()
        session = ProjectSession(project=project, autosave=False)
        session.apply({"type": "update_cue", "track_id": tid, "cue_id": "c1",
                       "patch": {"text": "H"}})
        session.apply({"type": "update_cue", "track_id": tid, "cue_id": "c1",
                       "patch": {"text": "He"}})
        session.apply({"type": "update_cue", "track_id": tid, "cue_id": "c1",
                       "patch": {"text": "Hello"}})
        self.assertEqual(session.history.snapshot()["depth"], 1)
        self.assertEqual(project["tracks"][0]["cues"][0]["text"], "Hello")

        session.undo()
        self.assertEqual(project["tracks"][0]["cues"][0]["text"], "First line")
        self.assertEqual(project["tracks"][0]["cues"][0]["provenance"], "transcription")
        self.assertTrue(session.dirty)
        # redo restores the final text
        session.redo()
        self.assertEqual(project["tracks"][0]["cues"][0]["text"], "Hello")

        # A non-text edit makes a separate undo entry.
        session.apply({"type": "update_cue", "track_id": tid, "cue_id": "c1",
                       "patch": {"end_ms": 900}})
        self.assertEqual(session.history.snapshot()["depth"], 2)
        session.undo()
        self.assertEqual(project["tracks"][0]["cues"][0]["end_ms"], 1000)
        session.undo()
        self.assertEqual(project["tracks"][0]["cues"][0]["text"], "First line")

    def test_every_operation_has_a_working_inverse(self):
        project, tid = make_project(5000)
        sample_ops = [
            {"type": "update_cue", "track_id": tid, "cue_id": "c1",
             "patch": {"text": "Changed"}},
            {"type": "insert_cue", "track_id": tid, "start_ms": 2250,
             "end_ms": 2400, "text": "New"},
            {"type": "delete_cues", "track_id": tid, "cue_ids": ["c2"]},
            {"type": "split_cue", "track_id": tid, "cue_id": "c1",
             "at_ms": 500, "left_text": "First", "right_text": "half"},
            {"type": "shift_cues", "track_id": tid, "cue_ids": ["c3"],
             "delta_ms": 200},
            {"type": "add_track", "language": "zh", "role": "secondary"},
            {"type": "add_style", "style_id": "s2", "name": "Second"},
            {"type": "update_settings",
             "patch": {"timing": {"linger_ms": 500}}},
            {"type": "rename_project", "name": "Other"},
        ]
        for operation in sample_ops:
            before = copy.deepcopy(project)
            out = execute(project, copy.deepcopy(operation))
            apply_inverse(project, out["inverse"])
            self.assertEqual(project, before, operation["type"])

    def test_save_load_relative_paths_and_backups(self):
        tmp = tempfile.mkdtemp()
        media_dir = os.path.join(tmp, "media")
        os.makedirs(media_dir)
        media = os.path.join(media_dir, "clip.mp4")
        with open(media, "wb") as handle:
            handle.write(b"video")
        project, tid = make_project(5000)
        project["media"]["path"] = media
        path = os.path.join(tmp, "demo.apollo")
        save_project(path, project)
        raw = json.load(open(path, encoding="utf-8"))
        self.assertEqual(raw["media"]["path"], os.path.join("media", "clip.mp4"))
        loaded = load_project(path)
        self.assertEqual(loaded["media"]["path"], media)
        self.assertEqual(loaded["schema_version"], SCHEMA_VERSION)
        self.assertEqual(project_to_result(loaded)["cues"][0]["primary"], "First line")

        for _ in range(5):
            project["name"] = "Saved " + str(time.time())
            save_project(path, project, keep_backup=True)
        backup_dir = os.path.join(tmp, ".apollo-backups")
        backups = [n for n in os.listdir(backup_dir)
                   if n.startswith("demo-") and n.endswith(".apollo")]
        self.assertLessEqual(len(backups), BACKUP_LIMIT)
        self.assertGreaterEqual(len(backups), 1)
        self.assertFalse([n for n in os.listdir(tmp) if n.endswith(".tmp")])

    def test_autosave_conflict_and_history_survive_restart(self):
        tmp = tempfile.mkdtemp()
        project, tid = make_project(5000)
        path = os.path.join(tmp, "demo.apollo")
        session = ProjectSession(project=project, autosave=True, autosave_delay=0.05)
        session.save(path)
        session.apply({"type": "update_cue", "track_id": tid, "cue_id": "c1",
                       "patch": {"text": "Autosaved"}})
        self.assertTrue(session.dirty)
        session.wait_for_autosave()
        self.assertFalse(session.dirty)
        self.assertEqual(load_project(path)["tracks"][0]["cues"][0]["text"],
                         "Autosaved")
        self.assertTrue(os.path.isfile(history_sidecar_path(path)))

        # A new session reopens the project with undo history, then undoes.
        reopened = ProjectSession(autosave=True, autosave_delay=0.05)
        reopened.open(path)
        self.assertTrue(reopened.history.can_undo)
        reopened.undo()
        self.assertEqual(reopened.project["tracks"][0]["cues"][0]["text"],
                         "First line")

        # External on-disk change is not overwritten by autosave or save.
        with open(path, "a", encoding="utf-8") as handle:
            handle.write("\n")
        before = open(path, "rb").read()
        reopened.apply({"type": "update_cue", "track_id": tid, "cue_id": "c1",
                        "patch": {"start_ms": 10, "end_ms": 990}})
        self.assertIsNotNone(reopened.conflict)
        self.assertEqual(open(path, "rb").read(), before)
        with self.assertRaises(ProjectConflictError):
            reopened.save()
        self.assertEqual(open(path, "rb").read(), before)
        reopened.close()

    def test_close_then_open_reenables_autosave(self):
        tmp = tempfile.mkdtemp()
        project, tid = make_project()
        path = os.path.join(tmp, "again.apollo")
        save_project(path, project)
        session = ProjectSession(autosave=True, autosave_delay=0.03)
        session.open(path)
        session.close()
        session.open(path)
        track_id = session.project["tracks"][0]["id"]
        cue_id = session.project["tracks"][0]["cues"][0]["id"]
        session.apply({"type": "update_cue", "track_id": track_id,
                       "cue_id": cue_id, "patch": {"text": "After reopen"}})
        session.wait_for_autosave()
        self.assertFalse(session.dirty)
        loaded = load_project(path)
        self.assertEqual(loaded["tracks"][0]["cues"][0]["text"], "After reopen")


class CompatibilityTests(unittest.TestCase):
    def test_align_save_reopen_edit_undo_export_parity(self):
        tmp = tempfile.mkdtemp()
        en, zh, timings = write_demo(os.path.join(tmp, "scripts"))
        with open(en, encoding="utf-8") as handle:
            primary = [line.strip() for line in handle if line.strip()]
        with open(zh, encoding="utf-8") as handle:
            secondary = [line.strip() for line in handle if line.strip()]
        opts = Options()
        result = align_scripts(primary, secondary, timings, opts)

        # Both old and new paths produce byte-identical files.
        old_out = os.path.join(tmp, "old")
        new_out = os.path.join(tmp, "new")
        old_files = export_files(result, en, zh, old_out,
                                 formats="srt,vtt,ass")
        project = project_from_result(result, en, zh)
        new_files = export_project(
            project, new_out, mode="all", formats=["srt", "vtt", "ass"],
            primary_path=en, secondary_path=zh)
        self.assertEqual([os.path.basename(p) for p in old_files],
                         [os.path.basename(p) for p in new_files])
        for old, new in zip(old_files, new_files):
            self.assertEqual(open(old, "rb").read(), open(new, "rb").read())

        path = os.path.join(tmp, "demo.apollo")
        save_project(path, project)
        reopened = load_project(path)
        self.assertEqual(len(reopened["tracks"]), 2)
        session = ProjectSession(project=reopened, autosave=False)
        track = reopened["tracks"][0]
        cue_id = track["cues"][0]["id"]
        session.apply({"type": "update_cue", "track_id": track["id"],
                       "cue_id": cue_id, "patch": {"text": "Edited opening."}})
        session.undo()
        self.assertEqual(reopened["tracks"][0]["cues"][0]["text"],
                         primary[0])
        session.redo()
        edited_out = os.path.join(tmp, "edited")
        files = export_project(reopened, edited_out, mode="project",
                               formats=["srt", "vtt", "ass"])
        self.assertEqual(len(files), 3)
        self.assertTrue(all(os.path.isfile(p) for p in files))
        self.assertIn("Edited opening.", open(files[0], encoding="utf-8").read())
        self.assertIn("Edited opening.", open(files[1], encoding="utf-8").read())
        self.assertIn("Edited opening.", open(files[2], encoding="utf-8").read())

    def test_future_or_malformed_open_leaves_existing_session(self):
        tmp = tempfile.mkdtemp()
        project, tid = make_project()
        good = os.path.join(tmp, "good.apollo")
        save_project(good, project)
        bad = os.path.join(tmp, "bad.apollo")
        with open(bad, "w", encoding="utf-8") as handle:
            handle.write("nope")
        session = ProjectSession(autosave=False)
        session.open(good)
        with self.assertRaises(ProjectFormatError):
            session.open(bad)
        self.assertEqual(session.path, good)
        self.assertEqual(session.project["name"], "Test project")


if __name__ == "__main__":
    unittest.main()
