from __future__ import annotations

import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from ai_engine.testcase_generator import TestCaseGenerator
from automation.playwright_generator import PlaywrightGenerator
from automation.test_runner import TestRunner


class _OracleServerHandler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args: object) -> None:
        return

    def do_GET(self) -> None:
        if self.path == "/valid-inline":
            html = (
                b"<html><body><form>"
                b'<div class="form-group">'
                b'<label for="email">Email</label>'
                b'<input id="email" name="email" type="text" />'
                b'<span class="invalid-feedback" style="display:block">Invalid email address</span>'
                b"</div></form></body></html>"
            )
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(html)
            return

        if self.path == "/missing-inline":
            html = (
                b"<html><body><form>"
                b'<div class="form-group">'
                b'<label for="email">Email</label>'
                b'<input id="email" name="email" type="text" />'
                b"</div></form></body></html>"
            )
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(html)
            return

        if self.path == "/server-error":
            self.send_response(500)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(b"<html><body>Internal Server Error</body></html>")
            return

        if self.path == "/console-error":
            html = (
                b"<html><body><h1>Broken JS</h1>"
                b'<script>console.error("fatal ui error");</script>'
                b"</body></html>"
            )
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(html)
            return

        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write(b"<html><body><h1>Clean Page</h1></body></html>")


@pytest.fixture()
def oracle_server_url() -> Iterator[str]:
    server = ThreadingHTTPServer(("127.0.0.1", 0), _OracleServerHandler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        server.shutdown()
        server.server_close()


def test_rules_generator_emits_no_vacuous_assertions() -> None:
    """Rules engine must never emit empty url_contains or loose body text matches."""
    page_map = {
        "https://example.com/signup": {
            "page_name": "Signup",
            "url": "https://example.com/signup",
            "elements": [
                {
                    "tagName": "input",
                    "type": "email",
                    "id": "email",
                    "name": "email",
                    "labelText": "Email",
                    "xpath": '//*[@id="email"]',
                    "value": "",
                    "options": [],
                    "required": True,
                    "placeholder": "Email",
                },
                {
                    "tagName": "button",
                    "type": "button",
                    "id": "submit",
                    "name": "",
                    "labelText": "Submit",
                    "xpath": '//*[@id="submit"]',
                    "value": "",
                    "options": [],
                    "required": False,
                    "placeholder": "",
                },
            ],
        }
    }

    cases = TestCaseGenerator(page_map=page_map, provider="rules").generate_tests()
    assert len(cases) >= 3

    for tc in cases:
        for assertion in tc["assertions"]:
            if assertion["type"] == "url_contains":
                assert assertion["value"].strip() != ""
            assert assertion["type"] != "text_visible"

    assertion_types = {
        a["type"] for tc in cases for a in tc["assertions"]
    }
    assert "inline_validation" in assertion_types
    assert "no_5xx" in assertion_types
    assert "no_console_errors" in assertion_types


def test_three_oracles_pass_and_fail_accurately(
    oracle_server_url: str, tmp_path: Path
) -> None:
    """Verify inline_validation, no_5xx, and no_console_errors catch real failures."""
    tests_dir = tmp_path / "generated_tests"
    screenshots_dir = tmp_path / "screenshots"
    traces_dir = tmp_path / "traces"
    reports_dir = tmp_path / "reports"

    test_cases = [
        {
            "id": "TC001",
            "name": "inline_validation_passes",
            "description": "Inline validation visible near email field.",
            "actions": [
                {
                    "type": "navigate",
                    "xpath": "",
                    "value": f"{oracle_server_url}/valid-inline",
                    "label": "Open valid inline page",
                }
            ],
            "assertions": [
                {
                    "type": "inline_validation",
                    "value": "//*[@id='email']",
                    "description": "Inline validation visible",
                },
                {"type": "no_5xx", "value": "", "description": "No 5xx"},
                {"type": "no_console_errors", "value": "", "description": "No console errors"},
            ],
        },
        {
            "id": "TC002",
            "name": "inline_validation_fails_when_missing",
            "description": "Missing inline validation must fail instead of matching label.",
            "actions": [
                {
                    "type": "navigate",
                    "xpath": "",
                    "value": f"{oracle_server_url}/missing-inline",
                    "label": "Open broken form",
                }
            ],
            "assertions": [
                {
                    "type": "inline_validation",
                    "value": "//*[@id='email']",
                    "description": "Inline validation expected",
                }
            ],
        },
        {
            "id": "TC003",
            "name": "http_500_fails_no_5xx_oracle",
            "description": "HTTP 500 response must fail no_5xx oracle.",
            "actions": [
                {
                    "type": "navigate",
                    "xpath": "",
                    "value": f"{oracle_server_url}/server-error",
                    "label": "Open 500 page",
                }
            ],
            "assertions": [{"type": "no_5xx", "value": "", "description": "No 5xx"}],
        },
        {
            "id": "TC004",
            "name": "console_error_fails_oracle",
            "description": "Console error must fail no_console_errors oracle.",
            "actions": [
                {
                    "type": "navigate",
                    "xpath": "",
                    "value": f"{oracle_server_url}/console-error",
                    "label": "Open console error page",
                }
            ],
            "assertions": [
                {
                    "type": "no_console_errors",
                    "value": "",
                    "description": "No console errors",
                }
            ],
        },
    ]

    gen = PlaywrightGenerator(
        test_cases=test_cases,
        output_file_name="test_generated_suite.py",
        run_id="run_4d",
        output_dir=tests_dir,
        screenshots_dir=screenshots_dir,
        traces_dir=traces_dir,
    )
    suite_path = gen.generate_code()

    runner = TestRunner(
        test_file_path=suite_path,
        parallel=False,
        run_id="run_4d",
        reports_dir=reports_dir,
        screenshots_dir=screenshots_dir,
    )
    results = runner.run_tests()
    by_id = {r["id"]: r for r in results}

    assert by_id["TC001"]["status"] == "Pass"
    assert by_id["TC002"]["status"] == "Fail"
    assert "No inline validation message" in (by_id["TC002"]["error"] or "")
    assert by_id["TC003"]["status"] == "Fail"
    assert "HTTP 5xx" in (by_id["TC003"]["error"] or "")
    assert by_id["TC004"]["status"] == "Fail"
    assert "Console errors" in (by_id["TC004"]["error"] or "")
