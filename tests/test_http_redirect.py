#!/usr/bin/env python3
"""One shared redirect handler, with each caller's original refusal behaviour."""
from __future__ import annotations

import ast
import threading
import unittest
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class _RedirectHandler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        self.send_response(302)
        self.send_header("Location", "https://example.invalid/redirect")
        self.end_headers()

    def do_POST(self) -> None:
        self.do_GET()

    def log_message(self, _format: str, *_args: object) -> None:
        return


class RedirectHandlerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), _RedirectHandler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.server.shutdown)
        self.addCleanup(self.server.server_close)
        host, port = self.server.server_address
        self.url = f"http://{host}:{port}/quota"

    def test_only_one_httpredirecthandler_subclass_exists(self) -> None:
        found: list[str] = []
        for path in ROOT.rglob("*.py"):
            if any(part in {".git", "vendor", "__pycache__"} for part in path.parts):
                continue
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            for node in ast.walk(tree):
                if not isinstance(node, ast.ClassDef):
                    continue
                for base in node.bases:
                    name = ast.unparse(base)
                    if name.endswith("HTTPRedirectHandler"):
                        found.append(f"{path.relative_to(ROOT)}:{node.name}")
        self.assertEqual(["ringer_http.py:NoRedirectHandler"], found)

    def test_http_error_mode_raises_httperror(self) -> None:
        from ringer_http import NoRedirectHandler

        opener = urllib.request.build_opener(NoRedirectHandler("http_error"))
        request = urllib.request.Request(self.url, method="GET")
        with self.assertRaises(urllib.error.HTTPError) as raised:
            opener.open(request, timeout=2)
        self.assertEqual(302, raised.exception.code)

    def test_none_mode_still_refuses_the_redirect(self) -> None:
        from ringer_http import NoRedirectHandler

        opener = urllib.request.build_opener(NoRedirectHandler("none"))
        request = urllib.request.Request(self.url, method="GET")
        with self.assertRaises(urllib.error.HTTPError) as raised:
            opener.open(request, timeout=2)
        self.assertEqual(302, raised.exception.code)

    def test_value_error_mode_raises_catalog_message(self) -> None:
        from ringer_http import NoRedirectHandler

        opener = urllib.request.build_opener(NoRedirectHandler("value_error"))
        request = urllib.request.Request(self.url, method="GET")
        with self.assertRaisesRegex(ValueError, "catalog redirect refused"):
            opener.open(request, timeout=2)

    def test_openrouter_worker_refuses_redirects(self) -> None:
        from engines import openrouter_worker as worker

        with self.assertRaises(urllib.error.HTTPError):
            worker.post_once({"model": "x"}, "key", url=self.url, timeout=2)

    def test_catalog_fetch_refuses_redirects(self) -> None:
        import importlib.util

        script = ROOT / "scripts" / "assess_openrouter.py"
        spec = importlib.util.spec_from_file_location("assess_openrouter_redirect", script)
        assert spec and spec.loader
        catalog = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(catalog)
        original = catalog.URL
        catalog.URL = self.url
        self.addCleanup(lambda: setattr(catalog, "URL", original))
        with self.assertRaisesRegex(ValueError, "catalog redirect refused"):
            catalog.fetch(2)


if __name__ == "__main__":
    unittest.main()
