from __future__ import annotations

import asyncio
import fnmatch
import hashlib
import logging
import re
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlencode, urljoin, urlparse, urlunparse

from playwright.async_api import Error as PlaywrightError
from playwright.async_api import Page, async_playwright

from autotestai.locators import extract_elements_from_target
from config.safety import find_destructive_match
from config.settings import OUTPUT_DIR

logger = logging.getLogger("autotestai.crawler")

_PAGINATION_RE = re.compile(r"\b(next|prev|previous|page\s*\d+)\b|[?&](page|p)=\d+", re.IGNORECASE)


def normalize_url(raw_url: str) -> str:
    """Normalize URL for consistent deduplication (preserve hash-router #/... paths)."""
    parsed = urlparse(raw_url.strip())
    scheme = parsed.scheme.lower()
    netloc = parsed.netloc.lower()
    path = parsed.path or "/"
    if path != "/" and path.endswith("/"):
        path = path.rstrip("/")
    query_pairs = sorted(parse_qsl(parsed.query, keep_blank_values=True))
    query = urlencode(query_pairs)
    fragment = parsed.fragment if parsed.fragment.startswith(("/", "!")) else ""
    return urlunparse((scheme, netloc, path, "", query, fragment))


def _match_pattern(pattern: str, url: str, path: str) -> bool:
    if pattern.startswith("re:"):
        return re.search(pattern[3:], url) is not None
    if "*" in pattern or "?" in pattern:
        return fnmatch.fnmatch(url, pattern) or fnmatch.fnmatch(path, pattern)
    return pattern in url or pattern in path


def is_url_allowed(
    url: str,
    include_patterns: list[str] | None = None,
    exclude_patterns: list[str] | None = None,
) -> bool:
    """Check whether url satisfies include and exclude pattern filters."""
    path = urlparse(url).path or "/"
    for pat in exclude_patterns or []:
        if pat and _match_pattern(pat, url, path):
            return False
    includes = [p for p in (include_patterns or []) if p]
    if not includes:
        return True
    return any(_match_pattern(pat, url, path) for pat in includes)


def compute_dom_signature(title: str, elements: list[dict[str, Any]]) -> str:
    """Compute a stable hash representing the page's structural interactive DOM."""
    parts = [title.strip().lower()]
    for el in elements:
        parts.append(
            f"{el.get('tagName','')}|{el.get('type','')}|{el.get('role','')}"
            f"|{el.get('name','')}|{el.get('labelText','')}"
        )
    digest = hashlib.sha256("\n".join(parts).encode("utf-8")).hexdigest()
    return digest[:16]


class CrawlerV2:
    """Breadth-first Playwright crawler with SPA, iframe, shadow DOM, and ARIA support."""

    def __init__(
        self,
        start_url: str,
        *,
        max_depth: int = 2,
        max_pages: int = 10,
        delay_ms: int = 0,
        login_info: dict[str, str] | None = None,
        storage_state_path: Path | str | None = None,
        screenshots_dir: Path | str | None = None,
        include_patterns: list[str] | None = None,
        exclude_patterns: list[str] | None = None,
        max_pagination_pages: int = 2,
        safe_mode: bool = True,
        expand_interactive: bool = True,
    ) -> None:
        self.start_url = normalize_url(start_url)
        self.max_depth = max_depth
        self.max_pages = max_pages
        self.delay_ms = delay_ms
        self.login_info = login_info
        self.storage_state_path = (
            Path(storage_state_path)
            if storage_state_path
            else Path(OUTPUT_DIR) / "storage_state.json"
        )
        self.screenshots_dir = Path(screenshots_dir) if screenshots_dir else None
        self.include_patterns = include_patterns or []
        self.exclude_patterns = exclude_patterns or []
        self.max_pagination_pages = max_pagination_pages
        self.safe_mode = safe_mode
        self.expand_interactive = expand_interactive

        self.post_login_url: str | None = None
        self.visited: set[str] = set()
        self.seen_signatures: set[str] = set()
        self.domain = urlparse(self.start_url).netloc
        self.discovered_urls: list[str] = []
        self.page_map: dict[str, dict[str, Any]] = {}

    def _is_same_domain(self, url: str) -> bool:
        parsed = urlparse(url)
        return parsed.scheme in ("http", "https", "file") and parsed.netloc == self.domain

    async def _perform_login(self, page: Page) -> None:
        if not self.login_info or not self.login_info.get("url"):
            return
        try:
            logger.info("Logging in at %s", self.login_info["url"])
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

            self.post_login_url = normalize_url(page.url)
            self.storage_state_path.parent.mkdir(parents=True, exist_ok=True)
            await page.context.storage_state(path=str(self.storage_state_path))
        except (PlaywrightError, OSError, KeyError) as exc:
            logger.error("Login failed: %s. Continuing crawl...", exc)

    async def _install_spa_route_spy(self, page: Page) -> None:
        await page.evaluate(
            """() => {
                if (window.__autotestaiSpaSpy) return;
                window.__autotestaiSpaSpy = true;
                window.__autotestaiRoutes = [];
                const record = () => {
                    window.__autotestaiRoutes.push(window.location.href);
                };
                const origPush = history.pushState.bind(history);
                history.pushState = (...args) => {
                    const ret = origPush(...args);
                    record();
                    return ret;
                };
                const origReplace = history.replaceState.bind(history);
                history.replaceState = (...args) => {
                    const ret = origReplace(...args);
                    record();
                    return ret;
                };
                window.addEventListener('hashchange', record);
                window.addEventListener('popstate', record);
            }"""
        )

    async def _extract_with_frames(self, page: Page) -> dict[str, Any]:
        main_data = await extract_elements_from_target(page, check_uniqueness=True)
        elements = list(main_data.get("elements", []))

        for frame in page.frames:
            if frame == page.main_frame or frame.url in ("", "about:blank"):
                continue
            try:
                frame_data = await extract_elements_from_target(
                    frame, check_uniqueness=False
                )
                for el in frame_data.get("elements", []):
                    el["frameUrl"] = frame.url
                    elements.append(el)
            except PlaywrightError:
                continue

        return {
            "title": main_data.get("title", ""),
            "url": main_data.get("url", page.url),
            "elements": elements,
        }

    async def _safely_expand_ui(
        self, page: Page, existing_elements: list[dict[str, Any]]
    ) -> tuple[list[dict[str, Any]], list[str]]:
        """Expand safe tabs, accordions, modals, and SPA nav items to discover elements/routes."""
        merged = list(existing_elements)
        seen_keys = {
            (el.get("primary") or el.get("xpath"), el.get("labelText"))
            for el in merged
        }
        discovered_spa_urls: list[str] = []

        if not self.expand_interactive:
            return merged, discovered_spa_urls

        trigger_selector = (
            '[role="tab"], [data-bs-toggle="tab"], [data-bs-toggle="collapse"], '
            '[data-bs-toggle="modal"], [aria-expanded="false"], details > summary, '
            'button[data-route], nav button'
        )
        try:
            handles = await page.locator(trigger_selector).all()
        except PlaywrightError:
            handles = []

        for handle in handles[:6]:
            try:
                if not await handle.is_visible():
                    continue
                txt = (await handle.inner_text() or "").strip()
                attrs = await handle.evaluate(
                    "el => [el.id, el.name, el.getAttribute('aria-label'), el.className].filter(Boolean).join(' ')"
                )
                if self.safe_mode and find_destructive_match(txt, str(attrs)):
                    continue

                await handle.click(timeout=1500)
                await page.wait_for_load_state("domcontentloaded")
                extra_data = await self._extract_with_frames(page)
                for el in extra_data.get("elements", []):
                    key = (el.get("primary") or el.get("xpath"), el.get("labelText"))
                    if key not in seen_keys:
                        seen_keys.add(key)
                        merged.append(el)

                # Close open modal if a dismiss control appeared
                dismiss = page.locator(
                    '[data-bs-dismiss="modal"], [aria-label="Close"]'
                ).first
                if await dismiss.count() > 0 and await dismiss.is_visible():
                    await dismiss.click(timeout=1000)
            except PlaywrightError:
                continue

        try:
            spa_routes = await page.evaluate(
                "() => Array.from(new Set(window.__autotestaiRoutes || []))"
            )
            discovered_spa_urls = [str(u) for u in spa_routes if u]
        except PlaywrightError:
            discovered_spa_urls = []

        return merged, discovered_spa_urls

    async def _capture_aria_snapshot(self, page: Page) -> str:
        try:
            return await page.locator("body").aria_snapshot(timeout=2000)
        except PlaywrightError:
            return ""

    async def crawl(self) -> list[str]:
        async with async_playwright() as p:
            browser = await p.chromium.launch(headless=True)
            context_kwargs: dict[str, Any] = {
                "viewport": {"width": 1280, "height": 720},
                "ignore_https_errors": True,
            }
            if self.storage_state_path.exists() and not self.login_info:
                context_kwargs["storage_state"] = str(self.storage_state_path)

            context = await browser.new_context(**context_kwargs)
            page = await context.new_page()

            await self._perform_login(page)

            queue: list[tuple[str, int]] = [(self.start_url, 0)]
            self.visited.add(self.start_url)
            pagination_seen = 0

            while queue and len(self.discovered_urls) < self.max_pages:
                current_url, depth = queue.pop(0)
                if depth > 0 and not is_url_allowed(
                    current_url, self.include_patterns, self.exclude_patterns
                ):
                    continue
                if depth == 0 and not is_url_allowed(
                    current_url, None, self.exclude_patterns
                ):
                    continue

                if self.delay_ms > 0 and self.discovered_urls:
                    await asyncio.sleep(self.delay_ms / 1000.0)

                logger.info("Crawling %s (depth=%s)", current_url, depth)
                try:
                    response = await page.goto(
                        current_url, wait_until="domcontentloaded", timeout=15000
                    )
                    try:
                        await page.wait_for_load_state("networkidle", timeout=2000)
                    except PlaywrightError:
                        pass

                    await self._install_spa_route_spy(page)
                    final_url = normalize_url(page.url)
                    self.visited.add(final_url)

                    page_data = await self._extract_with_frames(page)
                    elements, spa_urls = await self._safely_expand_ui(
                        page, page_data.get("elements", [])
                    )
                    title = str(page_data.get("title", "")).strip()
                    dom_sig = compute_dom_signature(title, elements)

                    # Dedupe identical DOM pages after redirect/normalization
                    if final_url in self.page_map or (
                        dom_sig in self.seen_signatures and final_url != self.start_url
                    ):
                        continue

                    self.seen_signatures.add(dom_sig)
                    if final_url not in self.discovered_urls:
                        self.discovered_urls.append(final_url)

                    screenshot_path_str: str | None = None
                    if self.screenshots_dir is not None:
                        self.screenshots_dir.mkdir(parents=True, exist_ok=True)
                        shot_file = (
                            self.screenshots_dir
                            / f"page_{len(self.discovered_urls):03d}.png"
                        )
                        await page.screenshot(path=str(shot_file))
                        screenshot_path_str = str(shot_file)

                    aria_snap = await self._capture_aria_snapshot(page)

                    parsed = urlparse(final_url)
                    page_key = title or parsed.path.strip("/") or "Home"
                    self.page_map[final_url] = {
                        "page_name": page_key,
                        "url": final_url,
                        "requested_url": current_url,
                        "depth": depth,
                        "http_status": response.status if response else None,
                        "dom_signature": dom_sig,
                        "aria_snapshot": aria_snap,
                        "screenshot": screenshot_path_str,
                        "elements": elements,
                    }

                    if depth < self.max_depth:
                        hrefs = await page.eval_on_selector_all(
                            "a[href]", "els => els.map(el => ({href: el.href, text: el.textContent || ''}))"
                        )
                        candidate_links: list[tuple[str, str]] = [
                            (str(item["href"]), str(item["text"])) for item in hrefs
                        ]
                        for spa_u in spa_urls:
                            candidate_links.append((spa_u, ""))

                        for raw_href, link_text in candidate_links:
                            if self.safe_mode and find_destructive_match(
                                link_text, raw_href
                            ):
                                continue
                            full_url = normalize_url(urljoin(final_url, raw_href))
                            if not self._is_same_domain(full_url):
                                continue
                            if not is_url_allowed(
                                full_url, self.include_patterns, self.exclude_patterns
                            ):
                                continue
                            if _PAGINATION_RE.search(f"{link_text} {full_url}"):
                                if pagination_seen >= self.max_pagination_pages:
                                    continue
                                pagination_seen += 1
                            if (
                                full_url not in self.visited
                                and len(self.visited) < self.max_pages * 3
                            ):
                                self.visited.add(full_url)
                                queue.append((full_url, depth + 1))
                except (PlaywrightError, ValueError) as exc:
                    logger.warning("Failed to crawl %s: %s", current_url, exc)
                    if current_url not in self.discovered_urls:
                        self.discovered_urls.append(current_url)

            await browser.close()
            return self.discovered_urls
