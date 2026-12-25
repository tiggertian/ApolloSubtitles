"""Tests for the Resolve bridge, using an in-memory fake of its API."""

import os
import sys
import tempfile
import threading
import unittest
from contextlib import contextmanager

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)

from apollosubtitles import resolve


# --------------------------------------------------------------- fake graph
class FakeTool:
    def __init__(self):
        self.inputs = {}

    def SetInput(self, name, value):
        self.inputs[name] = value
        return True


class FakeComp:
    def __init__(self):
        self.tool = FakeTool()

    def FindTool(self, name):
        return self.tool if name == "Template" else None

    def FindToolByID(self, _id):
        return self.tool


class FakeItem:
    def __init__(self, name="caption", start=0, end=None):
        self.name = name
        self.start = start
        self.end = start + 24 if end is None else end
        self.color = None
        self.comp = FakeComp()

    def GetName(self):
        return self.name

    def GetStart(self):
        return self.start

    def GetEnd(self):
        return self.end

    def GetProperty(self, key):
        return {"FPS": 24.0}.get(key)

    def GetUniqueId(self):
        return id(self)

    def GetFusionCompByIndex(self, _index):
        return self.comp

    def SetClipColor(self, color):
        self.color = color


class FakeFolder:
    def __init__(self, clips=None):
        self.clips = clips or []

    def GetClipList(self):
        return self.clips

    def GetSubFolderList(self):
        return []


class FakeMediaPool:
    def __init__(self, template=None, timeline=None):
        self.template = template
        self.timeline = timeline
        self.appended = []
        self.imported = 0
        self.current = None

    def GetRootFolder(self):
        return FakeFolder([self.template] if self.template else [])

    def GetCurrentFolder(self):
        return self.current

    def SetCurrentFolder(self, folder):
        self.current = folder
        return True

    def ImportFolderFromFile(self, path):
        self.imported += 1
        self.template = FakeItem("Basic Template")
        return FakeFolder([self.template])

    def AppendToTimeline(self, clips):
        self.appended.extend(clips)
        items = []
        for clip in clips:
            item = FakeItem("caption", clip["recordFrame"],
                            clip["recordFrame"] + clip["endFrame"])
            items.append(item)
            if self.timeline is not None:
                key = ("video", clip["trackIndex"])
                self.timeline.tracks.setdefault(key, []).append(item)
        return items


class FakeTimeline:
    def __init__(self, start=0, end=240, fps=24.0, audio_tracks=1,
                 video_tracks=1):
        self.start = start
        self.end = end
        self.fps = fps
        self.audio_tracks = audio_tracks
        self.video_tracks = video_tracks
        self.tracks = {}
        self.locked = {}
        self.audio_enabled = {i: True for i in range(1, audio_tracks + 1)}
        self.deleted = []
        self.marks = {}

    def GetStartFrame(self):
        return self.start

    def GetEndFrame(self):
        return self.end

    def GetSetting(self, _name):
        return self.fps

    def GetTrackCount(self, kind):
        return self.video_tracks if kind == "video" else self.audio_tracks

    def GetTrackName(self, kind, index):
        return "%s %d" % (kind.title(), index)

    def AddTrack(self, kind):
        if kind == "video":
            self.video_tracks += 1
        else:
            self.audio_tracks += 1
        return True

    def GetItemListInTrack(self, kind, index):
        return self.tracks.get((kind, index), [])

    def GetIsTrackLocked(self, kind, index):
        return self.locked.get((kind, index), False)

    def SetTrackLock(self, kind, index, value):
        self.locked[(kind, index)] = value
        return True

    def GetIsTrackEnabled(self, kind, index):
        return self.audio_enabled.get(index, True)

    def SetTrackEnable(self, kind, index, value):
        self.audio_enabled[index] = value
        return True

    def GetMarkInOut(self):
        return dict(self.marks)

    def DeleteClips(self, items, _ripple):
        self.deleted.extend(items)
        return True

    def GetName(self):
        return "Timeline 1"


class FakeProject:
    def __init__(self, timeline, media_pool, rendering=False):
        self.timeline = timeline
        self.media_pool = media_pool
        self.rendering = rendering
        self.settings = None
        self.format = None
        self.started = None

    def GetCurrentTimeline(self):
        return self.timeline

    def GetMediaPool(self):
        return self.media_pool

    def GetName(self):
        return "Demo Project"

    def IsRenderingInProgress(self):
        return self.rendering

    def SetCurrentRenderFormatAndCodec(self, fmt, codec):
        self.format = (fmt, codec)
        return True

    def SetRenderSettings(self, settings):
        self.settings = settings
        return True

    def AddRenderJob(self):
        return "pid-1"

    def StartRendering(self, _pid):
        self.started = _pid
        if self.settings:
            path = os.path.join(self.settings["TargetDir"],
                                self.settings["CustomName"] + ".wav")
            with open(path, "wb") as handle:
                handle.write(b"RIFF")
        return True

    def GetRenderJobList(self):
        return []

    def GetRenderJobStatus(self, _pid):
        return {"CompletionPercentage": 100}

    def StopRendering(self, _pid):
        return True


class FakeResolve:
    def __init__(self):
        self.page = None

    def OpenPage(self, page):
        self.page = page
        return True


class FakeSession:
    def __init__(self, project, app=None):
        self._project = project
        self._app = app or FakeResolve()

    @contextmanager
    def locked(self, timeout=10.0):
        yield self

    def project(self):
        return self._project

    def timeline(self):
        return self._project.timeline

    def media_pool(self):
        return self._project.media_pool

    def resolve(self):
        return self._app


def make_session(template=True, **timeline_kwargs):
    timeline = FakeTimeline(**timeline_kwargs)
    pool = FakeMediaPool(FakeItem("Basic Template") if template else None,
                         timeline)
    project = FakeProject(timeline, pool)
    return FakeSession(project), timeline, pool, project


# ------------------------------------------------------------------- helpers
class HelperTests(unittest.TestCase):
    def test_seconds_to_frame_rounds_half_up(self):
        self.assertEqual(resolve.seconds_to_frame(0.0, 24), 0)
        self.assertEqual(resolve.seconds_to_frame(0.5, 24), 12)
        self.assertEqual(resolve.seconds_to_frame(1.0, 25), 25)
        self.assertEqual(resolve.seconds_to_frame(0.02, 24), 0)
        self.assertEqual(resolve.seconds_to_frame(0.03, 24), 1)

    def test_compose_text_modes(self):
        cue = {"primary": "Hello", "secondary": "你好"}
        self.assertEqual(resolve.compose_text(cue), "Hello\n你好")
        self.assertEqual(resolve.compose_text(cue, "primary"), "Hello")
        self.assertEqual(resolve.compose_text(cue, "secondary"), "你好")
        self.assertEqual(
            resolve.compose_text({"primary": "Hi", "secondary": ""}), "Hi")

    def test_build_clip_list_clamps_and_drops(self):
        cues = [
            {"start": 0, "end": 1},      # frame 0..24
            {"start": -1, "end": 1},     # starts before zero: clamp
            {"start": 10, "end": 11},    # past timeline end: drop
        ]
        clips, kept, dropped = resolve.build_clip_list(
            cues, 24.0, 24.0, tl_start=0, tl_end=100, track=1, template="T")
        self.assertEqual(kept, [0, 1])
        self.assertEqual(dropped, [2])
        self.assertEqual(clips[0]["recordFrame"], 0)
        self.assertEqual(clips[0]["endFrame"], 24)
        self.assertEqual(clips[1]["recordFrame"], 0)
        self.assertEqual(clips[1]["endFrame"], 24)
        self.assertTrue(all(c["startFrame"] == 0 for c in clips))

    def test_build_clip_list_template_fps(self):
        clips, _, _ = resolve.build_clip_list(
            [{"start": 0, "end": 2}], 24.0, 30.0, 0, 240, 1, "T")
        self.assertEqual(clips[0]["endFrame"], 60)  # 2s * 30fps


# ---------------------------------------------------------------- template
class TemplateTests(unittest.TestCase):
    def test_finds_existing_basic_template(self):
        session, _tl, _pool, _project = make_session()
        template = resolve.ensure_template(session)
        self.assertEqual(template["name"], "Basic Template")
        self.assertEqual(template["source"], "pool")
        self.assertEqual(template["fps"], 24.0)

    def test_imports_when_missing(self):
        session, _tl, pool, _project = make_session(template=False)
        template = resolve.ensure_template(session)
        self.assertEqual(pool.imported, 1)
        self.assertEqual(template["source"], "imported")
        self.assertEqual(template["name"], "Basic Template")

    def test_cache_reuses_live_item(self):
        session, _tl, pool, _project = make_session()
        cache = {}
        first = resolve.ensure_template(session, cache)
        second = resolve.ensure_template(session, cache)
        self.assertIs(first["item"], second["item"])
        self.assertEqual(pool.imported, 0)


# ---------------------------------------------------------------- captions
class CaptionTests(unittest.TestCase):
    def cues(self):
        return [
            {"start": 0, "end": 1, "primary": "One", "secondary": "一"},
            {"start": 1, "end": 2, "primary": "Two", "secondary": "二"},
        ]

    def test_places_new_track_with_text_and_color(self):
        session, timeline, pool, _project = make_session()
        out = resolve.insert_captions(
            self.cues(), mode="bilingual", track="new", session=session)
        self.assertTrue(out["created_track"])
        self.assertEqual(out["track"], 2)
        self.assertEqual(out["placed"], 2)
        placed = timeline.tracks[("video", 2)]
        self.assertEqual([i.comp.tool.inputs["StyledText"] for i in placed],
                         ["One\n一", "Two\n二"])
        self.assertTrue(all(i.color == "Green" for i in placed))
        self.assertEqual([c["recordFrame"] for c in pool.appended], [0, 24])

    def test_primary_mode_text(self):
        session, timeline, _pool, _project = make_session()
        resolve.insert_captions(self.cues(), mode="primary", track="new",
                                session=session)
        placed = timeline.tracks[("video", 2)]
        self.assertEqual(placed[0].comp.tool.inputs["StyledText"], "One")

    def test_skip_occupied_cues(self):
        session, timeline, _pool, _project = make_session()
        timeline.tracks[("video", 1)] = [FakeItem("old", 0, 24)]
        out = resolve.insert_captions(
            self.cues(), track=1, conflict="skip", session=session)
        self.assertEqual(out["skipped"], 1)
        self.assertEqual(out["placed"], 1)
        placed = timeline.tracks[("video", 1)]
        self.assertEqual(placed[-1].start, 24)

    def test_replace_deletes_overlapping_clips(self):
        session, timeline, _pool, _project = make_session()
        old = FakeItem("old", 0, 30)
        timeline.tracks[("video", 1)] = [old]
        out = resolve.insert_captions(
            self.cues(), track=1, conflict="replace", session=session)
        self.assertIn(old, timeline.deleted)
        self.assertEqual(out["placed"], 2)

    def test_locked_track_is_unlocked_and_relocked(self):
        session, timeline, _pool, _project = make_session()
        timeline.locked[("video", 1)] = True
        out = resolve.insert_captions(
            self.cues(), track=1, conflict="new_track", session=session)
        self.assertEqual(out["placed"], 2)
        self.assertTrue(timeline.locked[("video", 1)])

    def test_out_of_range_track_adds_one(self):
        session, timeline, _pool, _project = make_session()
        out = resolve.insert_captions(
            self.cues(), track=9, conflict="new_track", session=session)
        self.assertTrue(out["created_track"])
        self.assertEqual(out["track"], 2)


# ------------------------------------------------------------------- audio
class AudioRenderTests(unittest.TestCase):
    def setUp(self):
        self.workdir = tempfile.mkdtemp()

    def test_start_export_configures_wav_and_offset(self):
        session, timeline, _pool, project = make_session(
            start=100, end=400, fps=25.0, audio_tracks=2)
        handle = resolve.start_audio_render(
            self.workdir, [2], use_in_out=False, session=session)
        self.assertEqual(project.settings["MarkIn"], 100)
        self.assertEqual(project.settings["MarkOut"], 400)
        self.assertEqual(project.settings["AudioSampleRate"], 48000)
        self.assertEqual(project.format, ("wav", "LinearPCM"))
        self.assertEqual(handle["offset_seconds"], 0.0)
        self.assertEqual(timeline.audio_enabled[1], False)
        self.assertEqual(timeline.audio_enabled[2], True)

    def test_in_out_marks_set_offset(self):
        session, timeline, _pool, _project = make_session(
            start=100, end=400, fps=25.0)
        timeline.marks = {"audio": {"in": 150, "out": 300}}
        handle = resolve.start_audio_render(
            self.workdir, None, use_in_out=True, session=session)
        self.assertEqual(handle["mark_in"], 150)
        self.assertEqual(handle["offset_seconds"], 2.0)

    def test_busy_render_raises(self):
        session, _tl, _pool, project = make_session()
        project.rendering = True
        with self.assertRaises(resolve.ResolveBusy):
            resolve.start_audio_render(self.workdir, None, session=session)

    def test_empty_range_restores_tracks(self):
        session, timeline, _pool, _project = make_session()
        timeline.marks = {"audio": {"in": 50, "out": 50}}
        with self.assertRaises(resolve.ScriptError):
            resolve.start_audio_render(
                self.workdir, [1], use_in_out=True, session=session)
        self.assertEqual(timeline.audio_enabled[1], True)

    def test_export_waits_and_restores(self):
        session, timeline, _pool, _project = make_session(
            start=0, end=240, fps=24.0, audio_tracks=2)
        phases = []
        result = resolve.export_timeline_audio(
            self.workdir, [1], False, session=session,
            progress=lambda phase, pct: phases.append(phase))
        self.assertTrue(result["ok"], result.get("error"))
        self.assertTrue(os.path.isfile(result["path"]))
        self.assertIn("rendering", phases)
        self.assertEqual(timeline.audio_enabled, {1: True, 2: True})
        self.assertEqual(session.resolve().page, "deliver")

    def test_export_cancel(self):
        session, _tl, _pool, _app = make_session()
        cancel = threading.Event()
        cancel.set()
        result = resolve.export_timeline_audio(
            self.workdir, None, False, session=session, cancelled=cancel)
        self.assertTrue(result["cancelled"])
        self.assertFalse(result["ok"])


if __name__ == "__main__":
    unittest.main()
