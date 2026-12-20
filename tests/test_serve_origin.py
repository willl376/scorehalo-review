import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from scorehalo import serve


class OriginCheckTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        d = Path(self.tmp.name)
        (d / "p1.musicxml").write_text("<score-partwise/>", encoding="utf-8")
        (d / "manifest.json").write_text(
            json.dumps({"pages": [{"index": 1, "musicxml_path": "p1.musicxml"}]}),
            encoding="utf-8",
        )
        self.httpd = serve.make_server(d, port=0)
        self.port = self.httpd.server_port
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.tmp.cleanup()

    def _post(self, origin=None):
        url = f"http://127.0.0.1:{self.port}/review?index=1&value=accept"
        req = urllib.request.Request(url, method="POST")
        if origin:
            req.add_header("Origin", origin)
        try:
            return urllib.request.urlopen(req, timeout=5).status
        except urllib.error.HTTPError as exc:
            return exc.code

    def _decision(self):
        manifest = json.loads((Path(self.tmp.name) / "manifest.json").read_text())
        return manifest["pages"][0].get("decision")

    def test_cross_origin_post_refused(self):
        self.assertEqual(self._post("http://evil.example"), 403)
        self.assertIsNone(self._decision())

    def test_same_origin_post_allowed(self):
        self.assertEqual(self._post(f"http://127.0.0.1:{self.port}"), 200)
        self.assertEqual(self._decision(), "accept")

    def test_post_without_origin_allowed(self):
        self.assertEqual(self._post(), 200)
        self.assertEqual(self._decision(), "accept")


if __name__ == "__main__":
    unittest.main()
