from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from autotestai.codegen import JinjaPlaywrightGenerator
from autotestai.ir import (
    ExpectedResult,
    IRStep,
    LocatorCandidate,
    TargetLocator,
    TestCaseIR,
    TestSuiteIR,
)

GOLDEN_DIR = Path(__file__).resolve().parent / "golden"


def _sample_ir_suite() -> TestSuiteIR:
    return TestSuiteIR(
        cases=[
            TestCaseIR(
                id="TC00000001",
                title="login_happy",
                page_url="http://127.0.0.1:8000/login",
                description="Sign in and verify dashboard load.",
                steps=[
                    IRStep(
                        action="navigate",
                        target="http://127.0.0.1:8000/login",
                        intent="Open Login Page",
                    ),
                    IRStep(
                        action="fill",
                        target=TargetLocator(
                            primary="label=Email",
                            strategy="label",
                            candidates=[LocatorCandidate(strategy="label", value="label=Email", rank=3)],
                        ),
                        data="qa@example.com",
                        intent="Fill Email",
                    ),
                    IRStep(
                        action="select",
                        target=TargetLocator(
                            primary='[data-testid="role"]',
                            strategy="test_id",
                            candidates=[],
                        ),
                        data="qa",
                        intent="Select Role",
                    ),
                    IRStep(
                        action="check",
                        target=TargetLocator(primary="#agree", strategy="css", candidates=[]),
                        data="check",
                        intent="Check Terms",
                    ),
                    IRStep(
                        action="click",
                        target=TargetLocator(
                            primary='role=button[name="Sign In"]',
                            strategy="role_name",
                            candidates=[],
                        ),
                        intent="Click Sign In",
                    ),
                ],
                expected_results=[
                    ExpectedResult(
                        oracle="url_contains",
                        parameters={"substring": "/dashboard"},
                        description="Redirected to dashboard",
                    ),
                    ExpectedResult(oracle="no_5xx", description="No HTTP 5xx"),
                    ExpectedResult(oracle="no_console_errors", description="No console errors"),
                    ExpectedResult(oracle="no_sql_error", description="No SQL error leak"),
                    ExpectedResult(
                        oracle="no_xss_reflection",
                        parameters={"payload": "<script>alert(1)</script>"},
                        description="No XSS reflection",
                    ),
                ],
                tags=["flow"],
                priority="high",
            ),
            TestCaseIR(
                id="TC00000002",
                title="delete_account",
                page_url="http://127.0.0.1:8000/login",
                description="Skipped destructive case.",
                steps=[],
                expected_results=[],
                tags=["flow"],
                priority="low",
                status="skipped",
                skip_reason="Safe mode skipped destructive control 'Delete Account'",
            ),
        ]
    )


def _normalize_conftest(content: str, run_dir: Path) -> str:
    replacements = {
        repr(str((run_dir / "screenshots").resolve())): "'<SCREENSHOTS_DIR>'",
        repr(str((run_dir / "traces").resolve())): "'<TRACES_DIR>'",
        repr(str((run_dir / "videos").resolve())): "'<VIDEOS_DIR>'",
        repr(str((run_dir / "storage_state.json").resolve())): "'<STORAGE_STATE>'",
    }
    normalized = content
    for needle, token in replacements.items():
        normalized = normalized.replace(needle, token)
    return normalized


def test_codegen_matches_golden_templates(tmp_path: Path) -> None:
    """Jinja2 codegen must match golden suite and conftest templates and emit zero try/except."""
    run_dir = tmp_path / "run_golden"
    gen = JinjaPlaywrightGenerator(
        test_cases=_sample_ir_suite(),
        output_file_name="test_generated_suite.py",
        run_id="run_golden",
        output_dir=run_dir / "tests",
        screenshots_dir=run_dir / "screenshots",
        traces_dir=run_dir / "traces",
        videos_dir=run_dir / "videos",
        storage_state_path=run_dir / "storage_state.json",
    )
    suite_path = Path(gen.generate_code())
    rendered_suite = suite_path.read_text(encoding="utf-8")
    rendered_conftest = _normalize_conftest(
        gen.conftest_path.read_text(encoding="utf-8"), run_dir
    )

    assert "try:" not in rendered_suite
    assert "except Exception" not in rendered_suite

    golden_suite = GOLDEN_DIR / "sample_suite.py.golden"
    golden_conftest = GOLDEN_DIR / "sample_conftest.py.golden"
    assert rendered_suite == golden_suite.read_text(encoding="utf-8")
    assert rendered_conftest == golden_conftest.read_text(encoding="utf-8")


def test_conftest_captures_video_console_and_network_on_failure_only(tmp_path: Path) -> None:
    """Passing tests discard videos; failing tests save video, console.json, and network.json."""
    html_file = tmp_path / "app.html"
    html_file.write_text(
        """<!DOCTYPE html>
<html>
<body>
  <h1 id="ok-title">Ready</h1>
  <script>console.error("simulated console failure");</script>
</body>
</html>""",
        encoding="utf-8",
    )

    run_dir = tmp_path / "run_media"
    run_id = "run_media"
    cases = [
        {
            "id": "TC00000010",
            "name": "pass_case",
            "description": "Passes cleanly and should not retain video.",
            "actions": [
                {"type": "navigate", "xpath": "", "value": html_file.as_uri(), "label": "Open"}
            ],
            "assertions": [
                {"type": "element_visible", "value": "#ok-title", "description": "Title visible"}
            ],
        },
        {
            "id": "TC00000011",
            "name": "fail_case",
            "description": "Fails missing element and should save video + console + network logs.",
            "actions": [
                {"type": "navigate", "xpath": "", "value": html_file.as_uri(), "label": "Open"}
            ],
            "assertions": [
                {
                    "type": "element_visible",
                    "value": "#does-not-exist",
                    "description": "Missing heading",
                }
            ],
        },
    ]

    gen = JinjaPlaywrightGenerator(
        test_cases=cases,
        run_id=run_id,
        output_dir=run_dir / "tests",
        screenshots_dir=run_dir / "screenshots",
        traces_dir=run_dir / "traces",
        videos_dir=run_dir / "videos",
    )
    suite_path = Path(gen.generate_code())

    proc = subprocess.run(
        [sys.executable, "-m", "pytest", str(suite_path)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode != 0

    screenshots_dir = run_dir / "screenshots"
    traces_dir = run_dir / "traces"
    videos_dir = run_dir / "videos"

    assert (screenshots_dir / f"{run_id}_TC00000011.png").is_file()
    assert (screenshots_dir / f"{run_id}_TC00000011_error.txt").is_file()
    assert (traces_dir / f"{run_id}_TC00000011_trace.zip").is_file()
    console_file = traces_dir / f"{run_id}_TC00000011_console.json"
    network_file = traces_dir / f"{run_id}_TC00000011_network.json"
    assert console_file.is_file()
    assert network_file.is_file()

    console_entries = json.loads(console_file.read_text(encoding="utf-8"))
    assert any("simulated console failure" in item.get("text", "") for item in console_entries)
    network_entries = json.loads(network_file.read_text(encoding="utf-8"))
    assert isinstance(network_entries, list)

    fail_videos = list(videos_dir.glob(f"{run_id}_TC00000011*.webm"))
    assert len(fail_videos) == 1
    assert fail_videos[0].stat().st_size > 0
    # Passing test must not leave stray or TC00000010 videos
    assert list(videos_dir.glob("*.webm")) == fail_videos
