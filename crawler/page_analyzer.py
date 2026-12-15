from __future__ import annotations

import logging
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from playwright.async_api import Error as PlaywrightError
from playwright.async_api import async_playwright

from autotestai.crawler import normalize_url
from crawler.dom_extractor import DOMExtractor

logger = logging.getLogger("PageAnalyzer")


class PageAnalyzer:
    """Visits URLs (reusing saved storage_state when available) and extracts DOM schemas."""

    def __init__(
        self,
        urls: list[str],
        login_info: dict[str, str] | None = None,
        precomputed_page_map: dict[str, dict[str, Any]] | None = None,
        storage_state_path: Path | str | None = None,
    ) -> None:
        self.urls = urls
        self.login_info = login_info
        self.page_map: dict[str, dict[str, Any]] = precomputed_page_map or {}
        self.storage_state_path = (
            Path(storage_state_path) if storage_state_path else None
        )

    async def analyze(self) -> dict[str, dict[str, Any]]:
        """Extract element schemas for URLs not already cached during crawl."""
        missing_urls = [
            url
            for url in self.urls
            if url not in self.page_map and normalize_url(url) not in self.page_map
        ]
        if not missing_urls and self.page_map:
            logger.info("Using precomputed page map cached during crawler BFS phase.")
            return self.page_map

        async with async_playwright() as p:
            browser = await p.chromium.launch(headless=True)
            context_kwargs: dict[str, Any] = {
                "viewport": {"width": 1280, "height": 720},
                "ignore_https_errors": True,
            }
            has_storage_state = (
                self.storage_state_path is not None
                and self.storage_state_path.exists()
            )
            if has_storage_state:
                context_kwargs["storage_state"] = str(self.storage_state_path)

            context = await browser.new_context(**context_kwargs)
            page = await context.new_page()

            if not has_storage_state and self.login_info and self.login_info.get("url"):
                try:
                    logger.info("Logging in at %s...", self.login_info["url"])
                    await page.goto(
                        self.login_info["url"], wait_until="networkidle", timeout=15000
                    )

                    user_sel = (
                        self.login_info.get("user_selector")
                        or "input[type='text'], input[type='email'], input[name='username']"
                    )
                    pass_sel = (
                        self.login_info.get("pass_selector")
                        or "input[type='password'], input[name='password']"
                    )
                    submit_sel = (
                        self.login_info.get("submit_selector")
                        or "button[type='submit'], input[type='submit']"
                    )

                    await page.fill(user_sel, self.login_info["username"])
                    await page.fill(pass_sel, self.login_info["password"])
                    await page.click(submit_sel)

                    await page.wait_for_load_state("networkidle", timeout=10000)
                    logger.info("Successfully completed login sequence before analysis.")
                except (PlaywrightError, KeyError) as exc:
                    logger.error(
                        "Login sequence failed during page analysis: %s.", exc
                    )

            for url in missing_urls:
                logger.info("Analyzing DOM structure of: %s", url)
                try:
                    await page.goto(url, wait_until="domcontentloaded", timeout=10000)
                    try:
                        await page.wait_for_load_state("networkidle", timeout=2000)
                    except PlaywrightError:
                        pass

                    final_url = page.url.split("#")[0]
                    extractor = DOMExtractor(page)
                    page_data = await extractor.extract_page_data()

                    parsed = urlparse(final_url)
                    path = parsed.path.strip("/")
                    page_key = page_data.get("title", "").strip() or path or "Home"

                    self.page_map[final_url] = {
                        "page_name": page_key,
                        "url": final_url,
                        "requested_url": url,
                        "elements": page_data.get("elements", []),
                    }
                except (PlaywrightError, ValueError) as exc:
                    logger.warning("Error analyzing URL %s: %s", url, exc)

            await browser.close()
            return self.page_map
