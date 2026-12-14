from __future__ import annotations

import asyncio
from pathlib import Path

from ai_engine.testcase_generator import TestCaseGenerator
from automation.playwright_generator import PlaywrightGenerator
from automation.test_runner import TestRunner
from config.safety import find_destructive_match
from crawler.site_mapper import SiteMapper


def test_destructive_keyword_matching_covers_all_required_controls() -> None:
    """Safe mode matches destructive terms in text/attributes without false positives."""
    for phrase in (
        "Delete",
        "Remove Item",
        "Logout",
        "Sign Out",
        "Pay Now",
        "Purchase",
        "Confirm Order",
        "btn-delete-user",
        "action_sign_out",
        "confirm_order_btn",
    ):
        assert find_destructive_match(phrase) is not None, f"Should match: {phrase}"

    for safe_phrase in ("Save Profile", "Display Name", "Payload Format", "Submit"):
        assert find_destructive_match(safe_phrase) is None, f"Should allow: {safe_phrase}"


def test_safe_mode_blocks_destructive_clicks_and_lists_skipped_with_reason(
    tmp_path: Path,
) -> None:
    """Destructive controls are never clicked and appear as Skipped with reason in results."""
    html_file = tmp_path / "danger.html"
    html_file.write_text(
        """<!DOCTYPE html>
<html>
<head><title>Danger Zone</title></head>
<body>
  <input id="item_name" name="item_name" type="text" />
  <button id="delete-account-btn" type="button" onclick="window.__dangerClicked = true;">Delete Account</button>
  <button id="logout-btn" type="button" aria-label="Sign Out" onclick="window.__dangerClicked = true;">Exit</button>
  <button id="purchase-btn" data-action="confirm-order" type="button">Confirm Order</button>
  <button id="save-btn" type="button">Save Changes</button>
</body>
</html>
""",
        encoding="utf-8",
    )

    mapper = SiteMapper(start_url=html_file.as_uri(), max_depth=0, max_pages=1)
    asyncio.run(mapper.crawl())

    test_cases = TestCaseGenerator(
        page_map=mapper.page_map, provider="rules", safe_mode=True
    ).generate_tests()

    # Also test PlaywrightGenerator guard directly against a forced destructive click
    test_cases.append(
        {
            "id": "TC099",
            "name": "forced_pay_click",
            "page_url": html_file.as_uri(),
            "description": "Direct pay click must be blocked by generator safe mode.",
            "actions": [
                {
                    "type": "navigate",
                    "xpath": "",
                    "value": html_file.as_uri(),
                    "label": "Navigate",
                },
                {
                    "type": "click",
                    "xpath": '//*[@id="purchase-btn"]',
                    "value": "",
                    "label": "Click Pay Now",
                },
            ],
            "assertions": [],
        }
    )

    tests_dir = tmp_path / "generated_tests"
    screenshots_dir = tmp_path / "screenshots"
    traces_dir = tmp_path / "traces"
    reports_dir = tmp_path / "reports"

    gen = PlaywrightGenerator(
        test_cases=test_cases,
        output_file_name="test_generated_suite.py",
        run_id="run_4f",
        output_dir=tests_dir,
        screenshots_dir=screenshots_dir,
        traces_dir=traces_dir,
        safe_mode=True,
    )
    suite_path = Path(gen.generate_code())
    code = suite_path.read_text(encoding="utf-8")

    assert "delete-account-btn" not in code
    assert "logout-btn" not in code
    assert "purchase-btn" not in code
    assert 'page.locator("//*[@id=\\"save-btn\\"]").first.click()' in code

    runner = TestRunner(
        test_file_path=suite_path,
        parallel=False,
        run_id="run_4f",
        reports_dir=reports_dir,
        screenshots_dir=screenshots_dir,
    )
    results = runner.run_tests()

    skipped = [r for r in results if r["status"] == "Skipped"]
    passed = [r for r in results if r["status"] == "Pass"]

    assert len(passed) >= 1
    assert len(skipped) == 4
    for item in skipped:
        assert item["reason"]
        assert "Safe mode" in item["reason"]
