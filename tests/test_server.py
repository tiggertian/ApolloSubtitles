"""Smoke tests for the local UI server."""

import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)

from apollosubtitles.ui.server import AppState, make_server


class ServerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        for name in ("clip.wav", "english.txt", "project.apollo", "notes.pdf"):
            with open(os.path.join(cls.tmp, name), "w", encoding="utf-8") as handle:
                handle.write("stub")

        cls.state = AppState(project_dir=cls.tmp)
        cls.server = make_server(cls.state, port=0)
        cls.host, cls.port = cls.server.server_address[:2]
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.state.project_session.close()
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

    def test_health_and_workspace_index(self):
        status, _, body = self.get("/api/health")
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(body)["ok"])

        for path in ("/", "/workspace"):
            status, _, body = self.get(path)
            html = body.decode("utf-8")
            self.assertEqual(status, 200, path)
            self.assertIn("ApolloSubtitles", html)
            self.assertIn(self.state.token, html)
            self.assertNotIn("__APOLLOSUBTITLES_TOKEN__", html)

    def test_post_requires_token_and_same_origin(self):
        status, _, _ = self.post("/api/project/new", {}, token=False)
        self.assertEqual(status, 403)
        status, _, _ = self.post("/api/project/new", {}, token=True,
                                 origin="http://evil.example")
        self.assertEqual(status, 403)

    def test_browse_filters_by_kind(self):
        def browse(kind=""):
            query = "?path=%s" % urllib.request.quote(self.tmp)
            if kind:
                query += "&kind=%s" % kind
            _, _, body = self.get("/api/browse" + query)
            return {f["name"] for f in json.loads(body)["files"]}

        self.assertIn("clip.wav", browse("media"))
        self.assertNotIn("english.txt", browse("media"))
        self.assertIn("english.txt", browse("script"))
        self.assertIn("project.apollo", browse("project"))
        self.assertIn("notes.pdf", browse())


if __name__ == "__main__":
    unittest.main()
