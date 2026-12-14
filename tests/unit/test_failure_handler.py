from __future__ import annotations

from pathlib import Path

from automation.playwright_generator import PlaywrightGenerator
from automation.test_runner import TestRunner


def test_generated_tests_have_no_try_except_or_undefined_tc_id(tmp_path: Path) -> None:
    """Generated suites must rely on conftest hooks rather than inline try/except."""
    tests_dir = tmp_path / "tests"
    screenshots_dir = tmp_path / "screenshots"
    traces_dir = tmp_path / "traces"

    test_cases = [
        {
            "id": "TC001",
            "name": "sample_case",
            "description": "Verify no try/except wrapper is emitted.",
            "actions": [
                {
                    "type": "navigate",
                    "xpath": "",
                    "value": "https://example.com",
                    "label": "Open page",
                }
            ],
            "assertions": [
                {
                    "type": "element_visible",
                    "value": "//h1",
                    "description": "Heading visible",
                }
            ],
        }
    ]

    gen = PlaywrightGenerator(
        test_cases=test_cases,
        output_file_name="test_generated_suite.py",
        run_id="run_unit_1",
        output_dir=tests_dir,
        screenshots_dir=screenshots_dir,
        traces_dir=traces_dir,
    )
    suite_path = Path(gen.generate_code())
    code = suite_path.read_text(encoding="utf-8")
    conftest_code = (tests_dir / "conftest.py").read_text(encoding="utf-8")

    assert "try:" not in code
    assert "except Exception" not in code
    assert "TEST_ERROR:{tc_id}" not in code
    assert "pytest_runtest_makereport" in conftest_code


def test_failure_hook_captures_screenshot_error_text_and_trace(tmp_path: Path) -> None:
    """Failing Playwright test must report its real error and write run-scoped evidence."""
    tests_dir = tmp_path / "generated_tests"
    screenshots_dir = tmp_path / "screenshots"
    traces_dir = tmp_path / "traces"
    reports_dir = tmp_path / "reports"

    html_file = tmp_path / "fixture.html"
    html_file.write_text("<html><body><h1>Hello Fixture</h1></body></html>", encoding="utf-8")

    run_id = "run_4a_verify"
    test_cases = [
        {
            "id": "TC007",
            "name": "missing_element_failure",
            "description": "Intentionally fail on missing element to verify real error capture.",
            "actions": [
                {
                    "type": "navigate",
                    "xpath": "",
                    "value": html_file.as_uri(),
                    "label": "Open local fixture",
                }
            ],
            "assertions": [
                {
                    "type": "element_visible",
                    "value": "//*[@id='does-not-exist']",
                    "description": "Missing element check",
                }
            ],
        }
    ]

    gen = PlaywrightGenerator(
        test_cases=test_cases,
        output_file_name="test_generated_suite.py",
        run_id=run_id,
        output_dir=tests_dir,
        screenshots_dir=screenshots_dir,
        traces_dir=traces_dir,
    )
    suite_path = gen.generate_code()

    runner = TestRunner(
        test_file_path=suite_path,
        parallel=False,
        run_id=run_id,
        reports_dir=reports_dir,
        screenshots_dir=screenshots_dir,
    )
    results = runner.run_tests()

    assert len(results) == 1
    result = results[0]
    assert result["id"] == "TC007"
    assert result["status"] == "Fail"
    assert result["error"] is not None
    assert "NameError" not in result["error"]
    assert "does-not-exist" in result["error"] or "to_be_visible" in result["error"]

    screenshot_file = screenshots_dir / f"{run_id}_TC007.png"
    error_file = screenshots_dir / f"{run_id}_TC007_error.txt"
    trace_file = traces_dir / f"{run_id}_TC007_trace.zip"

    assert screenshot_file.exists() and screenshot_file.stat().st_size > 0
    assert error_file.exists() and "NameError" not in error_file.read_text(encoding="utf-8")
    assert trace_file.exists() and trace_file.stat().st_size > 0
