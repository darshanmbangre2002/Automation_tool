from __future__ import annotations

import logging
from typing import Any

from playwright.async_api import Error as PlaywrightError
from playwright.async_api import Page

from autotestai.locators import extract_elements_from_target

logger = logging.getLogger("DOMExtractor")


class DOMExtractor:
    """Thin adapter delegating DOM and ranked-locator extraction to autotestai.locators."""

    def __init__(self, page: Page) -> None:
        self.page = page

    async def extract_page_data(self) -> dict[str, Any]:
        """Extract elements with ranked multi-candidate locators and fingerprints."""
        try:
            return await extract_elements_from_target(self.page, check_uniqueness=True)
        except PlaywrightError as exc:
            logger.error("Error during DOM extraction: %s", exc)
            return {"title": "Error", "url": self.page.url, "elements": []}
