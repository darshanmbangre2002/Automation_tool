from __future__ import annotations

import asyncio
import json
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from automation.playwright_generator import PlaywrightGenerator
from automation.test_runner import TestRunner
from crawler.site_mapper import SiteMapper


class _AuthAppHandler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args: object) -> None:
        return

    def _is_authenticated(self) -> bool:
        cookies = self.headers.get("Cookie", "")
        return "session=auth-ok" in cookies

    def do_GET(self) -> None:
        if self.path == "/":
            target = "/dashboard" if self._is_authenticated() else "/login"
            self.send_response(302)
            self.send_header("Location", target)
            self.end_headers()
            return

        if self.path == "/login":
            html = (
                b"<html><head><title>Login</title></head><body>"
                b'<form method="POST" action="/login">'
                b'<input id="username" name="username" type="text" />'
                b'<input id="password" name="password" type="password" />'
                b'<button id="login-btn" type="submit">Login</button>'
                b"</form></body></html>"
            )
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(html)
            return

        if self.path == "/dashboard":
            if not self._is_authenticated():
                self.send_response(302)
                self.send_header("Location", "/login")
                self.end_headers()
                return
            html = (
                b"<html><head><title>Dashboard</title></head><body>"
                b'<h1 id="welcome">Welcome Authenticated User</h1>'
                b'<input id="searchInput" name="q" type="text" placeholder="Search" />'
                b"</body></html>"
            )
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(html)
            return

        self.send_response(404)
        self.end_headers()

    def do_POST(self) -> None:
        if self.path == "/login":
            length = int(self.headers.get("Content-Length", "0"))
            _ = self.rfile.read(length)
            self.send_response(302)
            self.send_header("Set-Cookie", "session=auth-ok; Path=/")
            self.send_header("Location", "/dashboard")
            self.end_headers()
            return
        self.send_response(404)
        self.end_headers()


@pytest.fixture()
def auth_server_url() -> Iterator[str]:
    server = ThreadingHTTPServer(("127.0.0.1", 0), _AuthAppHandler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        server.shutdown()
        server.server_close()


def test_login_saves_storage_state_and_reuses_session_in_generated_tests(
    auth_server_url: str, tmp_path: Path
) -> None:
    """Crawler saves storage_state and final URL; generated conftest loads it for tests."""
    storage_state_file = tmp_path / "storage_state_run1.json"
    mapper = SiteMapper(
        start_url=f"{auth_server_url}/",
        max_depth=2,
        max_pages=3,
        login_info={
            "url": f"{auth_server_url}/login",
            "username": "alice",
            "password": "secret",  # pragma: allowlist secret
        },
        storage_state_path=storage_state_file,
    )

    urls = asyncio.run(mapper.crawl())

    assert storage_state_file.exists()
    state_data = json.loads(storage_state_file.read_text(encoding="utf-8"))
    cookie_names = [c["name"] for c in state_data.get("cookies", [])]
    assert "session" in cookie_names

    assert mapper.post_login_url == f"{auth_server_url}/dashboard"
    assert f"{auth_server_url}/dashboard" in urls
    assert f"{auth_server_url}/dashboard" in mapper.page_map

    tests_dir = tmp_path / "generated_tests"
    screenshots_dir = tmp_path / "screenshots"
    traces_dir = tmp_path / "traces"
    reports_dir = tmp_path / "reports"

    test_cases = [
        {
            "id": "TC001",
            "name": "authenticated_dashboard",
            "description": "Verify generated test reuses saved login session.",
            "actions": [
                {
                    "type": "navigate",
                    "xpath": "",
                    "value": f"{auth_server_url}/dashboard",
                    "label": "Open dashboard",
                }
            ],
            "assertions": [
                {
                    "type": "element_visible",
                    "value": "//*[@id='welcome']",
                    "description": "Welcome banner visible only when authenticated",
                }
            ],
        }
    ]

    gen = PlaywrightGenerator(
        test_cases=test_cases,
        output_file_name="test_generated_suite.py",
        run_id="run_4b",
        output_dir=tests_dir,
        screenshots_dir=screenshots_dir,
        traces_dir=traces_dir,
        storage_state_path=storage_state_file,
    )
    suite_path = gen.generate_code()

    runner = TestRunner(
        test_file_path=suite_path,
        parallel=False,
        run_id="run_4b",
        reports_dir=reports_dir,
        screenshots_dir=screenshots_dir,
    )
    results = runner.run_tests()

    assert len(results) == 1
    assert results[0]["status"] == "Pass", f"Unexpected failure: {results[0]['error']}"
