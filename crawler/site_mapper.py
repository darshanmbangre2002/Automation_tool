import asyncio
import logging
from urllib.parse import urljoin, urlparse
from playwright.async_api import async_playwright
from crawler.dom_extractor import DOMExtractor

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("SiteMapper")

class SiteMapper:
    def __init__(self, start_url, max_depth=2, max_pages=10, login_info=None):
        self.start_url = start_url
        self.max_depth = max_depth
        self.max_pages = max_pages
        self.login_info = login_info  # dict: {url, username, password, user_selector, pass_selector, submit_selector}
        self.visited = set()
        self.domain = urlparse(start_url).netloc
        self.discovered_urls = []
        self.page_map = {}

    def _is_same_domain(self, url):
        return urlparse(url).netloc == self.domain

    async def crawl(self):
        async with async_playwright() as p:
            browser = await p.chromium.launch(headless=True)
            # Create a shared browser context to preserve cookies and login states
            context = await browser.new_context(
                viewport={"width": 1280, "height": 720},
                ignore_https_errors=True
            )
            page = await context.new_page()

            # Handle Login if configured
            if self.login_info and self.login_info.get("url"):
                try:
                    logger.info(f"Logging in at {self.login_info['url']}...")
                    await page.goto(self.login_info["url"], wait_until="networkidle", timeout=15000)
                    
                    user_sel = self.login_info.get("user_selector") or "input[type='text'], input[type='email'], input[name='username']"
                    pass_sel = self.login_info.get("pass_selector") or "input[type='password'], input[name='password']"
                    submit_sel = self.login_info.get("submit_selector") or "button[type='submit'], input[type='submit']"

                    await page.fill(user_sel, self.login_info["username"])
                    await page.fill(pass_sel, self.login_info["password"])
                    await page.click(submit_sel)
                    
                    # Wait for navigation/idle after login
                    await page.wait_for_load_state("networkidle", timeout=10000)
                    logger.info("Login process completed.")
                except Exception as e:
                    logger.error(f"Login failed: {e}. Crawling anyway...")

            # BFS Queue: tuples of (url, current_depth)
            queue = [(self.start_url, 0)]
            self.visited.add(self.start_url)

            while queue and len(self.visited) <= self.max_pages:
                current_url, depth = queue.pop(0)
                logger.info(f"Crawling: {current_url} at depth {depth}")
                self.discovered_urls.append(current_url)

                if depth >= self.max_depth:
                    continue

                try:
                    await page.goto(current_url, wait_until="domcontentloaded", timeout=10000)
                    # Let page settle for a brief moment (especially for SPAs)
                    await page.wait_for_timeout(1000)

                    # Extract DOM elements and page title
                    extractor = DOMExtractor(page)
                    page_data = await extractor.extract_page_data()

                    # Clean/Format page key
                    parsed = urlparse(current_url)
                    path = parsed.path.strip("/")
                    page_key = page_data.get("title", "").strip() or path or "Home"

                    self.page_map[current_url] = {
                        "page_name": page_key,
                        "url": current_url,
                        "elements": page_data.get("elements", [])
                    }

                    # Extract links
                    hrefs = await page.eval_on_selector_all("a", "elements => elements.map(el => el.href)")
                    
                    for href in hrefs:
                        full_url = urljoin(current_url, href)
                        # Clean fragment identifier
                        full_url = full_url.split("#")[0]

                        if self._is_same_domain(full_url) and full_url not in self.visited:
                            if len(self.visited) < self.max_pages:
                                self.visited.add(full_url)
                                queue.append((full_url, depth + 1))
                except Exception as e:
                    logger.warning(f"Failed to crawl {current_url}: {e}")

            await browser.close()
            return self.discovered_urls
