from __future__ import annotations

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from autotestai.cli import build_parser, load_run_config, main


def test_yaml_config_validation(tmp_path: Path) -> None:
    """Pydantic RunConfigYAML validates target, provider, workers, and allowlist."""
    cfg_path = tmp_path / "valid.yaml"
    cfg_path.write_text(
        """
target: "http://127.0.0.1:8000"
include_patterns:
  - ".*"
exclude_patterns:
  - "/logout"
max_depth: 1
max_pages: 5
delay_ms: 50
safe_mode: true
provider: "rules"
workers: 2
allowlist:
  - "127.0.0.1"
  - "localhost"
""",
        encoding="utf-8",
    )
    cfg = load_run_config(cfg_path)
    assert cfg.target == "http://127.0.0.1:8000"
    assert cfg.workers == 2
    assert cfg.safe_mode is True
    assert "127.0.0.1" in cfg.allowlist

    bad_path = tmp_path / "bad.yaml"
    bad_path.write_text('target: "ftp://invalid.example"\nworkers: 0\n', encoding="utf-8")
    with pytest.raises(ValidationError):
        load_run_config(bad_path)


def test_cli_subcommands_parser() -> None:
    """Parser supports run, crawl, generate, execute, report, doctor, and worker."""
    parser = build_parser()
    assert parser.parse_args(["run", "cfg.yaml"]).command == "run"
    assert parser.parse_args(["crawl", "http://127.0.0.1:8000"]).command == "crawl"
    assert parser.parse_args(["generate", "pm.json"]).command == "generate"
    assert parser.parse_args(["execute", "suite.py"]).command == "execute"
    assert parser.parse_args(["report", "results.json"]).command == "report"
    assert parser.parse_args(["doctor"]).command == "doctor"
    assert parser.parse_args(["worker", "--once"]).command == "worker"


def test_cli_run_and_staged_subcommands_end_to_end(tmp_path: Path) -> None:
    """Both `autotestai run config.yaml` and staged commands run end-to-end."""
    html_file = tmp_path / "site.html"
    html_file.write_text(
        """<!DOCTYPE html>
<html>
<head><title>CLI Target</title></head>
<body>
  <form>
    <label for="username">Username</label>
    <input id="username" name="username" type="text" required />
    <button id="go-btn" type="submit">Submit</button>
  </form>
</body>
</html>""",
        encoding="utf-8",
    )

    cfg_path = tmp_path / "run.yaml"
    cfg_path.write_text(
        f"""
target: "{html_file.as_uri()}"
max_depth: 0
max_pages: 1
delay_ms: 0
safe_mode: true
provider: "rules"
workers: 1
""",
        encoding="utf-8",
    )
    out_root = tmp_path / "runs"

    exit_code = main(
        ["run", str(cfg_path), "--run-id", "cli_e2e_1", "--output-root", str(out_root)]
    )
    assert exit_code == 0

    run_dir = out_root / "cli_e2e_1"
    assert (run_dir / "page_map.json").is_file()
    assert (run_dir / "ir.json").is_file()
    assert (run_dir / "tests" / "test_generated_suite.py").is_file()
    assert (run_dir / "results.json").is_file()
    assert (run_dir / "reports" / "ExecutionReport.xlsx").is_file()
    assert (run_dir / "reports" / "ExecutionReport.pdf").is_file()

    results_data = json.loads((run_dir / "results.json").read_text(encoding="utf-8"))
    assert results_data["total"] >= 1

    # Also test individual crawl -> generate -> execute -> report subcommands
    assert (
        main(
            [
                "crawl",
                html_file.as_uri(),
                "--run-id",
                "cli_staged_2",
                "--output-root",
                str(out_root),
                "--max-depth",
                "0",
                "--max-pages",
                "1",
            ]
        )
        == 0
    )
    staged_dir = out_root / "cli_staged_2"
    assert (
        main(
            [
                "generate",
                str(staged_dir / "page_map.json"),
                "--run-id",
                "cli_staged_2",
                "--output-root",
                str(out_root),
            ]
        )
        == 0
    )
    assert (
        main(
            [
                "execute",
                str(staged_dir / "tests" / "test_generated_suite.py"),
                "--run-id",
                "cli_staged_2",
                "--output-root",
                str(out_root),
            ]
        )
        == 0
    )
    assert (
        main(
            [
                "report",
                str(staged_dir / "results.json"),
                "--target",
                html_file.as_uri(),
            ]
        )
        == 0
    )
    assert (staged_dir / "reports" / "ExecutionReport.xlsx").is_file()
