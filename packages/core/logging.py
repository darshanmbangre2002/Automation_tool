from __future__ import annotations

import logging
import sys
from pathlib import Path
from typing import Any, cast

import structlog


def _inject_default_run_fields(
    _logger: Any, _method_name: str, event_dict: dict[str, Any]
) -> dict[str, Any]:
    """Ensure every JSON log line always includes run_id and stage keys."""
    event_dict.setdefault("run_id", None)
    event_dict.setdefault("stage", None)
    return event_dict


def configure_logging(
    log_dir: Path | str | None = None,
    log_level: str = "INFO",
    log_filename: str = "autotestai.jsonl",
) -> Path:
    """Configure structlog and stdlib logging to emit JSON lines to console and file."""
    resolved_dir = Path(log_dir) if log_dir is not None else Path("output/logs")
    resolved_dir.mkdir(parents=True, exist_ok=True)
    log_path = resolved_dir / log_filename

    level_num = getattr(logging, log_level.upper(), logging.INFO)

    shared_processors: list[Any] = [
        structlog.contextvars.merge_contextvars,
        structlog.stdlib.add_log_level,
        structlog.stdlib.add_logger_name,
        structlog.processors.TimeStamper(fmt="iso", utc=True),
        _inject_default_run_fields,
        structlog.processors.StackInfoRenderer(),
        structlog.processors.format_exc_info,
    ]

    formatter = structlog.stdlib.ProcessorFormatter(
        foreign_pre_chain=shared_processors,
        processors=[
            structlog.stdlib.ProcessorFormatter.remove_processors_meta,
            structlog.processors.JSONRenderer(),
        ],
    )

    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setFormatter(formatter)

    file_handler = logging.FileHandler(log_path, encoding="utf-8")
    file_handler.setFormatter(formatter)

    root_logger = logging.getLogger()
    root_logger.handlers.clear()
    root_logger.addHandler(console_handler)
    root_logger.addHandler(file_handler)
    root_logger.setLevel(level_num)

    structlog.configure(
        processors=[
            *shared_processors,
            structlog.stdlib.ProcessorFormatter.wrap_for_formatter,
        ],
        logger_factory=structlog.stdlib.LoggerFactory(),
        wrapper_class=structlog.stdlib.BoundLogger,
        cache_logger_on_first_use=False,
    )
    return log_path


def get_logger(name: str = "autotestai") -> structlog.stdlib.BoundLogger:
    """Return a bound structlog logger."""
    return cast(structlog.stdlib.BoundLogger, structlog.get_logger(name))


def bind_run_context(
    run_id: str | None = None, stage: str | None = None
) -> None:
    """Bind run_id and stage into structlog contextvars for the current execution flow."""
    payload: dict[str, Any] = {}
    if run_id is not None:
        payload["run_id"] = run_id
    if stage is not None:
        payload["stage"] = stage
    if payload:
        structlog.contextvars.bind_contextvars(**payload)


def clear_run_context() -> None:
    """Clear bound run_id and stage contextvars."""
    structlog.contextvars.clear_contextvars()
