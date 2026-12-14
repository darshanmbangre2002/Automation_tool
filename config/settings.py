from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from packages.core.config import load_settings

_settings = load_settings()

# Base Paths
BASE_DIR = Path(__file__).resolve().parent.parent
OUTPUT_DIR = _settings.output_dir
RUNS_DIR = _settings.artifact_root
SCREENSHOTS_DIR = OUTPUT_DIR / "screenshots"
REPORTS_DIR = OUTPUT_DIR / "reports"
LOGS_DIR = _settings.log_dir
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
    videos_dir: Path
    reports_dir: Path
    storage_state_path: Path

    def ensure_dirs(self) -> None:
        for directory in (
            self.run_dir,
            self.tests_dir,
            self.screenshots_dir,
            self.traces_dir,
            self.videos_dir,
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
        videos_dir=run_dir / "videos",
        reports_dir=run_dir / "reports",
        storage_state_path=run_dir / "storage_state.json",
    )


# Server Config
HOST = _settings.host
PORT = _settings.port

# Crawler Config
DEFAULT_CRAWL_DEPTH = _settings.default_crawl_depth
DEFAULT_MAX_PAGES = _settings.default_max_pages
DEFAULT_TIMEOUT = _settings.default_timeout_ms

# Test Runner Config
DEFAULT_BROWSERS = ["chromium"]
DEFAULT_PARALLEL_WORKERS = "auto"

# AI Settings
DEFAULT_AI_PROVIDER = _settings.default_ai_provider
GEMINI_MODEL = _settings.gemini_model
OPENAI_MODEL = _settings.openai_model
