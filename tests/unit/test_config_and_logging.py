from __future__ import annotations

import json
import logging
from pathlib import Path

from _pytest.capture import CaptureFixture

from packages.core.config import load_settings
from packages.core.logging import (
    bind_run_context,
    clear_run_context,
    configure_logging,
    get_logger,
)


def test_pydantic_settings_loads_env_overrides(tmp_path: Path) -> None:
    """Settings loads typed values from a custom .env file."""
    env_file = tmp_path / ".env"
    env_file.write_text(
        "PORT=9123\n"
        "LOG_LEVEL=DEBUG\n"
        "DEFAULT_AI_PROVIDER=ollama\n"
        "WORKER_HEARTBEAT_SECONDS=2.5\n",
        encoding="utf-8",
    )

    cfg = load_settings(env_file=env_file)
    assert cfg.port == 9123
    assert cfg.log_level == "DEBUG"
    assert cfg.default_ai_provider == "ollama"
    assert cfg.worker_heartbeat_seconds == 2.5


def test_structlog_writes_json_with_run_id_and_stage_to_console_and_file(
    tmp_path: Path, capsys: CaptureFixture[str]
) -> None:
    """Structured JSON logs contain run_id and stage on both console and file."""
    log_path = configure_logging(log_dir=tmp_path, log_level="INFO")
    clear_run_context()

    log = get_logger("test.logger")
    bind_run_context(run_id="run_xyz", stage="crawl")
    log.info("page_crawled", url="https://example.com")
    clear_run_context()

    # Verify stdlib logger also emits JSON with run_id & stage keys
    logging.getLogger("stdlib.test").warning("fallback_warning")

    captured = capsys.readouterr().out.strip().splitlines()
    file_lines = log_path.read_text(encoding="utf-8").strip().splitlines()

    assert len(captured) >= 2
    assert len(file_lines) >= 2

    first_console = json.loads(captured[0])
    first_file = json.loads(file_lines[0])
    for record in (first_console, first_file):
        assert record["event"] == "page_crawled"
        assert record["run_id"] == "run_xyz"
        assert record["stage"] == "crawl"
        assert record["level"] == "info"
        assert "timestamp" in record

    second_file = json.loads(file_lines[1])
    assert second_file["event"] == "fallback_warning"
    assert "run_id" in second_file
    assert "stage" in second_file
