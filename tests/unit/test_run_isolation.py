from __future__ import annotations

from pathlib import Path

from automation.playwright_generator import PlaywrightGenerator
from automation.test_runner import TestRunner
from config.settings import RUNS_DIR, create_run_paths
from reports.excel_report import ExcelReportGenerator
from reports.pdf_report import PDFReportGenerator


def test_default_runs_dir_is_under_output_runs() -> None:
    """create_run_paths defaults to output/runs/<run_id>/."""
    paths = create_run_paths("run_abc123")
    assert paths.run_dir == RUNS_DIR / "run_abc123"
    assert paths.tests_dir == RUNS_DIR / "run_abc123" / "tests"
    assert paths.screenshots_dir == RUNS_DIR / "run_abc123" / "screenshots"
    assert paths.reports_dir == RUNS_DIR / "run_abc123" / "reports"


def test_sequential_runs_do_not_overwrite_each_other(tmp_path: Path) -> None:
    """Two runs with distinct run IDs write isolated tests, screenshots, and reports."""
    html_file = tmp_path / "page.html"
    html_file.write_text("<html><body><h1>Isolated Run</h1></body></html>", encoding="utf-8")

    runs_root = tmp_path / "runs"
    run_a = create_run_paths("run_alpha", runs_dir=runs_root)
    run_b = create_run_paths("run_beta", runs_dir=runs_root)
    run_a.ensure_dirs()
    run_b.ensure_dirs()

    for run_paths, should_fail in ((run_a, True), (run_b, False)):
        assertion = (
            {
                "type": "element_visible",
                "value": "//*[@id='missing']",
                "description": "Intentional failure",
            }
            if should_fail
            else {
                "type": "element_visible",
                "value": "//h1",
                "description": "Heading present",
            }
        )
        test_cases = [
            {
                "id": "TC001",
                "name": "run_isolation_check",
                "description": "Verify run output isolation.",
                "actions": [
                    {
                        "type": "navigate",
                        "xpath": "",
                        "value": html_file.as_uri(),
                        "label": "Navigate",
                    }
                ],
                "assertions": [assertion],
            }
        ]
        gen = PlaywrightGenerator(
            test_cases=test_cases,
            output_file_name="test_generated_suite.py",
            run_id=run_paths.run_id,
            output_dir=run_paths.tests_dir,
            screenshots_dir=run_paths.screenshots_dir,
            traces_dir=run_paths.traces_dir,
        )
        suite_path = gen.generate_code()
        results = TestRunner(
            test_file_path=suite_path,
            parallel=False,
            run_id=run_paths.run_id,
            reports_dir=run_paths.reports_dir,
            screenshots_dir=run_paths.screenshots_dir,
        ).run_tests()

        ExcelReportGenerator(
            results=results,
            target_url=html_file.as_uri(),
            reports_dir=run_paths.reports_dir,
        ).generate()
        PDFReportGenerator(
            results=results,
            target_url=html_file.as_uri(),
            reports_dir=run_paths.reports_dir,
            screenshots_dir=run_paths.screenshots_dir,
        ).generate()

    # Run A artifacts remain intact after Run B finishes
    assert (run_a.tests_dir / "test_generated_suite.py").exists()
    assert (run_a.screenshots_dir / "run_alpha_TC001.png").exists()
    assert (run_a.reports_dir / "report.xml").exists()
    assert (run_a.reports_dir / "ExecutionReport.xlsx").exists()
    assert (run_a.reports_dir / "ExecutionReport.pdf").exists()

    # Run B artifacts live in their own run folder
    assert (run_b.tests_dir / "test_generated_suite.py").exists()
    assert not (run_b.screenshots_dir / "run_beta_TC001.png").exists()
    assert (run_b.reports_dir / "report.xml").exists()
    assert (run_b.reports_dir / "ExecutionReport.xlsx").exists()
    assert (run_b.reports_dir / "ExecutionReport.pdf").exists()
