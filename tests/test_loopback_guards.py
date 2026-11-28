"""Loopback Host guard, security headers, body-cap, and info-leak regression
tests for the Regex Droid Studio server (audit #078)."""
import http.client
import json
import socket
import threading
import time
import unittest
from http.server import ThreadingHTTPServer

import os
import sys
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "src")))

from regex_droid_builder.ui_server import RegexHTTPHandler, _is_trusted_host


def _free_port():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class TestLoopbackGuards(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.port = _free_port()
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", cls.port), RegexHTTPHandler)
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()
        time.sleep(0.2)

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()

    def _raw(self, method, path, host, body=None, extra_headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        headers = {"Host": host, "Connection": "close"}
        if extra_headers:
            headers.update(extra_headers)
        conn.request(method, path, body=body, headers=headers)
        resp = conn.getresponse()
        data = resp.read()
        conn.close()
        return resp.status, {k.lower(): v for k, v in resp.getheaders()}, data

    def test_trusted_hosts(self):
        for h in ("127.0.0.1", "127.0.0.1:8101", "localhost", "localhost:3000", "[::1]:8101", "::1"):
            self.assertTrue(_is_trusted_host(h), h)
        for h in ("", "evil.example.invalid", "127.0.0.1.evil.com", "example.com"):
            self.assertFalse(_is_trusted_host(h), h)

    def test_evil_host_rejected(self):
        status, _, _ = self._raw("GET", "/api/health", "evil.example.invalid")
        self.assertEqual(status, 403)
        status, _, _ = self._raw(
            "POST", "/api/explain", "evil.example.invalid",
            body=b"{}", extra_headers={"Content-Type": "application/json"}
        )
        self.assertEqual(status, 403)

    def test_security_headers_and_banner(self):
        import urllib.request
        with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/api/health", timeout=5) as resp:
            self.assertEqual(resp.status, 200)
            self.assertEqual(resp.headers.get("X-Content-Type-Options"), "nosniff")
            self.assertIn("strict-origin", resp.headers.get("Referrer-Policy") or "")
            csp = resp.headers.get("Content-Security-Policy") or ""
            self.assertIn("frame-ancestors", csp)
            self.assertIn("http://127.0.0.1:3000", csp)
            self.assertTrue(resp.headers.get("Server", "").startswith("RegexDroid"))
            self.assertNotIn("Python", resp.headers.get("Server", ""))

    def test_body_cap_enforced(self):
        big = b"x" * (1_048_576 + 8)
        status, _, _ = self._raw(
            "POST", "/api/explain", "127.0.0.1",
            body=big, extra_headers={"Content-Type": "application/json"}
        )
        self.assertEqual(status, 413)

    def test_diagnostics_no_host_fingerprint(self):
        import urllib.request
        with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/api/diagnostics", timeout=5) as resp:
            data = json.loads(resp.read().decode())
        text = json.dumps(data).lower()
        self.assertNotIn("python", text)
        self.assertNotIn(os.path.expanduser("~").lower(), text)
        self.assertEqual(data.get("status"), "HEALTHY")

    def test_traversal_rooted(self):
        status, _, body = self._raw("GET", "/%2e%2e/%2e%2e/etc/hostname", "127.0.0.1")
        self.assertIn(status, (200, 403, 404))
        self.assertNotIn(b"root:", body)


if __name__ == "__main__":
    unittest.main()
