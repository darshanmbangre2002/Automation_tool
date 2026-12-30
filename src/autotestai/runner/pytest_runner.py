from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

import structlog

from config.settings import OUTPUT_DIR, REPORTS_DIR, SCREENSHOTS_DIR

logger = structlog.get_logger("autotestai.runner")


class PytestRunner:
    """Executes generated Playwright pytest suites with xdist parallelism, retry-once flaky classification, and results.json output."""

    __test__ = False

    def __init__(
        self,
        test_file_path: Path | str,
        parallel: bool = False,
        workers: str | int = "auto",
        run_id: str = "default",
        reports_dir: Path | str | None = None,
        screenshots_dir: Path | str | None = None,
        retry_failed: bool = True,
    ) -> None:
        self.test_file_path = Path(test_file_path)
        self.parallel = parallel
        self.workers = str(workers)
        self.run_id = run_id
        self.retry_failed = retry_failed
        self.reports_dir = Path(reports_dir) if reports_dir else Path(REPORTS_DIR)
        self.screenshots_dir = (
            Path(screenshots_dir) if screenshots_dir else Path(SCREENSHOTS_DIR)
        )
        self.run_dir = self.reports_dir.parent
        self.traces_dir = self.run_dir / "traces"
        self.videos_dir = self.run_dir / "videos"
        self.xml_report_path = self.reports_dir / "report.xml"
        self.retry_xml_report_path = self.reports_dir / "retry_report.xml"
        self.results_json_path = self.run_dir / "results.json"

    def _run_pytest_subprocess(
        self, targets: list[str], xml_path: Path, *, use_parallel: bool
    ) -> subprocess.CompletedProcess[str] | None:
        cmd = [
            sys.executable,
            "-m",
            "pytest",
            *targets,
            f"--junitxml={xml_path}",
        ]
        if use_parallel:
            cmd.extend(["-n", self.workers])

        env = os.environ.copy()
        env["AUTOTESTAI_RUN_ID"] = self.run_id
        logger.info(
            "runner_pytest_start",
            run_id=self.run_id,
            targets=targets,
            parallel=use_parallel,
            workers=self.workers if use_parallel else 1,
        )
        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                check=False,
                env=env,
            )
            logger.info(
                "runner_pytest_done",
                run_id=self.run_id,
                returncode=proc.returncode,
            )
            return proc
        except (OSError, subprocess.SubprocessError) as exc:
            logger.error("runner_pytest_error", run_id=self.run_id, error=str(exc))
            return None

    def _extract_tc_id(self, name: str) -> str:
        match = re.search(r"(TC[A-Za-z0-9]+)", name)
        return match.group(1) if match else "TC000"

    def _resolve_relative_output(self, file_path: Path) -> str:
        for base in (Path(OUTPUT_DIR).resolve(), self.run_dir.resolve()):
            try:
                return file_path.resolve().relative_to(base).as_posix()
            except ValueError:
                continue
        return file_path.name

    def _collect_evidence(self, tc_id: str) -> dict[str, str | None]:
        prefix = f"{self.run_id}_{tc_id}"
        ss_candidates = [
            self.screenshots_dir / f"{prefix}.png",
            self.screenshots_dir / f"{tc_id}.png",
        ]
        screenshot_path = next((p for p in ss_candidates if p.is_file()), None)
        err_file = self.screenshots_dir / f"{prefix}_error.txt"
        trace_file = self.traces_dir / f"{prefix}_trace.zip"
        video_file = self.videos_dir / f"{prefix}.webm"
        console_file = self.traces_dir / f"{prefix}_console.json"
        network_file = self.traces_dir / f"{prefix}_network.json"

        return {
            "screenshot": self._resolve_relative_output(screenshot_path)
            if screenshot_path
            else None,
            "error_file": self._resolve_relative_output(err_file)
            if err_file.is_file()
            else None,
            "trace": self._resolve_relative_output(trace_file)
            if trace_file.is_file()
            else None,
            "video": self._resolve_relative_output(video_file)
            if video_file.is_file()
            else None,
            "console": self._resolve_relative_output(console_file)
            if console_file.is_file()
            else None,
            "network": self._resolve_relative_output(network_file)
            if network_file.is_file()
            else None,
        }

    def _parse_junit_xml(self, xml_path: Path) -> list[dict[str, Any]]:
        if not xml_path.exists():
            return []
        tree = ET.parse(xml_path)
        root = tree.getroot()
        parsed: list[dict[str, Any]] = []
        for testcase in root.findall(".//testcase"):
            name = testcase.get("name", "")
            duration = float(testcase.get("time", 0))
            tc_id = self._extract_tc_id(name)

            status = "Pass"
            error_msg = ""
            skip_reason = None

            failure = testcase.find("failure")
            error = testcase.find("error")
            skipped = testcase.find("skipped")

            if failure is not None:
                status = "Fail"
                error_msg = failure.text or failure.get("message") or ""
            elif error is not None:
                status = "Fail"
                error_msg = error.text or error.get("message") or ""
            elif skipped is not None:
                status = "Skipped"
                skip_reason = (
                    skipped.get("message") or skipped.text or "Skipped"
                ).strip()

            pretty_name = name.replace(f"test_{tc_id}_", "").replace("_", " ").title()
            parsed.append(
                {
                    "id": tc_id,
                    "name": pretty_name,
                    "node_name": name,
                    "status": status,
                    "duration_seconds": duration,
                    "duration": f"{duration:.2f}s",
                    "attempts": 1,
                    "error": error_msg.strip() if error_msg else None,
                    "previous_error": None,
                    "reason": skip_reason,
                }
            )
        return parsed

    def run_tests(self) -> list[dict[str, Any]]:
        """Execute suite, rerun failed tests once to detect flaky tests, and write results.json."""
        self.reports_dir.mkdir(parents=True, exist_ok=True)
        self.run_dir.mkdir(parents=True, exist_ok=True)

        proc = self._run_pytest_subprocess(
            [str(self.test_file_path)],
            self.xml_report_path,
            use_parallel=self.parallel,
        )
        if proc is None:
            return []

        results = self._parse_junit_xml(self.xml_report_path)

        if self.retry_failed:
            failed_nodes = [
                r["node_name"] for r in results if r["status"] == "Fail" and r.get("node_name")
            ]
            if failed_nodes:
                retry_targets = [f"{self.test_file_path}::{n}" for n in failed_nodes]
                self._run_pytest_subprocess(
                    retry_targets,
                    self.retry_xml_report_path,
                    use_parallel=False,
                )
                retry_parsed = {
                    r["node_name"]: r
                    for r in self._parse_junit_xml(self.retry_xml_report_path)
                }
                for item in results:
                    if item["status"] != "Fail":
                        continue
                    retry_item = retry_parsed.get(item["node_name"])
                    if retry_item is None:
                        continue
                    total_dur = float(item["duration_seconds"]) + float(
                        retry_item["duration_seconds"]
                    )
                    item["attempts"] = 2
                    item["duration_seconds"] = total_dur
                    item["duration"] = f"{total_dur:.2f}s"
                    item["previous_error"] = item["error"]
                    if retry_item["status"] == "Pass":
                        item["status"] = "Flaky"
                        item["error"] = None
                    elif retry_item.get("error"):
                        item["error"] = retry_item["error"]

        for item in results:
            evidence = self._collect_evidence(item["id"])
            item["evidence"] = evidence
            item["screenshot"] = (
                evidence["screenshot"] if item["status"] == "Fail" else None
            )

        summary_payload = {
            "run_id": self.run_id,
            "total": len(results),
            "passed": sum(1 for r in results if r["status"] == "Pass"),
            "failed": sum(1 for r in results if r["status"] == "Fail"),
            "flaky": sum(1 for r in results if r["status"] == "Flaky"),
            "skipped": sum(1 for r in results if r["status"] == "Skipped"),
            "results": results,
        }
        self.results_json_path.write_text(
            json.dumps(summary_payload, indent=2), encoding="utf-8"
        )
        return results
