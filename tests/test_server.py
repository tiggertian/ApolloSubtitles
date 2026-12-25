"""Smoke tests for the local UI server."""

import json
import os
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
import wave
from unittest import mock

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)

from apollosubtitles.timings import load
from apollosubtitles.ui import server as server_module
from apollosubtitles.ui.server import AppState, make_server
from tests.fixtures import write_demo


class _Ctx:
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class _FakeProject:
    def IsRenderingInProgress(self):
        return False


class _FakeResolveSession:
    """Just enough of a session for the import-audio pre-check."""

    def locked(self, timeout=10.0):
        return _Ctx()

    def project(self):
        return _FakeProject()


class ServerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        cls.wav = os.path.join(cls.tmp, "narration.wav")
        with wave.open(cls.wav, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(8000)
            w.writeframes(b"\x00\x00" * 8000)

        en, zh, timings = write_demo(os.path.join(cls.tmp, "scripts"))
        cls.state = AppState()
        cls.state.paths.update({
            "audio": cls.wav,
            "timings": timings,
            "primary": en,
            "secondary": zh,
        })
        cls.state.outdir = cls.tmp
        cls.server = make_server(cls.state, port=0)
        cls.host, cls.port = cls.server.server_address[:2]
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def url(self, path):
        return "http://%s:%d%s" % (self.host, self.port, path)

    def get(self, path, headers=None):
        req = urllib.request.Request(self.url(path), headers=headers or {})
        with urllib.request.urlopen(req, timeout=10) as res:
            return res.status, dict(res.headers), res.read()

    def post(self, path, body, token=True, origin=None):
        headers = {"Content-Type": "application/json"}
        if token:
            headers["X-ApolloSubtitles-Token"] = self.state.token
        if origin:
            headers["Origin"] = origin
        req = urllib.request.Request(
            self.url(path), data=json.dumps(body).encode("utf-8"),
            headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=30) as res:
                return res.status, dict(res.headers), res.read()
        except urllib.error.HTTPError as exc:
            try:
                return exc.code, dict(exc.headers), exc.read()
            finally:
                exc.close()

    def test_health_and_index(self):
        status, _, body = self.get("/api/health")
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(body)["ok"])

        status, _, body = self.get("/")
        html = body.decode("utf-8")
        self.assertEqual(status, 200)
        self.assertIn("ApolloSubtitles", html)
        self.assertIn(self.state.token, html)

    def test_state_reports_files(self):
        _, _, body = self.get("/api/state")
        data = json.loads(body)
        self.assertEqual(data["files"]["primary"]["lines"], 8)
        self.assertEqual(data["files"]["secondary"]["lines"], 8)
        self.assertEqual(data["files"]["audio"]["kind"], "audio")
        self.assertTrue(data["engine"])

    def test_post_requires_token_and_same_origin(self):
        status, _, _ = self.post("/api/state", {}, token=False)
        self.assertEqual(status, 403)
        status, _, _ = self.post("/api/state", {}, token=True,
                                 origin="http://evil.example")
        self.assertEqual(status, 403)

    def test_unknown_file_is_rejected(self):
        status, _, body = self.post(
            "/api/state", {"paths": {"audio": "/definitely/not/here.wav"}})
        self.assertEqual(status, 400)
        self.assertIn("not found", json.loads(body)["error"])

    def test_browse_lists_script_files(self):
        scripts_dir = os.path.dirname(self.state.paths["primary"])
        _, _, body = self.get(
            "/api/browse?path=%s&kind=script" % urllib.request.quote(scripts_dir))
        data = json.loads(body)
        names = {f["name"] for f in data["files"]}
        self.assertIn("english.txt", names)
        self.assertIn("chinese.txt", names)

    def test_align_then_export(self):
        status, _, body = self.post("/api/align", {})
        self.assertEqual(status, 200)
        result = json.loads(body)["result"]
        self.assertEqual(result["summary"]["cues"], 8)

        out = os.path.join(self.tmp, "out")
        status, _, body = self.post("/api/export", {"outdir": out})
        self.assertEqual(status, 200)
        files = json.loads(body)["files"]
        self.assertEqual(len(files), 4)
        self.assertTrue(all(os.path.isfile(p) for p in files))

    def test_export_secondary_named_after_media(self):
        status, _, body = self.post("/api/align", {})
        self.assertEqual(status, 200)
        status, _, body = self.post("/api/export", {
            "mode": "secondary", "media_name": True})
        self.assertEqual(status, 200)
        data = json.loads(body)
        target = os.path.join(self.tmp, "narration.srt")
        self.assertEqual(data["files"], [target])
        self.assertTrue(os.path.isfile(target))
        with open(target, encoding="utf-8") as f:
            srt = f.read()
        self.assertIn("欢迎来到我们的击剑俱乐部。", srt)
        self.assertNotIn("Welcome to our fencing club.", srt)
        self.assertEqual(data["state"]["export"]["mode"], "secondary")
        self.assertTrue(data["state"]["export"]["media_name"])
        # restore defaults for the other tests on this shared state
        self.post("/api/state", {"export": {"mode": "all", "media_name": True}})

    def test_export_multiple_formats(self):
        status, _, body = self.post("/api/align", {})
        self.assertEqual(status, 200)
        out = os.path.join(self.tmp, "multi")
        status, _, body = self.post("/api/export", {
            "outdir": out, "mode": "all", "formats": ["srt", "vtt", "ass"]})
        self.assertEqual(status, 200)
        data = json.loads(body)
        names = [os.path.basename(p) for p in data["files"]]
        self.assertIn("bilingual.vtt", names)
        self.assertIn("bilingual.ass", names)
        self.assertIn("english.srt", names)
        self.assertEqual(data["state"]["export"]["formats"],
                         ["srt", "vtt", "ass"])
        with open(os.path.join(out, "bilingual.ass"), encoding="utf-8") as f:
            self.assertIn("Dialogue: 0,", f.read())
        with open(os.path.join(out, "bilingual.vtt"), encoding="utf-8") as f:
            self.assertTrue(f.read().startswith("WEBVTT"))

        status, _, body = self.post("/api/state", {
            "export": {"formats": ["bogus"]}})
        self.assertEqual(status, 400)
        self.post("/api/state", {"export": {"formats": ["srt"]}})

    def test_options_keep_result_but_mark_stale(self):
        self.post("/api/align", {})
        status, _, body = self.post("/api/state", {"options": {"hold": 0.5}})
        self.assertEqual(status, 200)
        data = json.loads(body)
        self.assertIsNotNone(data["result"])
        self.assertEqual(data["options"]["hold"], 0.5)

    def test_media_range(self):
        status, headers, body = self.get(
            "/api/media?file=audio", headers={"Range": "bytes=0-99"})
        self.assertEqual(status, 206)
        self.assertEqual(len(body), 100)
        self.assertTrue(headers["Content-Range"].startswith("bytes 0-99/"))

        status, headers, body = self.get("/api/media?file=audio")
        self.assertEqual(status, 200)
        self.assertTrue(headers["Accept-Ranges"] == "bytes")

    def test_resolve_status_endpoint_caches(self):
        fake = {
            "available": True, "running": True, "busy": False,
            "version": "20.3", "product": "DaVinci Resolve",
            "platform": "darwin", "library": "/x/fusionscript.so",
            "error": None,
        }
        with mock.patch.object(server_module.resolve, "status",
                               return_value=dict(fake)):
            status, _, body = self.get("/api/resolve/status")
        self.assertEqual(status, 200)
        data = json.loads(body)
        self.assertTrue(data["resolve"]["available"])
        self.assertTrue(data["resolve"]["checked"])
        # The cached copy rides along in /api/state without calling Resolve.
        _, _, body = self.get("/api/state")
        self.assertTrue(json.loads(body)["resolve"]["available"])

    def test_resolve_timeline_endpoint(self):
        info = {
            "ok": True, "project": "P", "timeline": "T", "fps": 24.0,
            "start_frame": 0, "end_frame": 240, "start_tc": "00:00:00:00",
            "duration_seconds": 10.0, "video_tracks": 1, "audio_tracks": 2,
            "video_track_names": ["V1"], "audio_track_names": ["A1", "A2"],
            "audio_enabled": [True, False], "mark_in": 0, "mark_out": 240,
            "has_in_out": False, "offset_seconds": 0.0,
        }
        with mock.patch.object(server_module.resolve, "timeline_info",
                               return_value=dict(info)):
            status, _, body = self.get("/api/resolve/timeline")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["timeline"]["timeline"], "T")

    def test_resolve_send_requires_alignment_then_sends(self):
        with self.state.lock:
            saved = self.state.result
            self.state.result = None
        try:
            status, _, body = self.post("/api/resolve/send", {})
            self.assertEqual(status, 400)
            self.assertIn("alignment", json.loads(body)["error"])
        finally:
            with self.state.lock:
                self.state.result = saved

        self.post("/api/align", {})
        sent = {
            "ok": True, "placed": 8, "skipped": 0, "failed": 0, "track": 2,
            "created_track": True, "template": "Basic Template",
            "template_fps": 24.0, "mode": "primary", "conflict": "skip",
            "errors": [],
        }
        with mock.patch.object(server_module.resolve, "insert_captions",
                               return_value=dict(sent)) as patched:
            status, _, body = self.post("/api/resolve/send", {
                "mode": "primary", "track": 2, "conflict": "skip"})
        self.assertEqual(status, 200)
        data = json.loads(body)
        self.assertEqual(data["sent"]["placed"], 8)
        self.assertEqual(data["state"]["last_send"]["sent"]["placed"], 8)
        kwargs = patched.call_args.kwargs
        self.assertEqual(kwargs["mode"], "primary")
        self.assertEqual(kwargs["track"], 2)
        self.assertEqual(kwargs["conflict"], "skip")
        self.assertEqual(len(patched.call_args.args[0]), 8)


class RenderEndpointTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.state = AppState(resolve_session=_FakeResolveSession())
        cls.server = make_server(cls.state, port=0)
        cls.host, cls.port = cls.server.server_address[:2]
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def post(self, path, body):
        headers = {"Content-Type": "application/json",
                   "X-ApolloSubtitles-Token": self.state.token}
        req = urllib.request.Request(
            "http://%s:%d%s" % (self.host, self.port, path),
            data=json.dumps(body).encode("utf-8"), headers=headers,
            method="POST")
        try:
            with urllib.request.urlopen(req, timeout=10) as res:
                return res.status, res.read()
        except urllib.error.HTTPError as exc:
            try:
                return exc.code, exc.read()
            finally:
                exc.close()

    def get(self, path):
        req = urllib.request.Request(
            "http://%s:%d%s" % (self.host, self.port, path))
        with urllib.request.urlopen(req, timeout=10) as res:
            return res.status, res.read()

    def test_import_audio_starts_render_and_adopts_result(self):
        done_path = os.path.join(self.state.audio_dir, "timeline.wav")
        with open(done_path, "wb") as handle:
            handle.write(b"RIFF")
        done = {
            "ok": True, "path": done_path, "offset_seconds": 1.5,
            "mark_in": 36, "mark_out": 240, "fps": 24.0, "pid": "p1",
            "project": "P", "timeline": "T", "error": None,
        }
        with mock.patch.object(server_module.resolve,
                               "export_timeline_audio", return_value=dict(done)):
            status, body = self.post("/api/resolve/import-audio",
                                     {"audio_tracks": [1], "use_in_out": False})
            self.assertEqual(status, 200)
            render = json.loads(body)["render"]
            for _ in range(200):
                _, raw = self.get("/api/render")
                render = json.loads(raw)["render"]
                if not render["running"]:
                    break
                time.sleep(0.02)
        self.assertEqual(render["phase"], "done")
        self.assertEqual(render["result"]["path"], done_path)

        _, raw = self.get("/api/state")
        state = json.loads(raw)
        self.assertEqual(state["paths"]["audio"], done_path)
        self.assertEqual(state["paths"]["timings"], "")
        self.assertAlmostEqual(state["options"]["offset"], 1.5)
        self.assertEqual(state["audio_source"]["kind"], "timeline")
        self.assertEqual(state["audio_source"]["offset_seconds"], 1.5)

    def test_import_audio_409_while_render_running(self):
        with self.state.render_job.lock:
            self.state.render_job.running = True
        try:
            status, body = self.post("/api/resolve/import-audio", {})
            self.assertEqual(status, 409)
        finally:
            with self.state.render_job.lock:
                self.state.render_job.running = False

    def test_render_cancel_endpoint(self):
        status, body = self.post("/api/render/cancel", {})
        self.assertEqual(status, 200)
        self.assertIn("render", json.loads(body))


class EditorEndpointTests(unittest.TestCase):
    """The transcript and cue-timing editors, isolated from other state."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        en, zh, timings = write_demo(os.path.join(cls.tmp, "scripts"))
        cls.state = AppState()
        cls.state.paths.update({"primary": en, "secondary": zh,
                                "timings": timings})
        cls.state.outdir = cls.tmp
        cls.server = make_server(cls.state, port=0)
        cls.host, cls.port = cls.server.server_address[:2]
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def url(self, path):
        return "http://%s:%d%s" % (self.host, self.port, path)

    def get(self, path):
        req = urllib.request.Request(self.url(path))
        with urllib.request.urlopen(req, timeout=10) as res:
            return res.status, res.read()

    def post(self, path, body):
        headers = {"Content-Type": "application/json",
                   "X-ApolloSubtitles-Token": self.state.token}
        req = urllib.request.Request(
            self.url(path), data=json.dumps(body).encode("utf-8"),
            headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=30) as res:
                return res.status, res.read()
        except urllib.error.HTTPError as exc:
            try:
                return exc.code, exc.read()
            finally:
                exc.close()

    def test_cue_edit_requires_alignment(self):
        with self.state.lock:
            saved = self.state.result
            self.state.result = None
        try:
            status, body = self.post("/api/cue",
                                     {"n": 1, "start": 0.0, "end": 1.0})
        finally:
            with self.state.lock:
                self.state.result = saved
        self.assertEqual(status, 400)
        self.assertIn("alignment", json.loads(body)["error"])

    def test_cue_edit_updates_result_and_export(self):
        status, _ = self.post("/api/align", {})
        self.assertEqual(status, 200)

        status, body = self.post("/api/cue",
                                 {"n": 1, "start": 0.5, "end": 2.0})
        self.assertEqual(status, 200)
        cue = json.loads(body)["result"]["cues"][0]
        self.assertEqual(cue["start"], 0.5)
        self.assertEqual(cue["end"], 2.0)
        self.assertAlmostEqual(cue["dur"], 1.5, places=3)
        self.assertIsInstance(cue["flags"], list)

        out = os.path.join(self.tmp, "edited-out")
        status, _ = self.post("/api/export", {"outdir": out})
        self.assertEqual(status, 200)
        with open(os.path.join(out, "bilingual.srt"), encoding="utf-8") as f:
            srt = f.read()
        self.assertIn("00:00:00,500 --> 00:00:02,000", srt)

        status, body = self.post("/api/cue",
                                 {"n": 1, "start": 2.0, "end": 1.0})
        self.assertEqual(status, 400)
        status, body = self.post("/api/cue",
                                 {"n": 999, "start": 0.0, "end": 1.0})
        self.assertEqual(status, 400)

    def test_cue_text_edit_exports_new_text(self):
        status, _ = self.post("/api/align", {})
        self.assertEqual(status, 200)
        status, body = self.post("/api/cue",
                                 {"n": 1, "secondary": "改写后的第一句"})
        self.assertEqual(status, 200)
        cue = json.loads(body)["result"]["cues"][0]
        self.assertEqual(cue["secondary"], "改写后的第一句")
        self.assertIsInstance(cue["flags"], list)

        out = os.path.join(self.tmp, "text-out")
        status, body = self.post("/api/export", {
            "outdir": out, "mode": "secondary", "media_name": False})
        self.assertEqual(status, 200)
        files = json.loads(body)["files"]
        self.assertEqual(len(files), 1)
        with open(files[0], encoding="utf-8") as f:
            srt = f.read()
        self.assertIn("改写后的第一句", srt)
        self.assertNotIn("欢迎来到我们的击剑俱乐部。", srt)

        status, _ = self.post("/api/cue",
                              {"n": 1, "primary": ""})
        self.assertEqual(status, 400)
        self.post("/api/state", {"export": {"mode": "all"}})

    def test_transcript_roundtrip_and_edit(self):
        status, body = self.get("/api/transcript")
        self.assertEqual(status, 200)
        data = json.loads(body)
        self.assertIn(data["kind"], ("word", "segment"))
        units = data["units"]
        self.assertTrue(units)
        self.assertEqual(set(units[0]), {"start", "end", "text"})

        units[0]["text"] = units[0]["text"] + "!"
        units[0]["end"] = round(units[0]["end"] + 0.2, 3)
        status, body = self.post("/api/transcript", {"units": units})
        self.assertEqual(status, 200)
        saved = json.loads(body)
        self.assertTrue(saved["path"].endswith(".edited.json"))
        self.assertTrue(os.path.isfile(saved["path"]))
        self.assertEqual(saved["state"]["paths"]["timings"], saved["path"])
        self.assertIsNone(saved["state"]["result"])

        reloaded, _kind = load(saved["path"])
        self.assertEqual(len(reloaded), len(units))
        self.assertEqual(reloaded[0][2], units[0]["text"])

        status, _ = self.post("/api/align", {})
        self.assertEqual(status, 200)


class AutoTimingsTests(unittest.TestCase):
    """Picking narration media adopts a timings file sitting beside it."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        cls.video = os.path.join(cls.tmp, "clip.mov")
        cls.json = os.path.join(cls.tmp, "clip.json")
        cls.bare = os.path.join(cls.tmp, "other.mov")
        for path, data in ((cls.video, b"mov"), (cls.bare, b"mov"),
                           (cls.json, b'{"segments": []}')):
            with open(path, "wb") as f:
                f.write(data)
        cls.state = AppState()
        cls.server = make_server(cls.state, port=0)
        cls.host, cls.port = cls.server.server_address[:2]
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def post(self, path, body):
        headers = {"Content-Type": "application/json",
                   "X-ApolloSubtitles-Token": self.state.token}
        req = urllib.request.Request(
            "http://%s:%d%s" % (self.host, self.port, path),
            data=json.dumps(body).encode("utf-8"), headers=headers,
            method="POST")
        with urllib.request.urlopen(req, timeout=10) as res:
            return json.loads(res.read())

    def test_audio_choice_adopts_and_clears_sibling_timings(self):
        data = self.post("/api/state", {"paths": {"audio": self.video}})
        self.assertEqual(data["paths"]["timings"], self.json)
        self.assertEqual(data["outdir"], self.tmp)

        data = self.post("/api/state", {"paths": {"audio": self.bare}})
        self.assertEqual(data["paths"]["audio"], self.bare)
        self.assertEqual(data["paths"]["timings"], "")


class WhisperTranscribeTests(unittest.TestCase):
    """Transcribing with a whisper.cpp CLI, end to end through the API."""

    WORDS = (
        "Welcome to our fencing club. Fencing builds focus, speed, and "
        "confidence. Every session starts with footwork. Beginners learn "
        "with a mask and a light blade. Coaches watch every touch and every "
        "habit. Progress is measured in small wins. Parents see the change "
        "within a season. Come try a free session this weekend.")

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        cls.audio = os.path.join(cls.tmp, "clip.wav")
        with open(cls.audio, "wb") as f:
            f.write(b"RIFF")
        cls.model = os.path.join(cls.tmp, "ggml-tiny-test.bin")
        with open(cls.model, "wb") as f:
            f.write(b"model")
        cls.fake = os.path.join(cls.tmp, "fake-whisper")
        with open(cls.fake, "w", encoding="utf-8") as f:
            f.write(
                "#!%s\n" % sys.executable
                + "import json, sys\n"
                + "args = sys.argv[1:]\n"
                + "prefix = args[args.index('-of') + 1]\n"
                + "words = %r.split()\n" % cls.WORDS
                + "tokens, t = [], 500\n"
                + "for word in words:\n"
                + "    tokens.append({'text': ' ' + word,"
                + " 'offsets': {'from': t, 'to': t + 300}})\n"
                + "    t += 400\n"
                + "seg = {'offsets': {'from': tokens[0]['offsets']['from'],"
                + " 'to': tokens[-1]['offsets']['to']},"
                + " 'text': ' '.join(words), 'tokens': tokens}\n"
                + "with open(prefix + '.json', 'w', encoding='utf-8') as out:\n"
                + "    json.dump({'transcription': [seg]}, out)\n")
        os.chmod(cls.fake, 0o755)

        en, zh, _timings = write_demo(os.path.join(cls.tmp, "scripts"))
        cls.state = AppState()
        cls.state.paths.update({"audio": cls.audio, "primary": en,
                                "secondary": zh})
        cls.server = make_server(cls.state, port=0)
        cls.host, cls.port = cls.server.server_address[:2]
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def url(self, path):
        return "http://%s:%d%s" % (self.host, self.port, path)

    def get(self, path):
        req = urllib.request.Request(self.url(path))
        with urllib.request.urlopen(req, timeout=10) as res:
            return json.loads(res.read())

    def post(self, path, body):
        headers = {"Content-Type": "application/json",
                   "X-ApolloSubtitles-Token": self.state.token}
        req = urllib.request.Request(
            self.url(path), data=json.dumps(body).encode("utf-8"),
            headers=headers, method="POST")
        with urllib.request.urlopen(req, timeout=30) as res:
            return json.loads(res.read())

    def test_whisper_engine_transcribes_and_aligns(self):
        models = [{"name": "tiny-test", "path": self.model, "size": 5}]
        with mock.patch.object(server_module.whisper, "find_whisper",
                               return_value=self.fake), \
             mock.patch.object(server_module.whisper, "find_models",
                               return_value=models), \
             mock.patch.object(server_module.whisper, "extract_audio",
                               side_effect=lambda media, workdir: media):
            data = self.post("/api/transcribe", {
                "engine": "whisper", "model": "tiny-test", "lang": "en"})
        self.assertTrue(data["job"]["running"] or data["job"]["exit_code"] == 0)
        json_path = os.path.join(self.tmp, "clip.json")
        self.assertEqual(data["state"]["paths"]["timings"], json_path)

        job = data["job"]
        for _ in range(300):
            job = self.get("/api/job")
            if not job["running"]:
                break
            time.sleep(0.02)
        self.assertFalse(job["running"])
        self.assertEqual(job["exit_code"], 0, job["lines"])
        self.assertTrue(os.path.isfile(json_path))

        transcript = self.get("/api/transcript")
        self.assertEqual(transcript["kind"], "word")
        self.assertTrue(transcript["units"])

        aligned = self.post("/api/align", {})
        self.assertEqual(aligned["result"]["summary"]["cues"], 8)
        self.assertGreaterEqual(aligned["result"]["summary"]["match_pct"], 90.0)


if __name__ == "__main__":
    unittest.main()
