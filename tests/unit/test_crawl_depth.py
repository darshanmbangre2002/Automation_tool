from __future__ import annotations

import asyncio
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from crawler.site_mapper import SiteMapper


class _DepthTreeHandler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args: object) -> None:
        return

    def do_GET(self) -> None:
        pages = {
            "/": (
                b"<html><head><title>Root</title></head><body>"
                b'<input id="root_input" type="text" />'
                b'<a href="/level1">Level 1</a>'
                b"</body></html>"
            ),
            "/level1": (
                b"<html><head><title>Level 1</title></head><body>"
                b'<input id="level1_input" type="text" />'
                b'<a href="/level2">Level 2</a>'
                b"</body></html>"
            ),
            "/level2": (
                b"<html><head><title>Level 2</title></head><body>"
                b'<input id="level2_input" type="text" />'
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
def depth_server_url() -> Iterator[str]:
    server = ThreadingHTTPServer(("127.0.0.1", 0), _DepthTreeHandler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        server.shutdown()
        server.server_close()


def test_crawl_depth_analyzes_every_visited_page(depth_server_url: str) -> None:
    """Every visited page must be analyzed; max_depth only limits link following."""
    mapper = SiteMapper(start_url=f"{depth_server_url}/", max_depth=1, max_pages=10)
    urls = asyncio.run(mapper.crawl())

    assert f"{depth_server_url}/" in urls
    assert f"{depth_server_url}/level1" in urls
    assert f"{depth_server_url}/level2" not in urls

    # Both depth 0 and depth 1 visited pages must be extracted into page_map
    assert set(mapper.page_map.keys()) == {
        f"{depth_server_url}/",
        f"{depth_server_url}/level1",
    }
    level1_ids = [el["id"] for el in mapper.page_map[f"{depth_server_url}/level1"]["elements"]]
    assert "level1_input" in level1_ids


def test_crawl_depth_zero_still_analyzes_start_page(depth_server_url: str) -> None:
    """Depth 0 analyzes the start page without following any outgoing links."""
    mapper = SiteMapper(start_url=f"{depth_server_url}/", max_depth=0, max_pages=10)
    urls = asyncio.run(mapper.crawl())

    assert urls == [f"{depth_server_url}/"]
    assert list(mapper.page_map.keys()) == [f"{depth_server_url}/"]
    root_ids = [el["id"] for el in mapper.page_map[f"{depth_server_url}/"]["elements"]]
    assert "root_input" in root_ids
