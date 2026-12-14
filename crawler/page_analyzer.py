import logging
from urllib.parse import urlparse
from playwright.async_api import async_playwright
from crawler.dom_extractor import DOMExtractor

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("PageAnalyzer")

class PageAnalyzer:
    def __init__(self, urls, login_info=None, precomputed_page_map=None):
        self.urls = urls
        self.login_info = login_info
        self.page_map = precomputed_page_map or {}

    async def analyze(self):
        """
        Visits each URL in self.urls, extracts element schemas, and compiles
        the results into a structured page map dictionary.
        """
        if self.page_map:
            logger.info("Using precomputed page map cached during crawler BFS phase.")
            return self.page_map

        async with async_playwright() as p:
            browser = await p.chromium.launch(headless=True)
            context = await browser.new_context(
                viewport={"width": 1280, "height": 720},
                ignore_https_errors=True
            )
            page = await context.new_page()

            # Handle Login session if required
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
                    
                    await page.wait_for_load_state("networkidle", timeout=10000)
                    logger.info("Successfully completed login sequence before analysis.")
                except Exception as e:
                    logger.error(f"Login sequence failed during page analysis: {e}. Analyzing pages without active session...")

            # Scrape each URL
            for url in self.urls:
                logger.info(f"Analyzing DOM structure of: {url}")
                try:
                    await page.goto(url, wait_until="domcontentloaded", timeout=10000)
                    # Let page settle for a brief moment (especially for SPAs)
                    await page.wait_for_timeout(1000)
                    
                    extractor = DOMExtractor(page)
                    page_data = await extractor.extract_page_data()
                    
                    # Clean/Format page key
                    parsed = urlparse(url)
                    path = parsed.path.strip("/")
                    page_key = page_data.get("title", "").strip() or path or "Home"
                    
                    self.page_map[url] = {
                        "page_name": page_key,
                        "url": url,
                        "elements": page_data.get("elements", [])
                    }
                except Exception as e:
                    logger.warning(f"Error analyzing URL {url}: {e}")
                    
            await browser.close()
            return self.page_map
