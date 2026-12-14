from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

# Base Paths
BASE_DIR = Path(__file__).resolve().parent.parent

# Load .env file manually if it exists
env_path = BASE_DIR / ".env"
if env_path.exists():
    with open(env_path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, val = line.split("=", 1)
                os.environ[key.strip()] = val.strip()

OUTPUT_DIR = BASE_DIR / "output"
RUNS_DIR = OUTPUT_DIR / "runs"
SCREENSHOTS_DIR = OUTPUT_DIR / "screenshots"
REPORTS_DIR = OUTPUT_DIR / "reports"
LOGS_DIR = OUTPUT_DIR / "logs"
GENERATED_TESTS_DIR = OUTPUT_DIR / "generated_tests"

# Ensure base directories exist
for path in [
    OUTPUT_DIR,
    RUNS_DIR,
    SCREENSHOTS_DIR,
    REPORTS_DIR,
    LOGS_DIR,
    GENERATED_TESTS_DIR,
]:
    path.mkdir(parents=True, exist_ok=True)


@dataclass(frozen=True)
class RunPaths:
    """Isolated directory layout for a single pipeline run under output/runs/<run_id>/."""

    run_id: str
    run_dir: Path
    tests_dir: Path
    screenshots_dir: Path
    traces_dir: Path
    reports_dir: Path
    storage_state_path: Path

    def ensure_dirs(self) -> None:
        for directory in (
            self.run_dir,
            self.tests_dir,
            self.screenshots_dir,
            self.traces_dir,
            self.reports_dir,
        ):
            directory.mkdir(parents=True, exist_ok=True)


def generate_run_id() -> str:
    """Return a unique, filesystem-safe run identifier."""
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    return f"run_{stamp}_{uuid4().hex[:6]}"


def create_run_paths(
    run_id: str | None = None,
    runs_dir: Path | str | None = None,
) -> RunPaths:
    """Build RunPaths for a given or newly generated run_id."""
    resolved_id = run_id or generate_run_id()
    base_runs = Path(runs_dir) if runs_dir else RUNS_DIR
    run_dir = base_runs / resolved_id
    return RunPaths(
        run_id=resolved_id,
        run_dir=run_dir,
        tests_dir=run_dir / "tests",
        screenshots_dir=run_dir / "screenshots",
        traces_dir=run_dir / "traces",
        reports_dir=run_dir / "reports",
        storage_state_path=run_dir / "storage_state.json",
    )


# Server Config
HOST = "127.0.0.1"
PORT = 8000

# Crawler Config
DEFAULT_CRAWL_DEPTH = 2
DEFAULT_MAX_PAGES = 10
DEFAULT_TIMEOUT = 10000  # ms

# Test Runner Config
DEFAULT_BROWSERS = ["chromium"]  # Can include "firefox", "webkit"
DEFAULT_PARALLEL_WORKERS = "auto"  # passed to pytest -n

# AI Settings
DEFAULT_AI_PROVIDER = os.getenv("DEFAULT_AI_PROVIDER", "rules")
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-1.5-flash")
OPENAI_MODEL = os.getenv("OPENAI_MODEL", "gpt-4o-mini")
