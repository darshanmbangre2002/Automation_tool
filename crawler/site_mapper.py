from __future__ import annotations

import logging
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlparse

from playwright.async_api import Error as PlaywrightError
from playwright.async_api import async_playwright

from config.settings import OUTPUT_DIR
from crawler.dom_extractor import DOMExtractor

logger = logging.getLogger("SiteMapper")


class SiteMapper:
    """Crawls a target domain using Playwright while preserving authenticated session state."""

    def __init__(
        self,
        start_url: str,
        max_depth: int = 2,
        max_pages: int = 10,
        login_info: dict[str, str] | None = None,
        storage_state_path: Path | str | None = None,
    ) -> None:
        self.start_url = start_url
        self.max_depth = max_depth
        self.max_pages = max_pages
        self.login_info = login_info
        self.storage_state_path = (
            Path(storage_state_path)
            if storage_state_path
            else Path(OUTPUT_DIR) / "storage_state.json"
        )
        self.post_login_url: str | None = None
        self.visited: set[str] = set()
        self.domain = urlparse(start_url).netloc
        self.discovered_urls: list[str] = []
        self.page_map: dict[str, dict[str, Any]] = {}

    def _is_same_domain(self, url: str) -> bool:
        return urlparse(url).netloc == self.domain

    async def crawl(self) -> list[str]:
        async with async_playwright() as p:
            browser = await p.chromium.launch(headless=True)
            context = await browser.new_context(
                viewport={"width": 1280, "height": 720},
                ignore_https_errors=True,
            )
            page = await context.new_page()

            # Handle Login if configured and save storage_state for generated tests
            if self.login_info and self.login_info.get("url"):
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
                    self.post_login_url = page.url
                    self.storage_state_path.parent.mkdir(parents=True, exist_ok=True)
                    await context.storage_state(path=str(self.storage_state_path))
                    logger.info(
                        "Login completed (final URL: %s). Saved storage_state to %s",
                        self.post_login_url,
                        self.storage_state_path,
                    )
                except (PlaywrightError, OSError, KeyError) as exc:
                    logger.error("Login failed: %s. Crawling anyway...", exc)

            # BFS Queue: tuples of (url, current_depth)
            queue: list[tuple[str, int]] = [(self.start_url, 0)]
            self.visited.add(self.start_url)

            while queue and len(self.discovered_urls) < self.max_pages:
                current_url, depth = queue.pop(0)
                logger.info("Crawling: %s at depth %s", current_url, depth)

                try:
                    await page.goto(
                        current_url, wait_until="domcontentloaded", timeout=10000
                    )
                    try:
                        await page.wait_for_load_state("networkidle", timeout=2000)
                    except PlaywrightError:
                        pass

                    final_url = page.url.split("#")[0]
                    self.visited.add(final_url)
                    if final_url not in self.discovered_urls:
                        self.discovered_urls.append(final_url)

                    extractor = DOMExtractor(page)
                    page_data = await extractor.extract_page_data()

                    parsed = urlparse(final_url)
                    path = parsed.path.strip("/")
                    page_key = page_data.get("title", "").strip() or path or "Home"

                    self.page_map[final_url] = {
                        "page_name": page_key,
                        "url": final_url,
                        "requested_url": current_url,
                        "elements": page_data.get("elements", []),
                    }

                    # Depth limits link-following only; every visited page above is analyzed.
                    if depth < self.max_depth:
                        hrefs = await page.eval_on_selector_all(
                            "a", "elements => elements.map(el => el.href)"
                        )

                        for href in hrefs:
                            full_url = urljoin(final_url, href).split("#")[0]
                            if (
                                self._is_same_domain(full_url)
                                and full_url not in self.visited
                                and len(self.visited) < self.max_pages
                            ):
                                self.visited.add(full_url)
                                queue.append((full_url, depth + 1))
                except (PlaywrightError, ValueError) as exc:
                    logger.warning("Failed to crawl %s: %s", current_url, exc)
                    if current_url not in self.discovered_urls:
                        self.discovered_urls.append(current_url)

            await browser.close()
            return self.discovered_urls
