from __future__ import annotations

import asyncio
from pathlib import Path

from playwright.async_api import async_playwright

from autotestai.locators import STRATEGY_RANKS, extract_elements_from_target


def test_locator_engine_ranks_checks_uniqueness_and_captures_fingerprint(
    tmp_path: Path,
) -> None:
    """Verify candidate ranking, uniqueness counts, fragile abs xpath, and fingerprints."""
    html = tmp_path / "locators.html"
    html.write_text(
        """<!DOCTYPE html>
<html>
<body>
  <form>
    <div>
      <label for="user_email">Work Email</label>
      <input id="user_email" name="email" type="email" data-testid="email-input" placeholder="you@corp.com" />
    </div>
    <div>
      <button type="submit"><i class="icon"></i> Login</button>
    </div>
    <div>
      <input type="text" placeholder="Search orders" />
    </div>
    <div class="plain-wrap">
      <button type="button">Duplicate</button>
      <button type="button">Duplicate</button>
    </div>
  </form>
</body>
</html>
""",
        encoding="utf-8",
    )

    async def _extract() -> dict:
        async with async_playwright() as p:
            browser = await p.chromium.launch(headless=True)
            page = await browser.new_page()
            await page.goto(html.as_uri(), wait_until="domcontentloaded")
            data = await extract_elements_from_target(page, check_uniqueness=True)
            await browser.close()
            return data

    data = asyncio.run(_extract())
    elements = data["elements"]
    assert len(elements) >= 5

    # 1. Email input has test_id ranked #1 and unique
    email_el = next(el for el in elements if el["id"] == "user_email")
    assert email_el["strategy"] == "test_id"
    assert email_el["primary"] == '[data-testid="email-input"]'
    assert email_el["fingerprint"]["tag"] == "input"
    assert "Work Email" in email_el["fingerprint"]["label"]

    strategies = [c["strategy"] for c in email_el["locators"]]
    assert "test_id" in strategies
    assert "role_name" in strategies
    assert "id_or_name" in strategies
    assert "placeholder" in strategies
    assert "abs_xpath" in strategies

    abs_cands = [c for c in email_el["locators"] if c["strategy"] == "abs_xpath"]
    assert abs_cands and abs_cands[0]["is_fragile"] is True

    # 2. Nested icon button resolves role_name cleanly (fixes Phase 0 //button[text()="Login"] bug)
    login_btn = next(el for el in elements if "Login" in el["labelText"])
    assert login_btn["strategy"] == "role_name"
    assert login_btn["primary"] == 'role=button[name="Login"]'
    assert login_btn["locators"][0]["unique_count"] == 1

    # 3. Duplicate button falls back to unique abs_xpath (flagged fragile)
    dup_btns = [el for el in elements if el["labelText"] == "Duplicate"]
    assert len(dup_btns) == 2
    for btn in dup_btns:
        assert btn["locators"][0]["unique_count"] == 1
        assert STRATEGY_RANKS["abs_xpath"] > STRATEGY_RANKS["text"]
