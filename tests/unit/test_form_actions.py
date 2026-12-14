from __future__ import annotations

from pathlib import Path

from ai_engine.testcase_generator import TestCaseGenerator
from automation.playwright_generator import PlaywrightGenerator
from automation.test_runner import TestRunner


def test_generator_emits_and_executes_radio_checkbox_and_select(tmp_path: Path) -> None:
    """Generator must emit working Playwright calls for radio, checkbox, and select."""
    html_file = tmp_path / "controls.html"
    html_file.write_text(
        """<!DOCTYPE html>
<html>
<body>
  <form>
    <input type="checkbox" id="agree" name="agree" />
    <input type="checkbox" id="prechecked" name="prechecked" checked />
    <input type="radio" id="plan_pro" name="plan" value="pro" />
    <select id="role" name="role">
      <option value="">Choose...</option>
      <option value="qa">QA Engineer</option>
    </select>
    <div id="state-out"></div>
  </form>
  <script>
    function sync() {
      const a = document.getElementById('agree').checked;
      const p = document.getElementById('prechecked').checked;
      const r = document.getElementById('plan_pro').checked;
      const s = document.getElementById('role').value;
      document.getElementById('state-out').textContent = `${a}|${p}|${r}|${s}`;
    }
    document.querySelectorAll('input,select').forEach(el => el.addEventListener('change', sync));
    sync();
  </script>
</body>
</html>
""",
        encoding="utf-8",
    )

    page_map = {
        html_file.as_uri(): {
            "page_name": "Controls",
            "url": html_file.as_uri(),
            "elements": [
                {
                    "tagName": "input",
                    "type": "checkbox",
                    "id": "agree",
                    "name": "agree",
                    "labelText": "Agree",
                    "xpath": '//*[@id="agree"]',
                    "value": "on",
                    "options": [],
                    "required": False,
                    "placeholder": "",
                },
                {
                    "tagName": "input",
                    "type": "radio",
                    "id": "plan_pro",
                    "name": "plan",
                    "labelText": "Pro Plan",
                    "xpath": '//*[@id="plan_pro"]',
                    "value": "pro",
                    "options": [],
                    "required": False,
                    "placeholder": "",
                },
                {
                    "tagName": "select",
                    "type": "select",
                    "id": "role",
                    "name": "role",
                    "labelText": "Role",
                    "xpath": '//*[@id="role"]',
                    "value": "",
                    "options": [
                        {"text": "Choose...", "value": ""},
                        {"text": "QA Engineer", "value": "qa"},
                    ],
                    "required": False,
                    "placeholder": "",
                },
            ],
        }
    }

    cases = TestCaseGenerator(page_map=page_map, provider="rules").generate_tests()
    happy = cases[0]
    happy["actions"].append(
        {
            "type": "checkbox",
            "xpath": '//*[@id="prechecked"]',
            "value": "uncheck",
            "label": "Uncheck prechecked",
        }
    )
    happy["assertions"].append(
        {
            "type": "element_visible",
            "value": "//*[@id='state-out' and text()='true|false|true|qa']",
            "description": "All radio, checkbox, and select values applied in DOM",
        }
    )

    tests_dir = tmp_path / "generated_tests"
    screenshots_dir = tmp_path / "screenshots"
    traces_dir = tmp_path / "traces"
    reports_dir = tmp_path / "reports"

    gen = PlaywrightGenerator(
        test_cases=[happy],
        output_file_name="test_generated_suite.py",
        run_id="run_4e",
        output_dir=tests_dir,
        screenshots_dir=screenshots_dir,
        traces_dir=traces_dir,
    )
    suite_path = Path(gen.generate_code())
    code = suite_path.read_text(encoding="utf-8")

    assert '.check()' in code
    assert '.uncheck()' in code
    assert '.select_option("qa")' in code

    runner = TestRunner(
        test_file_path=suite_path,
        parallel=False,
        run_id="run_4e",
        reports_dir=reports_dir,
        screenshots_dir=screenshots_dir,
    )
    results = runner.run_tests()

    assert len(results) == 1
    assert results[0]["status"] == "Pass", f"Unexpected error: {results[0]['error']}"
