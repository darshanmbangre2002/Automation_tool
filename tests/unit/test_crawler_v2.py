from __future__ import annotations

import asyncio
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from autotestai.crawler import CrawlerV2, is_url_allowed, normalize_url


class _RichSiteHandler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args: object) -> None:
        return

    def do_GET(self) -> None:
        pages: dict[str, bytes] = {
            "/": (
                b"<html><head><title>Home SPA</title></head><body>"
                b'<button id="tab-extra" role="tab" aria-expanded="false" '
                b'onclick="document.getElementById(\'hidden-panel\').style.display=\'block\'">More Options</button>'
                b'<button id="tab-danger" role="tab" onclick="window.__danger=true">Delete All</button>'
                b'<div id="hidden-panel" style="display:none">'
                b'<input id="tab_secret_field" name="extra_code" type="text" />'
                b"</div>"
                b'<button id="spa-nav" type="button" data-route="/spa-view" '
                b'onclick="history.pushState({}, \'\', \'/spa-view\')">Go SPA</button>'
                b'<div id="shadow-host"></div>'
                b"<script>"
                b"const host = document.getElementById('shadow-host');"
                b"const sr = host.attachShadow({mode: 'open'});"
                b"sr.innerHTML = '<input id=\"shadow_input\" placeholder=\"Shadow Box\" />'; "
                b"</script>"
                b'<iframe src="/iframe-child"></iframe>'
                b'<a href="/allowed-page">Allowed</a>'
                b'<a href="/admin/secret">Admin Excluded</a>'
                b'<a href="/dup-a">Dup A</a>'
                b'<a href="/dup-b">Dup B</a>'
                b'<a href="/list?page=1">Next Page 1</a>'
                b'<a href="/list?page=2">Next Page 2</a>'
                b'<a href="/list?page=3">Next Page 3</a>'
                b"</body></html>"
            ),
            "/spa-view": (
                b"<html><head><title>SPA View</title></head><body>"
                b'<input id="spa_field" type="text" />'
                b"</body></html>"
            ),
            "/iframe-child": (
                b"<html><head><title>Frame</title></head><body>"
                b'<input id="iframe_input" name="frame_name" type="text" />'
                b"</body></html>"
            ),
            "/allowed-page": (
                b"<html><head><title>Allowed</title></head><body>"
                b'<input id="allowed_input" type="text" />'
                b"</body></html>"
            ),
            "/admin/secret": (
                b"<html><head><title>Admin</title></head><body>"
                b'<input id="admin_input" type="text" />'
                b"</body></html>"
            ),
            "/dup-a": (
                b"<html><head><title>Dup Template</title></head><body>"
                b'<input id="dup_field" name="dup" type="text" />'
                b"</body></html>"
            ),
            "/dup-b": (
                b"<html><head><title>Dup Template</title></head><body>"
                b'<input id="dup_field" name="dup" type="text" />'
                b"</body></html>"
            ),
            "/list?page=1": (
                b"<html><head><title>List 1</title></head><body>"
                b'<input id="list_q1" type="text" />'
                b"</body></html>"
            ),
            "/list?page=2": (
                b"<html><head><title>List 2</title></head><body>"
                b'<input id="list_q2" type="text" />'
                b"</body></html>"
            ),
            "/list?page=3": (
                b"<html><head><title>List 3</title></head><body>"
                b'<input id="list_q3" type="text" />'
                b"</body></html>"
            ),
        }
        body = pages.get(self.path)
        if body is None:
            self.send_response(404)
            self.end_headers()
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write(body)


@pytest.fixture()
def rich_server_url() -> Iterator[str]:
    server = ThreadingHTTPServer(("127.0.0.1", 0), _RichSiteHandler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        server.shutdown()
        server.server_close()


def test_url_normalization_and_pattern_matching() -> None:
    assert normalize_url("HTTP://Example.COM/app/?b=2&a=1#frag") == (
        "http://example.com/app?a=1&b=2"
    )
    assert normalize_url("https://example.com/#/orders") == "https://example.com/#/orders"
    assert is_url_allowed(
        "https://example.com/app/users",
        include_patterns=["/app/*"],
        exclude_patterns=["*/admin*"],
    )
    assert not is_url_allowed(
        "https://example.com/admin/users",
        include_patterns=["/*"],
        exclude_patterns=["*/admin*"],
    )


def test_crawler_v2_discovers_spa_iframe_shadow_aria_and_dedupes(
    rich_server_url: str, tmp_path: Path
) -> None:
    """Verify SPA pushState, iframes, shadow DOM, safe UI expansion, dedupe, screenshots, ARIA."""
    shots_dir = tmp_path / "page_shots"
    crawler = CrawlerV2(
        start_url=f"{rich_server_url}/",
        max_depth=1,
        max_pages=10,
        delay_ms=10,
        screenshots_dir=shots_dir,
        exclude_patterns=["*/admin*"],
        max_pagination_pages=1,
        safe_mode=True,
    )
    urls = asyncio.run(crawler.crawl())

    assert f"{rich_server_url}/" in crawler.page_map
    assert f"{rich_server_url}/allowed-page" in crawler.page_map
    assert f"{rich_server_url}/spa-view" in crawler.page_map
    assert f"{rich_server_url}/admin/secret" not in crawler.page_map

    # Duplicate DOM pages (/dup-a, /dup-b): only first is kept
    dup_present = [u for u in urls if "/dup-" in u]
    assert len(dup_present) == 1

    # Pagination capped at 1
    list_present = [u for u in urls if "/list?" in u]
    assert len(list_present) == 1

    root_page = crawler.page_map[f"{rich_server_url}/"]
    assert root_page["http_status"] == 200
    assert root_page["aria_snapshot"]
    assert root_page["screenshot"] and Path(root_page["screenshot"]).exists()

    el_ids = {el["id"] for el in root_page["elements"] if el.get("id")}
    # Safe-mode expanded tab element, open shadow DOM input, and iframe input all extracted
    assert "tab_secret_field" in el_ids
    assert "shadow_input" in el_ids
    assert "iframe_input" in el_ids
