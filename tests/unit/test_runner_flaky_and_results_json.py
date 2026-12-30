from __future__ import annotations

import json
from pathlib import Path

from autotestai.reporting import generate_reports, load_results_json
from autotestai.runner import PytestRunner


def test_runner_retries_once_marks_flaky_and_writes_results_json(tmp_path: Path) -> None:
    """Failed tests retry once; passing on retry is classified Flaky and results.json is emitted."""
    run_dir = tmp_path / "runs" / "run_flaky"
    tests_dir = run_dir / "tests"
    reports_dir = run_dir / "reports"
    screenshots_dir = run_dir / "screenshots"
    tests_dir.mkdir(parents=True, exist_ok=True)
    marker = tmp_path / "attempt_1_done.flag"

    suite_file = tests_dir / "test_generated_suite.py"
    suite_file.write_text(
        f"""import pytest
from pathlib import Path

MARKER = Path({repr(str(marker))})


def test_TC00000001_always_passes() -> None:
    assert 1 + 1 == 2


def test_TC00000002_flaky_once() -> None:
    if not MARKER.exists():
        MARKER.write_text("seen", encoding="utf-8")
        raise AssertionError("Transient hiccup on attempt 1")
    assert True


def test_TC00000003_permanent_failure() -> None:
    raise AssertionError("Persistent regression")


@pytest.mark.skip(reason="Safe mode skipped")
def test_TC00000004_skipped_case() -> None:
    pytest.skip("Safe mode skipped")
""",
        encoding="utf-8",
    )

    runner = PytestRunner(
        test_file_path=suite_file,
        parallel=True,
        workers=2,
        run_id="run_flaky",
        reports_dir=reports_dir,
        screenshots_dir=screenshots_dir,
        retry_failed=True,
    )
    results = runner.run_tests()
    by_id = {r["id"]: r for r in results}

    assert by_id["TC00000001"]["status"] == "Pass"
    assert by_id["TC00000001"]["attempts"] == 1

    assert by_id["TC00000002"]["status"] == "Flaky"
    assert by_id["TC00000002"]["attempts"] == 2
    assert by_id["TC00000002"]["error"] is None
    assert "Transient hiccup" in (by_id["TC00000002"]["previous_error"] or "")

    assert by_id["TC00000003"]["status"] == "Fail"
    assert by_id["TC00000003"]["attempts"] == 2
    assert "Persistent regression" in (by_id["TC00000003"]["error"] or "")

    assert by_id["TC00000004"]["status"] == "Skipped"

    results_json_path = run_dir / "results.json"
    assert results_json_path.is_file()
    payload = json.loads(results_json_path.read_text(encoding="utf-8"))
    assert payload["run_id"] == "run_flaky"
    assert payload["total"] == 4
    assert payload["passed"] == 1
    assert payload["flaky"] == 1
    assert payload["failed"] == 1
    assert payload["skipped"] == 1

    loaded = load_results_json(results_json_path)
    generated = generate_reports(
        results=loaded,
        target_url="http://127.0.0.1:8000",
        reports_dir=reports_dir,
        screenshots_dir=screenshots_dir,
    )
    assert generated["excel"].is_file()
    assert generated["pdf"].is_file()
