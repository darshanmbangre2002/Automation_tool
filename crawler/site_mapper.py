from __future__ import annotations

from pathlib import Path

from autotestai.crawler import CrawlerV2


class SiteMapper(CrawlerV2):
    """Compatibility adapter wrapping CrawlerV2 for existing callers."""

    def __init__(
        self,
        start_url: str,
        max_depth: int = 2,
        max_pages: int = 10,
        login_info: dict[str, str] | None = None,
        storage_state_path: Path | str | None = None,
        **kwargs: object,
    ) -> None:
        super().__init__(
            start_url=start_url,
            max_depth=max_depth,
            max_pages=max_pages,
            login_info=login_info,
            storage_state_path=storage_state_path,
            **kwargs,  # type: ignore[arg-type]
        )
