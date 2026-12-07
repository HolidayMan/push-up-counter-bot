"""Run the mobile dashboard flow in a local Chromium browser with synthetic data."""

import functools
import re
import shutil
import subprocess
import tempfile
import threading
import unittest
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

TESTS = Path(__file__).resolve().parent
CHROME = (
    shutil.which("chromium")
    or shutil.which("google-chrome")
    or "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
)


class SilentHandler(SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


@unittest.skipUnless(
    Path(CHROME).is_file() and (TESTS / "test_dashboard_rest.html").is_file(),
    "requires local Chromium and source fixtures",
)
class DashboardRestTest(unittest.TestCase):
    def test_mobile_rest_flow(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            for name in ("index.html", "miniapp.js", "miniapp.css"):
                shutil.copyfile(TESTS.parent / "bot/static" / name, root / name)
            page = root / "index.html"
            page.write_text(
                page.read_text().replace(
                    "https://telegram.org/js/telegram-web-app.js",
                    "./telegram-fixture.js",
                )
            )
            shutil.copyfile(TESTS / "test_dashboard_rest.html", root / "test.html")
            shutil.copyfile(
                TESTS / "dashboard-rest-fixture.js", root / "telegram-fixture.js"
            )
            with ThreadingHTTPServer(
                ("127.0.0.1", 0), functools.partial(SilentHandler, directory=root)
            ) as server:
                threading.Thread(target=server.serve_forever, daemon=True).start()
                try:
                    result = subprocess.run(
                        [
                            CHROME,
                            "--headless",
                            "--disable-background-networking",
                            "--disable-sync",
                            "--no-first-run",
                            "--disable-gpu",
                            "--user-data-dir=" + str(root / "profile"),
                            "--virtual-time-budget=10000",
                            "--dump-dom",
                            f"http://127.0.0.1:{server.server_port}/test.html",
                        ],
                        capture_output=True,
                        timeout=45,
                        check=True,
                    )
                finally:
                    server.shutdown()
            marker = re.search(rb'<body[^>]*data-result="([^"]+)"', result.stdout)
            self.assertEqual(marker[1] if marker else None, b"passed")
