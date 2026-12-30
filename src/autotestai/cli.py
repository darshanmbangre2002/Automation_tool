from __future__ import annotations

import argparse
import asyncio
import json
import sys
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlparse

import structlog
import yaml
from pydantic import BaseModel, Field, field_validator

from autotestai.codegen import JinjaPlaywrightGenerator
from autotestai.crawler import CrawlerV2
from autotestai.design import RulesEngineV2
from autotestai.ir import TestSuiteIR
from autotestai.reporting import generate_reports, load_results_json
from autotestai.runner import PytestRunner
from config.settings import OUTPUT_DIR
from packages.core.config import load_settings
from packages.core.logging import configure_logging

logger = structlog.get_logger("autotestai.cli")

DEFAULT_ALLOWLIST = [
    "localhost",
    "127.0.0.1",
    "demo.playwright.dev",
    "the-internet.herokuapp.com",
    "www.saucedemo.com",
]


class LoginConfig(BaseModel):
    """Optional login instructions for Crawl Stage authentication."""

    url: str | None = None
    username: str = ""
    password: str = ""
    username_selector: str | None = None
    password_selector: str | None = None
    submit_selector: str | None = None

    def to_login_info(self) -> dict[str, str]:
        payload: dict[str, str] = {
            "username": self.username,
            "password": self.password,
        }
        if self.url:
            payload["url"] = self.url
        if self.username_selector:
            payload["user_selector"] = self.username_selector
        if self.password_selector:
            payload["pass_selector"] = self.password_selector
        if self.submit_selector:
            payload["submit_selector"] = self.submit_selector
        return payload


class RunConfigYAML(BaseModel):
    """Validated configuration schema for `autotestai run config.yaml`."""

    target: str = Field(..., min_length=1)
    login: LoginConfig | None = None
    include_patterns: list[str] = Field(default_factory=list)
    exclude_patterns: list[str] = Field(default_factory=list)
    max_depth: int = Field(default=2, ge=0, le=10)
    max_pages: int = Field(default=20, ge=1, le=500)
    max_pagination_pages: int = Field(default=5, ge=1, le=50)
    delay_ms: int = Field(default=100, ge=0, le=10000)
    safe_mode: bool = True
    provider: Literal[
        "rules",
        "ollama",
        "gemini",
        "groq",
        "openrouter",
        "openai_compat",
    ] = "rules"
    workers: int | str = 1
    allowlist: list[str] = Field(default_factory=lambda: list(DEFAULT_ALLOWLIST))
    retry_failed: bool = True

    @field_validator("target")
    @classmethod
    def _validate_target(cls, value: str) -> str:
        parsed = urlparse(value.strip())
        if parsed.scheme not in ("http", "https", "file"):
            raise ValueError(
                f"target must be an http://, https://, or file:// URL (got {value!r})"
            )
        return value.strip()

    @field_validator("workers")
    @classmethod
    def _validate_workers(cls, value: int | str) -> int | str:
        if isinstance(value, str):
            raw = value.strip().lower()
            if raw == "auto":
                return "auto"
            if raw.isdigit() and int(raw) >= 1:
                return int(raw)
            raise ValueError("workers must be 'auto' or a positive integer")
        if int(value) < 1:
            raise ValueError("workers must be >= 1")
        return int(value)


def load_run_config(config_path: Path | str) -> RunConfigYAML:
    """Load and Pydantic-validate a YAML run configuration file."""
    path = Path(config_path)
    if not path.is_file():
        raise FileNotFoundError(f"Config file not found: {path}")
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError(f"Config file {path} must contain a YAML mapping")
    return RunConfigYAML.model_validate(raw)


def _default_run_id() -> str:
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    return f"run_{stamp}_{uuid.uuid4().hex[:6]}"


def _run_dir_for(run_id: str, output_root: Path | None = None) -> Path:
    base = output_root if output_root is not None else Path(OUTPUT_DIR) / "runs"
    return base / run_id


def execute_crawl(
    *,
    target_url: str,
    run_dir: Path,
    max_depth: int = 2,
    max_pages: int = 20,
    max_pagination_pages: int = 5,
    delay_ms: int = 100,
    safe_mode: bool = True,
    include_patterns: list[str] | None = None,
    exclude_patterns: list[str] | None = None,
    login: LoginConfig | None = None,
) -> Path:
    """Run CrawlerV2 and persist page_map.json + storage_state.json in run_dir."""
    run_dir.mkdir(parents=True, exist_ok=True)
    screenshots_dir = run_dir / "screenshots"
    storage_state_path = run_dir / "storage_state.json"

    crawler = CrawlerV2(
        start_url=target_url,
        max_depth=max_depth,
        max_pages=max_pages,
        max_pagination_pages=max_pagination_pages,
        delay_ms=delay_ms,
        safe_mode=safe_mode,
        include_patterns=include_patterns or [],
        exclude_patterns=exclude_patterns or [],
        login_info=login.to_login_info() if login else None,
        storage_state_path=storage_state_path,
        screenshots_dir=screenshots_dir,
    )
    asyncio.run(crawler.crawl())
    page_map = crawler.page_map
    page_map_path = run_dir / "page_map.json"
    page_map_path.write_text(json.dumps(page_map, indent=2), encoding="utf-8")
    return page_map_path


def execute_generate(
    *,
    page_map_path: Path,
    run_dir: Path,
    run_id: str,
    safe_mode: bool = True,
    allowlist: list[str] | None = None,
    provider: str = "rules",
) -> tuple[Path, Path]:
    """Design TestSuiteIR from page_map.json and compile Playwright suite via Jinja2."""
    page_map: dict[str, Any] = json.loads(page_map_path.read_text(encoding="utf-8"))
    if provider != "rules":
        logger.warning(
            "cli_provider_fallback",
            requested_provider=provider,
            active_provider="rules",
        )

    suite: TestSuiteIR = RulesEngineV2(
        safe_mode=safe_mode,
        allowlist=allowlist,
    ).generate_suite(page_map)

    ir_path = run_dir / "ir.json"
    ir_path.write_text(suite.model_dump_json(indent=2), encoding="utf-8")

    storage_state_path = run_dir / "storage_state.json"
    gen = JinjaPlaywrightGenerator(
        test_cases=suite,
        output_file_name="test_generated_suite.py",
        run_id=run_id,
        output_dir=run_dir / "tests",
        screenshots_dir=run_dir / "screenshots",
        traces_dir=run_dir / "traces",
        videos_dir=run_dir / "videos",
        storage_state_path=storage_state_path if storage_state_path.exists() else None,
        safe_mode=safe_mode,
    )
    suite_file = Path(gen.generate_code())
    return ir_path, suite_file


def execute_run_suite(
    *,
    test_file: Path,
    run_dir: Path,
    run_id: str,
    workers: int | str = 1,
    retry_failed: bool = True,
) -> Path:
    """Execute compiled suite with PytestRunner and return results.json path."""
    parallel = str(workers) != "1"
    runner = PytestRunner(
        test_file_path=test_file,
        parallel=parallel,
        workers=workers,
        run_id=run_id,
        reports_dir=run_dir / "reports",
        screenshots_dir=run_dir / "screenshots",
        retry_failed=retry_failed,
    )
    runner.run_tests()
    return runner.results_json_path


def execute_report(
    *,
    results_json_path: Path,
    target_url: str,
    run_dir: Path,
) -> dict[str, Path]:
    """Generate Excel and PDF reports from results.json."""
    results = load_results_json(results_json_path)
    return generate_reports(
        results=results,
        target_url=target_url,
        reports_dir=run_dir / "reports",
        screenshots_dir=run_dir / "screenshots",
    )


def run_pipeline_from_config(
    config: RunConfigYAML,
    *,
    run_id: str | None = None,
    output_root: Path | None = None,
) -> dict[str, Any]:
    """Run crawl -> generate -> execute -> report end-to-end from a validated config."""
    rid = run_id or _default_run_id()
    run_dir = _run_dir_for(rid, output_root=output_root)
    run_dir.mkdir(parents=True, exist_ok=True)
    logger.info("cli_pipeline_start", run_id=rid, target=config.target)

    page_map_path = execute_crawl(
        target_url=config.target,
        run_dir=run_dir,
        max_depth=config.max_depth,
        max_pages=config.max_pages,
        max_pagination_pages=config.max_pagination_pages,
        delay_ms=config.delay_ms,
        safe_mode=config.safe_mode,
        include_patterns=config.include_patterns,
        exclude_patterns=config.exclude_patterns,
        login=config.login,
    )
    ir_path, suite_file = execute_generate(
        page_map_path=page_map_path,
        run_dir=run_dir,
        run_id=rid,
        safe_mode=config.safe_mode,
        allowlist=config.allowlist,
        provider=config.provider,
    )
    results_json_path = execute_run_suite(
        test_file=suite_file,
        run_dir=run_dir,
        run_id=rid,
        workers=config.workers,
        retry_failed=config.retry_failed,
    )
    artifacts = execute_report(
        results_json_path=results_json_path,
        target_url=config.target,
        run_dir=run_dir,
    )
    summary: dict[str, Any] = dict(json.loads(results_json_path.read_text(encoding="utf-8")))
    summary["run_dir"] = str(run_dir)
    summary["ir_path"] = str(ir_path)
    summary["suite_path"] = str(suite_file)
    summary["results_json"] = str(results_json_path)
    summary["excel_report"] = str(artifacts["excel"])
    summary["pdf_report"] = str(artifacts["pdf"])
    logger.info(
        "cli_pipeline_done",
        run_id=rid,
        total=summary["total"],
        passed=summary["passed"],
        failed=summary["failed"],
        flaky=summary["flaky"],
        skipped=summary["skipped"],
    )
    return summary


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="autotestai", description="AutoTestAI CLI")
    subparsers = parser.add_subparsers(dest="command", required=True)

    run_p = subparsers.add_parser(
        "run", help="Run full crawl -> design -> compile -> execute -> report pipeline from YAML config."
    )
    run_p.add_argument("config", type=Path, help="Path to YAML run configuration file.")
    run_p.add_argument("--run-id", type=str, default=None, help="Optional explicit run ID.")
    run_p.add_argument("--output-root", type=Path, default=None, help="Optional runs base folder.")

    crawl_p = subparsers.add_parser("crawl", help="Crawl target URL and output page_map.json.")
    crawl_p.add_argument("target", type=str, help="Target URL to crawl.")
    crawl_p.add_argument("--run-id", type=str, default=None)
    crawl_p.add_argument("--output-root", type=Path, default=None)
    crawl_p.add_argument("--max-depth", type=int, default=2)
    crawl_p.add_argument("--max-pages", type=int, default=20)
    crawl_p.add_argument("--delay-ms", type=int, default=100)
    crawl_p.add_argument("--include", action="append", default=[], help="Include regex/glob pattern.")
    crawl_p.add_argument("--exclude", action="append", default=[], help="Exclude regex/glob pattern.")
    crawl_p.add_argument("--unsafe", action="store_true", help="Disable safe mode during crawl.")

    gen_p = subparsers.add_parser("generate", help="Generate IR and Playwright pytest suite from page_map.json.")
    gen_p.add_argument("page_map", type=Path, help="Path to page_map.json.")
    gen_p.add_argument("--run-id", type=str, default=None)
    gen_p.add_argument("--output-root", type=Path, default=None)
    gen_p.add_argument("--provider", type=str, default="rules")
    gen_p.add_argument("--allowlist", action="append", default=None)
    gen_p.add_argument("--unsafe", action="store_true")

    exec_p = subparsers.add_parser("execute", help="Run a generated Playwright pytest suite.")
    exec_p.add_argument("test_file", type=Path, help="Path to generated test_*.py suite.")
    exec_p.add_argument("--run-id", type=str, default=None)
    exec_p.add_argument("--output-root", type=Path, default=None)
    exec_p.add_argument("--workers", type=str, default="1")
    exec_p.add_argument("--no-retry", action="store_true", help="Disable retry-once flaky detection.")

    rep_p = subparsers.add_parser("report", help="Generate Excel and PDF reports from results.json.")
    rep_p.add_argument("results_json", type=Path, help="Path to results.json.")
    rep_p.add_argument("--target", type=str, default="unknown")
    rep_p.add_argument("--run-id", type=str, default=None)
    rep_p.add_argument("--output-root", type=Path, default=None)

    doctor_p = subparsers.add_parser(
        "doctor", help="Check database connectivity, version, JSON support, and config."
    )
    doctor_p.add_argument(
        "--env-file", type=Path, default=None, help="Optional path to .env file."
    )

    worker_p = subparsers.add_parser(
        "worker", help="Run a database-backed pipeline worker."
    )
    worker_p.add_argument(
        "--env-file", type=Path, default=None, help="Optional path to .env file."
    )
    worker_p.add_argument(
        "--once", action="store_true", help="Process at most one job and exit."
    )
    worker_p.add_argument(
        "--worker-id", type=str, default=None, help="Explicit worker identifier."
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv if argv is not None else sys.argv[1:])

    settings = load_settings(env_file=getattr(args, "env_file", None))
    configure_logging(log_dir=settings.log_dir, log_level=settings.log_level)

    if args.command == "doctor":
        from packages.core.cli import run_doctor

        return run_doctor(env_file=args.env_file)

    if args.command == "worker":
        from packages.core.cli import run_worker

        return run_worker(
            env_file=args.env_file,
            once=bool(args.once),
            worker_id=args.worker_id,
        )

    rid = getattr(args, "run_id", None) or _default_run_id()
    run_dir = _run_dir_for(rid, output_root=getattr(args, "output_root", None))

    if args.command == "run":
        cfg = load_run_config(args.config)
        summary = run_pipeline_from_config(
            cfg,
            run_id=rid,
            output_root=args.output_root,
        )
        print(json.dumps(summary, indent=2))
        return 0

    if args.command == "crawl":
        cfg_url = RunConfigYAML(target=args.target).target
        pm = execute_crawl(
            target_url=cfg_url,
            run_dir=run_dir,
            max_depth=args.max_depth,
            max_pages=args.max_pages,
            delay_ms=args.delay_ms,
            safe_mode=not args.unsafe,
            include_patterns=args.include,
            exclude_patterns=args.exclude,
        )
        print(str(pm))
        return 0

    if args.command == "generate":
        ir_path, suite_path = execute_generate(
            page_map_path=args.page_map,
            run_dir=run_dir,
            run_id=rid,
            safe_mode=not args.unsafe,
            allowlist=args.allowlist or list(DEFAULT_ALLOWLIST),
            provider=args.provider,
        )
        print(json.dumps({"ir_path": str(ir_path), "suite_path": str(suite_path)}))
        return 0

    if args.command == "execute":
        workers_val: int | str = (
            "auto" if str(args.workers).lower() == "auto" else int(args.workers)
        )
        res_path = execute_run_suite(
            test_file=args.test_file,
            run_dir=run_dir,
            run_id=rid,
            workers=workers_val,
            retry_failed=not args.no_retry,
        )
        print(str(res_path))
        return 0

    if args.command == "report":
        if args.run_id is None and args.output_root is None:
            run_dir = args.results_json.resolve().parent
        artifacts = execute_report(
            results_json_path=args.results_json,
            target_url=args.target,
            run_dir=run_dir,
        )
        print(json.dumps({k: str(v) for k, v in artifacts.items()}))
        return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
