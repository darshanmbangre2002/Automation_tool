from __future__ import annotations

from pathlib import Path

from automation.playwright_generator import PlaywrightGenerator
from automation.test_runner import TestRunner


def test_generated_tests_use_auto_wait_without_fixed_sleeps(tmp_path: Path) -> None:
    """Generated suites must not emit wait_for_timeout and must auto-wait for async UI."""
    html_file = tmp_path / "delayed.html"
    html_file.write_text(
        """<!DOCTYPE html>
<html>
<body>
  <div id="mount">Loading...</div>
  <script>
    setTimeout(() => {
      document.getElementById('mount').innerHTML = `
        <input id="async_input" type="text" />
        <button id="async_btn" type="button" onclick="document.getElementById('done').style.display='block'">Apply</button>
        <div id="done" style="display:none">Applied</div>
      `;
    }, 250);
  </script>
</body>
</html>
""",
        encoding="utf-8",
    )

    test_cases = [
        {
            "id": "TC001",
            "name": "async_dom_auto_wait",
            "description": "Playwright auto-wait handles delayed elements without fixed sleeps.",
            "actions": [
                {
                    "type": "navigate",
                    "xpath": "",
                    "value": html_file.as_uri(),
                    "label": "Navigate",
                },
                {
                    "type": "fill",
                    "xpath": '//*[@id="async_input"]',
                    "value": "hello",
                    "label": "Fill delayed input",
                },
                {
                    "type": "click",
                    "xpath": '//*[@id="async_btn"]',
                    "value": "",
                    "label": "Click delayed button",
                },
            ],
            "assertions": [
                {
                    "type": "element_visible",
                    "value": '//*[@id="done"]',
                    "description": "Done banner becomes visible",
                }
            ],
        }
    ]

    tests_dir = tmp_path / "generated_tests"
    screenshots_dir = tmp_path / "screenshots"
    traces_dir = tmp_path / "traces"
    reports_dir = tmp_path / "reports"

    gen = PlaywrightGenerator(
        test_cases=test_cases,
        output_file_name="test_generated_suite.py",
        run_id="run_4g",
        output_dir=tests_dir,
        screenshots_dir=screenshots_dir,
        traces_dir=traces_dir,
    )
    suite_path = Path(gen.generate_code())
    code = suite_path.read_text(encoding="utf-8")

    assert "wait_for_timeout" not in code

    runner = TestRunner(
        test_file_path=suite_path,
        parallel=False,
        run_id="run_4g",
        reports_dir=reports_dir,
        screenshots_dir=screenshots_dir,
    )
    results = runner.run_tests()

    assert len(results) == 1
    assert results[0]["status"] == "Pass", f"Unexpected error: {results[0]['error']}"
