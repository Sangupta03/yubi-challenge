import json
import shutil
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from tests.helpers import small_market
from fairband.data import save_market
from fairband.server import make_server

# never route loopback requests through a system proxy
OPEN = urllib.request.build_opener(urllib.request.ProxyHandler({})).open


class UploadServer(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = Path(tempfile.mkdtemp())
        save_market(small_market()[0], cls.dir)
        cls.files = {n: (cls.dir / f"{n}.csv").read_text(encoding="utf-8")
                     for n in ("bonds", "trades", "curve")}
        cls.server = make_server(str(cls.dir), "127.0.0.1", 0)
        cls.server.RequestHandlerClass.func.log_message = lambda *a: None
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.url = f"http://127.0.0.1:{cls.server.server_port}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        shutil.rmtree(cls.dir)

    def post(self, payload, headers=None):
        request = urllib.request.Request(
            self.url + "/api/value", data=json.dumps(payload).encode(),
            headers={"Content-Type": "application/json", **(headers or {})})
        try:
            with OPEN(request, timeout=60) as response:
                return response.status, json.load(response)
        except urllib.error.HTTPError as error:
            with error:
                return error.code, json.load(error)

    def test_upload_returns_a_report(self):
        status, body = self.post(self.files)
        self.assertEqual(status, 200, body)
        with OPEN(self.url + body["url"], timeout=30) as response:
            self.assertIn("your uploaded data", response.read().decode())

    def test_bad_uploads_get_a_readable_error(self):
        for payload in ({}, [1], {**self.files, "curve": "nonsense"}, {**self.files, "trades": ""},
                        {**self.files, "level": 7}):
            status, body = self.post(payload)
            self.assertEqual(status, 400)
            self.assertTrue(body["error"])

    def test_other_websites_cannot_post(self):
        status, _ = self.post(self.files, {"Origin": "http://evil.example"})
        self.assertEqual(status, 403)


if __name__ == "__main__":
    unittest.main()
