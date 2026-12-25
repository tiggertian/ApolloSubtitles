"""Workspace API + automatic caption integration tests (Steps 2 and 3)."""

import json
import os
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from unittest import mock

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)

from apollosubtitles.project import load_project
from apollosubtitles.project.storage import history_sidecar_path
from apollosubtitles.ui import server as server_module
from apollosubtitles.ui.server import AppState, make_server


class Api:
    def __init__(self, state, host, port):
        self.state = state
        self.host = host
        self.port = port

    def url(self, path):
        return "http://%s:%d%s" % (self.host, self.port, path)

    def request(self, path, body=None, token=True, origin=None, headers=None):
        hdrs = dict(headers or {})
        data = None
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            hdrs["Content-Type"] = "application/json"
        if token and body is not None:
            hdrs["X-ApolloSubtitles-Token"] = self.state.token
        if origin:
            hdrs["Origin"] = origin
        req = urllib.request.Request(self.url(path), data=data, headers=hdrs,
                                     method="POST" if body is not None else "GET")
        try:
            with urllib.request.urlopen(req, timeout=30) as res:
                raw = res.read()
                ctype = res.headers.get("Content-Type", "")
                if "json" in ctype:
                    return res.status, dict(res.headers), json.loads(raw)
                return res.status, dict(res.headers), raw
        except urllib.error.HTTPError as exc:
            try:
                raw = exc.read()
                try:
                    payload = json.loads(raw)
                except Exception:
                    payload = raw
                return exc.code, dict(exc.headers), payload
            finally:
                exc.close()

    def get(self, path, headers=None):
        status, _headers, payload = self.request(path, None, headers=headers)
        return status, payload

    def post(self, path, body=None, **kwargs):
        status, _headers, payload = self.request(path, body if body is not None else {}, **kwargs)
        return status, payload


class ServerCase(unittest.TestCase):
    def start_server(self):
        self.state = AppState()
        self.server = make_server(self.state, port=0)
        host, port = self.server.server_address[:2]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.api = Api(self.state, host, port)
        return self.api

    def stop_server(self):
        state = getattr(self, "state", None)
        if state is not None:
            state.project_session.close()
        server = getattr(self, "server", None)
        if server is not None:
            server.shutdown()
            server.server_close()
            self.server = None


class AuthAndRoutingTests(ServerCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.start_server()

    def tearDown(self):
        self.stop_server()

    def test_project_routes_require_token_and_same_origin(self):
        status, _ = self.api.post("/api/project/new", {"media_path": ""}, token=False)
        self.assertEqual(status, 403)
        status, _ = self.api.post("/api/project/new", {"media_path": ""},
                                  origin="http://evil.example")
        self.assertEqual(status, 403)
        for path in ("/api/project/operations", "/api/project/save",
                     "/api/project/undo", "/api/project/import",
                     "/api/project/export", "/api/project/transcribe",
                     "/api/project/proposals", "/api/project/proposals/apply"):
            status, _ = self.api.post(path, {}, token=False)
            self.assertEqual(status, 403, path)

    def test_workspace_route_assets_and_static_traversal(self):
        for route in ("/", "/workspace"):
            status, headers, body = self.api.request(route)
            self.assertEqual(status, 200, route)
            html = body.decode("utf-8")
            self.assertIn("ApolloSubtitles", html)
            self.assertIn(self.state.token, html)
            self.assertIn("/static/workspace/assets/", html)
            self.assertNotIn("__APOLLOSUBTITLES_TOKEN__", html)

        asset = None
        for name in os.listdir(os.path.join(server_module.STATIC_DIR,
                                            "workspace", "assets")):
            if name.endswith(".js"):
                asset = name
        self.assertIsNotNone(asset)
        status, _headers, js = self.api.request(
            "/static/workspace/assets/" + asset)
        self.assertEqual(status, 200)
        self.assertTrue(len(js) > 1000)
        status, _ = self.api.get("/static/../README.md")
        self.assertEqual(status, 404)
        status, _ = self.api.get("/static/workspace/..%2F..%2FREADME.md")
        self.assertEqual(status, 404)


class WorkspaceFlowTests(ServerCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.media = os.path.join(self.tmp, "clip.wav")
        with open(self.media, "wb") as handle:
            handle.write(b"RIFF" + b"\x00" * 2048)
        self.start_server()

    def tearDown(self):
        self.stop_server()

    def test_create_import_edit_autosave_reopen_undo_export(self):
        status, data = self.api.post("/api/project/new", {"media_path": self.media})
        self.assertEqual(status, 200)
        self.assertTrue(data["open"])
        self.assertEqual(data["project"]["media"]["path"], self.media)

        # Media preview endpoint supports Range requests.
        status, headers, body = self.api.request(
            "/api/project/media", headers={"Range": "bytes=0-99"})
        self.assertEqual(status, 206)
        self.assertEqual(len(body), 100)
        self.assertTrue(headers["Content-Range"].startswith("bytes 0-99/"))

        # Import an SRT as a caption track.
        srt = os.path.join(self.tmp, "import.srt")
        with open(srt, "w", encoding="utf-8") as handle:
            handle.write("1\n00:00:01,000 --> 00:00:02,000\nFirst imported line\n\n"
                         "2\n00:00:02,500 --> 00:00:03,500\nSecond imported line\n\n")
        status, data = self.api.post("/api/project/import", {"path": srt})
        self.assertEqual(status, 200)
        self.assertEqual(data["imported"]["format"], "srt")
        self.assertEqual(data["imported"]["cues"], 2)
        track = data["project"]["tracks"][0]
        track_id = track["id"]
        first_id = track["cues"][0]["id"]

        # Edit text and timing through semantic operations.
        status, data = self.api.post("/api/project/operations", {
            "type": "update_cue", "track_id": track_id, "cue_id": first_id,
            "patch": {"text": "Edited first line"},
        })
        self.assertEqual(status, 200)
        self.assertEqual(data["project"]["tracks"][0]["cues"][0]["text"],
                         "Edited first line")
        self.assertEqual(data["project"]["tracks"][0]["cues"][0]["provenance"],
                         "edited")

        status, data = self.api.post("/api/project/operations", {
            "type": "insert_cue", "track_id": track_id,
            "start_ms": 400, "end_ms": 900, "text": "Inserted before",
        })
        self.assertEqual(status, 200)
        self.assertEqual(len(data["project"]["tracks"][0]["cues"]), 3)
        status, data = self.api.post("/api/project/undo", {})
        self.assertEqual(status, 200)
        self.assertEqual(len(data["project"]["tracks"][0]["cues"]), 2)
        status, data = self.api.post("/api/project/redo", {})
        self.assertEqual(status, 200)
        self.assertEqual(len(data["project"]["tracks"][0]["cues"]), 3)

        # Invalid overlap / timing comes back as a client error.
        status, error = self.api.post("/api/project/operations", {
            "type": "update_cue", "track_id": track_id, "cue_id": first_id,
            "patch": {"start_ms": 1000, "end_ms": 2600},
        })
        self.assertEqual(status, 400)
        self.assertIn("overlap", error["error"].lower())

        # Save explicitly, then edit text and let debounced autosave commit.
        project_path = os.path.join(self.tmp, "demo.apollo")
        status, data = self.api.post("/api/project/save", {"path": project_path})
        self.assertEqual(status, 200)
        self.assertFalse(data["dirty"])
        self.assertTrue(os.path.isfile(project_path))
        self.assertTrue(os.path.isfile(history_sidecar_path(project_path)))

        status, data = self.api.post("/api/project/operations", {
            "type": "update_cue", "track_id": track_id, "cue_id": first_id,
            "patch": {"text": "Autosaved edit"},
        })
        self.assertEqual(status, 200)
        for _ in range(100):
            if not self.api.get("/api/project")[1]["dirty"]:
                break
            time.sleep(0.03)
        self.assertFalse(self.api.get("/api/project")[1]["dirty"])
        loaded = load_project(project_path)
        saved_cue = next(c for c in loaded["tracks"][0]["cues"]
                         if c["id"] == first_id)
        self.assertEqual(saved_cue["text"], "Autosaved edit")

        # Export from the project in all three formats.
        out = os.path.join(self.tmp, "out")
        status, data = self.api.post("/api/project/export", {
            "outdir": out, "formats": ["srt", "vtt", "ass"],
        })
        self.assertEqual(status, 200)
        files = data["files"]
        self.assertEqual(len(files), 3)
        self.assertTrue(all(os.path.isfile(path) for path in files))
        srt_text = open(files[0], encoding="utf-8").read()
        self.assertIn("Autosaved edit", srt_text)
        self.assertTrue(open(files[1], encoding="utf-8").read().startswith("WEBVTT"))
        self.assertIn("[Events]", open(files[2], encoding="utf-8").read())

        # "Restart": a fresh server opens the same project with history intact.
        self.stop_server()
        self.start_server()
        status, data = self.api.post("/api/project/open", {"path": project_path})
        self.assertEqual(status, 200)
        reopened_cues = {c["id"]: c for c in data["project"]["tracks"][0]["cues"]}
        self.assertEqual(reopened_cues[first_id]["text"], "Autosaved edit")
        self.assertTrue(data["can_undo"])
        status, data = self.api.post("/api/project/undo", {})
        self.assertEqual(status, 200)
        undone_cues = {c["id"]: c for c in data["project"]["tracks"][0]["cues"]}
        self.assertEqual(undone_cues[first_id]["text"], "Edited first line")
        self.assertTrue(data["can_redo"])

    def test_import_vtt_and_ass_and_create_empty_track(self):
        status, data = self.api.post("/api/project/new", {})
        self.assertEqual(status, 200)
        vtt = os.path.join(self.tmp, "subs.vtt")
        with open(vtt, "w", encoding="utf-8") as handle:
            handle.write("WEBVTT\n\n00:00:00.000 --> 00:00:01.000\nHello\n\n")
        status, data = self.api.post("/api/project/import", {"path": vtt})
        self.assertEqual(status, 200)
        self.assertEqual(data["imported"]["format"], "vtt")
        self.assertEqual(data["project"]["tracks"][0]["role"], "primary")

        ass = os.path.join(self.tmp, "subs.ass")
        with open(ass, "w", encoding="utf-8") as handle:
            handle.write("[Script Info]\nScriptType: v4.00+\n\n[Events]\n"
                         "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
                         "Dialogue: 0,0:00:00.00,0:00:01.50,Default,,0,0,0,,你好，世界\n")
        status, data = self.api.post("/api/project/import", {"path": ass})
        self.assertEqual(status, 200)
        self.assertEqual(data["imported"]["format"], "ass")
        self.assertEqual(data["project"]["tracks"][1]["role"], "secondary")
        self.assertEqual(data["project"]["tracks"][1]["cues"][0]["text"], "你好，世界")

        status, data = self.api.post("/api/project/tracks", {
            "language": "ja", "role": "translation", "name": "Japanese",
        })
        self.assertEqual(status, 200)
        self.assertEqual(len(data["project"]["tracks"]), 3)
        self.assertEqual(data["project"]["tracks"][2]["language"], "ja")

    def test_disk_conflict_is_not_overwritten(self):
        status, data = self.api.post("/api/project/new", {})
        self.assertEqual(status, 200)
        status, data = self.api.post("/api/project/tracks", {"language": "en"})
        self.assertEqual(status, 200)
        track_id = data["project"]["tracks"][0]["id"]
        status, data = self.api.post("/api/project/operations", {
            "type": "insert_cue", "track_id": track_id,
            "start_ms": 0, "end_ms": 1000, "text": "Hello",
        })
        cue_id = data["result"]["cue_id"]
        path = os.path.join(self.tmp, "conflict.apollo")
        status, data = self.api.post("/api/project/save", {"path": path})
        self.assertEqual(status, 200)
        with open(path, "a", encoding="utf-8") as handle:
            handle.write("\n")
        before = open(path, "rb").read()
        # A non-typing operation autosaves immediately and must detect conflict.
        status, data = self.api.post("/api/project/operations", {
            "type": "update_cue", "track_id": track_id, "cue_id": cue_id,
            "patch": {"start_ms": 100, "end_ms": 900},
        })
        self.assertEqual(status, 200)
        self.assertIsNotNone(data["conflict"])
        self.assertEqual(open(path, "rb").read(), before)
        status, error = self.api.post("/api/project/save", {})
        self.assertEqual(status, 409)
        self.assertIn("changed on disk", error["error"])
        self.assertEqual(open(path, "rb").read(), before)
        status, data = self.api.post("/api/project/reload", {})
        self.assertEqual(status, 200)
        self.assertIsNone(data["conflict"])

    def test_malformed_and_newer_projects_are_rejected(self):
        bad = os.path.join(self.tmp, "bad.apollo")
        with open(bad, "w", encoding="utf-8") as handle:
            handle.write("{oops")
        status, error = self.api.post("/api/project/open", {"path": bad})
        self.assertEqual(status, 400)
        self.assertIn("not valid Apollo project JSON", error["error"])
        future = os.path.join(self.tmp, "future.apollo")
        with open(future, "w", encoding="utf-8") as handle:
            json.dump({"schema_version": 99}, handle)
        before = open(future, "rb").read()
        status, error = self.api.post("/api/project/open", {"path": future})
        self.assertEqual(status, 400)
        self.assertIn("newer version", error["error"])
        self.assertEqual(open(future, "rb").read(), before)


FAKE_WORDS = (
    "Welcome to our fencing club. Fencing builds focus, speed, and confidence. "
    "Pneumonoultramicroscopicsilicovolcanoconiosis shines here."
)


def write_fake_whisper(folder, words=FAKE_WORDS, fail=False):
    fake = os.path.join(folder, "fake-whisper")
    with open(fake, "w", encoding="utf-8") as handle:
        handle.write(
            "#!%s\n" % sys.executable
            + "import json, sys\n"
            + "args = sys.argv[1:]\n"
            + "prefix = args[args.index('-of') + 1]\n"
            + "if %r:\n    sys.exit(2)\n" % fail
            + "words = %r.split()\n" % words
            + "tokens, t = [], 500\n"
            + "for word in words:\n"
            + "    tokens.append({'text': ' ' + word,"
            + " 'offsets': {'from': t, 'to': t + 300}, 'p': 0.9})\n"
            + "    t += 400\n"
            + "seg = {'offsets': {'from': tokens[0]['offsets']['from'],"
            + " 'to': tokens[-1]['offsets']['to']},"
            + " 'text': ' '.join(words), 'tokens': tokens}\n"
            + "with open(prefix + '.json', 'w', encoding='utf-8') as out:\n"
            + "    json.dump({'transcription': [seg]}, out)\n")
    os.chmod(fake, 0o755)
    return fake


class AutomaticCaptionTests(ServerCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.media = os.path.join(self.tmp, "narration.wav")
        with open(self.media, "wb") as handle:
            handle.write(b"RIFF" + b"\x00" * 2048)
        self.model = os.path.join(self.tmp, "ggml-tiny-test.bin")
        with open(self.model, "wb") as handle:
            handle.write(b"model")
        self.fake = write_fake_whisper(self.tmp)
        self.start_server()

    def tearDown(self):
        self.stop_server()

    def poll_job(self):
        job = None
        for _ in range(300):
            status, data = self.api.get("/api/project/job")
            self.assertEqual(status, 200)
            job = data["job"]
            if not job["running"]:
                return job
            time.sleep(0.02)
        self.fail("transcription job did not finish")

    def test_media_alone_to_captions_edit_regenerate_and_export(self):
        status, data = self.api.post("/api/project/new", {"media_path": self.media})
        self.assertEqual(status, 200)
        self.assertEqual(data["project"]["tracks"], [])

        models = [{"name": "tiny-test", "path": self.model, "size": 5}]
        with mock.patch.object(server_module.whisper, "find_whisper",
                               return_value=self.fake), \
             mock.patch.object(server_module.whisper, "find_models",
                               return_value=models), \
             mock.patch.object(server_module.whisper, "extract_audio",
                               side_effect=lambda media, workdir: media):
            status, data = self.api.post("/api/project/transcribe", {
                "engine": "whisper", "model": "tiny-test", "lang": "en",
            })
        self.assertEqual(status, 200)
        self.assertTrue(data["job"]["running"])
        job = self.poll_job()
        self.assertEqual(job["exit_code"], 0, job.get("lines"))
        self.assertTrue(os.path.isfile(job["json_path"]))
        self.assertTrue(job["json_ready"])

        status, data = self.api.post("/api/project/proposals", {
            "preset": "standard", "transcript_path": job["json_path"],
        })
        self.assertEqual(status, 200)
        proposals = data["proposals"]
        self.assertTrue(proposals)
        self.assertEqual(data["transcript"]["word_count"], len(FAKE_WORDS.split()))
        # The long token causes an over-limit issue in proposals or diagnostics.
        status, applied = self.api.post("/api/project/proposals/apply", {
            "proposals": proposals, "language": "en",
        })
        self.assertEqual(status, 200)
        report = applied["result"]["report"]
        self.assertEqual(report["applied"], len(proposals))
        tracks = applied["project"]["tracks"]
        self.assertEqual(len(tracks), 1)
        track = tracks[0]
        self.assertEqual(track["role"], "primary")
        cues = track["cues"]
        self.assertEqual(len(cues), len(proposals))
        for prev, cur in zip(cues, cues[1:]):
            self.assertLessEqual(prev["end_ms"], cur["start_ms"])
        self.assertEqual(
            [w["text"] for c in cues for w in c["words"]],
            FAKE_WORDS.split())
        # Every cue that violates line width is reported by diagnostics.
        issues = applied["view"]["issues"]
        view = applied["view"]["tracks"][track["id"]]
        for cue in cues:
            longest = max(len(line) for line in cue["text"].splitlines())
            if longest > applied["project"]["settings"]["captions"]["max_primary"]:
                codes = {f["code"] for f in view["cues"][cue["id"]]}
                self.assertIn("over-limit", codes)
        self.assertTrue(any(issue["code"] == "over-limit" for issue in issues))

        # Edit a cue, regenerate proposals for the whole track, and reapply.
        first = cues[0]
        status, data = self.api.post("/api/project/operations", {
            "type": "update_cue", "track_id": track["id"],
            "cue_id": first["id"], "patch": {"text": "My edited opening."},
        })
        self.assertEqual(status, 200)
        status, data = self.api.post("/api/project/proposals", {
            "preset": "standard", "transcript_path": job["json_path"],
        })
        self.assertEqual(status, 200)
        status, data = self.api.post("/api/project/proposals/apply", {
            "proposals": data["proposals"], "track_id": track["id"],
        })
        self.assertEqual(status, 200)
        report = data["result"]["report"]
        self.assertGreaterEqual(report["retained"], 1)
        cues = data["project"]["tracks"][0]["cues"]
        self.assertEqual(cues[0]["id"], first["id"])
        self.assertEqual(cues[0]["text"], "My edited opening.")
        self.assertEqual(cues[0]["provenance"], "edited")
        for prev, cur in zip(cues, cues[1:]):
            self.assertLessEqual(prev["end_ms"], cur["start_ms"])

        # Export the reviewed track.
        out = os.path.join(self.tmp, "exported")
        status, data = self.api.post("/api/project/export", {
            "outdir": out, "formats": ["srt", "vtt", "ass"],
        })
        self.assertEqual(status, 200)
        files = data["files"]
        self.assertEqual(len(files), 3)
        srt = open(files[0], encoding="utf-8").read()
        self.assertIn("My edited opening.", srt)

    def test_chinese_transcript_fixture_through_workspace(self):
        status, data = self.api.post("/api/project/new", {"media_path": self.media})
        self.assertEqual(status, 200)
        text = "欢迎来到我们的击剑俱乐部。每节课都从步法开始！"
        words = [{"word": ch, "start": round(0.5 + i * 0.18, 3),
                  "end": round(0.5 + i * 0.18 + 0.16, 3), "confidence": 0.88}
                 for i, ch in enumerate(text)]
        transcript_path = os.path.join(self.tmp, "chinese.json")
        with open(transcript_path, "w", encoding="utf-8") as handle:
            json.dump({"language": "zh", "segments": [{
                "start": words[0]["start"], "end": words[-1]["end"],
                "text": text, "words": words,
            }]}, handle, ensure_ascii=False)
        status, data = self.api.post("/api/project/proposals", {
            "transcript_path": transcript_path,
            "preset": "compact-social",
        })
        self.assertEqual(status, 200)
        self.assertEqual(data["segmentation"]["options"]["max_chars"], 30)
        self.assertGreaterEqual(len(data["proposals"]), 2)
        self.assertEqual("".join(c.replace("\n", "") for c in
                                 [p["text"] for p in data["proposals"]]), text)
        status, data = self.api.post("/api/project/proposals/apply", {
            "proposals": data["proposals"],
        })
        self.assertEqual(status, 200)
        track = data["project"]["tracks"][0]
        self.assertEqual(track["language"], "zh")
        cues = track["cues"]
        self.assertEqual("".join(c["text"].replace("\n", "") for c in cues), text)
        for prev, cur in zip(cues, cues[1:]):
            self.assertLessEqual(prev["end_ms"], cur["start_ms"])
        out = os.path.join(self.tmp, "zh-out")
        status, data = self.api.post("/api/project/export", {
            "outdir": out, "formats": ["srt"],
        })
        self.assertEqual(status, 200)
        self.assertIn("欢迎来到", open(data["files"][0], encoding="utf-8").read())

    def test_transcription_requires_an_engine_and_media(self):
        status, error = self.api.post("/api/project/transcribe", {})
        self.assertEqual(status, 400)
        self.assertIn("Open or create a project", error["error"])
        self.api.post("/api/project/new", {"media_path": self.media})
        with mock.patch.object(server_module, "find_autosubs", return_value=None), \
             mock.patch.object(server_module.whisper, "find_whisper", return_value=None):
            status, error = self.api.post("/api/project/transcribe", {
                "engine": "auto",
            })
        self.assertEqual(status, 400)
        self.assertIn("No transcription engine", error["error"])

    def test_failed_transcription_job_reports_error(self):
        self.fake = write_fake_whisper(self.tmp, fail=True)
        self.api.post("/api/project/new", {"media_path": self.media})
        models = [{"name": "tiny-test", "path": self.model, "size": 5}]
        with mock.patch.object(server_module.whisper, "find_whisper",
                               return_value=self.fake), \
             mock.patch.object(server_module.whisper, "find_models",
                               return_value=models), \
             mock.patch.object(server_module.whisper, "extract_audio",
                               side_effect=lambda media, workdir: media):
            status, data = self.api.post("/api/project/transcribe", {
                "engine": "whisper", "model": "tiny-test", "force": True,
            })
        self.assertEqual(status, 200)
        job = self.poll_job()
        self.assertEqual(job["exit_code"], 2)
        self.assertFalse(job["json_ready"])


if __name__ == "__main__":
    unittest.main()
