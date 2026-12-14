from __future__ import annotations

from packages.core.cli import build_parser
from packages.core.queue.job_queue import compute_backoff_seconds


def test_exponential_backoff_schedule() -> None:
    """Retry backoff doubles on each attempt."""
    assert compute_backoff_seconds(1, base_seconds=2.0) == 2.0
    assert compute_backoff_seconds(2, base_seconds=2.0) == 4.0
    assert compute_backoff_seconds(3, base_seconds=2.0) == 8.0


def test_cli_parses_worker_subcommand() -> None:
    """autotestai worker parses --once and --worker-id cleanly."""
    parser = build_parser()
    args = parser.parse_args(["worker", "--once", "--worker-id", "worker-test-1"])
    assert args.command == "worker"
    assert args.once is True
    assert args.worker_id == "worker-test-1"
