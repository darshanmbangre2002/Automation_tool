from __future__ import annotations

import uvicorn
from pydantic import BaseModel

from apps.api.app import create_app
from packages.core.config import load_settings


class RunPayload(BaseModel):
    """Compatibility schema reflecting configured default AI provider."""

    url: str
    crawl_depth: int = 1
    max_pages: int = 3
    ai_provider: str = load_settings().default_ai_provider
    api_key: str | None = None
    login_info: dict[str, str] | None = None


app = create_app()


if __name__ == "__main__":
    settings = load_settings()
    uvicorn.run("app:app", host=settings.host, port=settings.port, reload=False)
