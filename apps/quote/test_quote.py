"""跑法：cd apps/quote && python3 -m unittest"""
import json, os, threading, unittest
from unittest import mock
from urllib.error import HTTPError
from urllib.request import ProxyHandler, build_opener

import quote

OPEN = build_opener(ProxyHandler({})).open  # 本机地址不走代理


class Level(unittest.TestCase):
    def test_at_100000_is_first_level(self):
        self.assertEqual([quote.approval_level(a) for a in ("0.01", "99999.99", "100000")], [1, 1, 1])

    def test_over_100000_is_second_level(self):
        self.assertEqual([quote.approval_level(a) for a in ("100000.01", "100001", 200000)], [2, 2, 2])

    def test_bad_amount(self):
        for a in ("", "abc", "0", "-1", "NaN", "Infinity", None):
            with self.assertRaises(ValueError, msg=repr(a)):
                quote.approval_level(a)


class Http(unittest.TestCase):
    def setUp(self):
        self.server = quote.make_server(0)
        self.addCleanup(self.server.server_close)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.shutdown)

    def get(self, path):
        with OPEN(f"http://127.0.0.1:{self.server.server_address[1]}{path}", timeout=10) as r:
            return r.read().decode("utf-8")

    def test_loopback_only(self):
        self.assertEqual(self.server.server_address[0], "127.0.0.1")

    def test_version_and_health(self):
        with mock.patch.dict(os.environ, QUOTE_COMMIT="a" * 40):
            self.assertEqual(json.loads(self.get("/version")), {"version": quote.VERSION, "commit": "a" * 40})
        self.assertEqual(json.loads(self.get("/health")), {"status": "ok"})

    def test_level_and_page(self):
        self.assertEqual(json.loads(self.get("/level?amount=100001")), {"amount": "100001", "level": 2, "label": "二级审批"})
        self.assertIn("示例数据是编的", self.get("/"))
        for path, status in (("/level?amount=x", 400), ("/nope", 404)):
            with self.assertRaises(HTTPError) as e:
                self.get(path)
            self.assertEqual(e.exception.code, status)
            e.exception.close()


if __name__ == "__main__":
    unittest.main()
