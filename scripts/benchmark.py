from __future__ import annotations

import json
import socket
import subprocess
import sys
import time
import urllib.request
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR / "src") not in sys.path:
    sys.path.insert(0, str(ROOT_DIR / "src"))
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from autotestai.cli import RunConfigYAML, run_pipeline_from_config  # noqa: E402
from fixtures.bugapp import BUG_CATALOG  # noqa: E402


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _wait_ready(url: str, timeout_s: float = 15.0) -> None:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=1.0) as resp:
                if resp.status < 500:
                    return
        except (URLError, HTTPError):
            pass
        time.sleep(0.2)
    raise RuntimeError(f"BugApp server did not become ready at {url} within {timeout_s}s")


def _run_against_mode(*, clean: bool, run_id: str) -> dict[str, Any]:
    port = _free_port()
    base_url = f"http://127.0.0.1:{port}"
    cmd = [
        sys.executable,
        "-m",
        "fixtures.bugapp.app",
        "--host",
        "127.0.0.1",
        "--port",
        str(port),
    ]
    if clean:
        cmd.append("--clean")

    proc = subprocess.Popen(
        cmd,
        cwd=str(ROOT_DIR),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        try:
            _wait_ready(f"{base_url}/", timeout_s=20.0)
        except RuntimeError as exc:
            exit_code = proc.poll()
            err_out = ""
            if exit_code is not None and proc.stderr is not None:
                err_out = proc.stderr.read()
            raise RuntimeError(f"{exc} (proc_exit={exit_code}): {err_out}") from exc
        cfg = RunConfigYAML(
            target=base_url,
            max_depth=2,
            max_pages=20,
            delay_ms=20,
            safe_mode=True,
            provider="rules",
            workers=1,
            retry_failed=False,
            allowlist=["127.0.0.1", "localhost"],
        )
        summary = run_pipeline_from_config(cfg, run_id=run_id)
        ir_cases = {
            c["id"]: c
            for c in json.loads(Path(summary["ir_path"]).read_text(encoding="utf-8")).get("cases", [])
        }
        for res in summary.get("results", []):
            res["ir"] = ir_cases.get(res.get("id", ""), {})
        return summary
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()


def _evaluate_bug_detection(buggy_summary: dict[str, Any]) -> list[dict[str, Any]]:
    results = buggy_summary.get("results", [])

    def _matches(predicate: Any) -> dict[str, Any] | None:
        for res in results:
            if res.get("status") != "Fail":
                continue
            ir = res.get("ir") or {}
            title = str(ir.get("title", res.get("name", ""))).lower()
            page_url = str(ir.get("page_url", "")).lower()
            err = str(res.get("error") or "").lower()
            if predicate(title, page_url, err):
                return res
        return None

    checks = [
        (
            "BUG-01",
            lambda t, p, e: "/register" in p and ("empty_required" in t or "whitespace_only" in t),
        ),
        (
            "BUG-02",
            lambda t, p, e: "/register" in p and "invalid_email" in t,
        ),
        (
            "BUG-03",
            lambda t, p, e: "/search" in p and ("xss" in t or "unescaped xss" in e or "dialog" in e),
        ),
        (
            "BUG-04",
            lambda t, p, e: "/register" in p and "special_chars" in t and ("500" in e or "5xx" in e),
        ),
        (
            "BUG-05",
            lambda t, p, e: ("broken-dashboard-missing" in p or "login-redirect" in p)
            and ("404" in e or "url" in e or "forbidden http status" in e),
        ),
        (
            "BUG-06",
            lambda t, p, e: "/health-status" in p and ("500" in e or "5xx" in e),
        ),
        (
            "BUG-07",
            lambda t, p, e: "/orders" in p and "numeric_negative" in t,
        ),
        (
            "BUG-08",
            lambda t, p, e: "/login" in p and "happy_path" in t and ("password" in e or "url" in e),
        ),
        (
            "BUG-09",
            lambda t, p, e: "/search" in p and ("sqli" in t or "sql error" in e),
        ),
        (
            "BUG-10",
            lambda t, p, e: "/register" in p and "max_length" in t and "bio" in t,
        ),
    ]

    catalog_by_id = {b["id"]: b for b in BUG_CATALOG}
    rows: list[dict[str, Any]] = []
    for bug_id, pred in checks:
        hit = _matches(pred)
        meta = catalog_by_id[bug_id]
        rows.append(
            {
                "bug_id": bug_id,
                "name": meta["name"],
                "route": meta["route"],
                "detected": hit is not None,
                "matched_test_id": hit.get("id") if hit else None,
                "matched_test_name": (hit.get("ir") or {}).get("title") if hit else None,
            }
        )
    return rows


def main() -> int:
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    buggy_run_id = f"bench_buggy_{stamp}"
    clean_run_id = f"bench_clean_{stamp}"

    print("[BENCHMARK] Running AutoTestAI (rules mode) against BugApp (buggy)...")
    buggy_summary = _run_against_mode(clean=False, run_id=buggy_run_id)
    detection_rows = _evaluate_bug_detection(buggy_summary)

    print("[BENCHMARK] Running AutoTestAI (rules mode) against BugApp (--clean)...")
    clean_summary = _run_against_mode(clean=True, run_id=clean_run_id)

    detected_count = sum(1 for r in detection_rows if r["detected"])
    total_bugs = len(BUG_CATALOG)
    recall_pct = (detected_count / total_bugs) * 100.0 if total_bugs else 0.0

    clean_total = int(clean_summary.get("total", 0))
    clean_failures = [
        r for r in clean_summary.get("results", []) if r.get("status") == "Fail"
    ]
    false_failures = len(clean_failures)
    false_failure_pct = (false_failures / clean_total * 100.0) if clean_total else 0.0

    report = {
        "timestamp": datetime.now(UTC).isoformat(),
        "provider": "rules",
        "buggy_run": {
            "run_id": buggy_run_id,
            "total_tests": buggy_summary.get("total", 0),
            "passed": buggy_summary.get("passed", 0),
            "failed": buggy_summary.get("failed", 0),
            "skipped": buggy_summary.get("skipped", 0),
        },
        "clean_run": {
            "run_id": clean_run_id,
            "total_tests": clean_total,
            "passed": clean_summary.get("passed", 0),
            "failed": false_failures,
            "skipped": clean_summary.get("skipped", 0),
            "false_failure_names": [r.get("name") for r in clean_failures],
        },
        "recall": {
            "detected": detected_count,
            "total_seeded_bugs": total_bugs,
            "recall_percent": round(recall_pct, 2),
        },
        "false_failures": false_failures,
        "false_failure_percent": round(false_failure_pct, 2),
        "bug_breakdown": detection_rows,
    }

    out_dir = ROOT_DIR / "docs" / "benchmarks"
    out_dir.mkdir(parents=True, exist_ok=True)
    json_path = out_dir / "phase1_rules_baseline.json"
    md_path = out_dir / "phase1_rules_baseline.md"
    json_path.write_text(json.dumps(report, indent=2), encoding="utf-8")

    md_lines = [
        "# Phase 1 Rules Engine Benchmark Baseline",
        "",
        f"- **Timestamp (UTC):** {report['timestamp']}",
        "- **Provider:** `rules`",
        f"- **Seeded-Bug Recall:** **{detected_count}/{total_bugs} ({recall_pct:.1f}%)**",
        f"- **Clean-Build False Failures:** **{false_failures}/{clean_total} ({false_failure_pct:.1f}%)**",
        "",
        "## Seeded Bug Detection Breakdown",
        "",
        "| Bug ID | Name | Route | Detected | Matched Test |",
        "|---|---|---|---|---|",
    ]
    for row in detection_rows:
        status_txt = "YES" if row["detected"] else "NO"
        matched = (
            f"`{row['matched_test_id']}` ({row['matched_test_name']})"
            if row["detected"]
            else "-"
        )
        md_lines.append(
            f"| {row['bug_id']} | {row['name']} | `{row['route']}` | {status_txt} | {matched} |"
        )
    if clean_failures:
        md_lines.extend(["", "## Clean Build False Failures", ""])
        for cf in clean_failures:
            md_lines.append(f"- `{cf.get('id')}` {cf.get('name')}: {cf.get('error')}")

    md_path.write_text("\n".join(md_lines) + "\n", encoding="utf-8")

    print("")
    print("=== BENCHMARK SUMMARY ===")
    print(f"Seeded-Bug Recall     : {detected_count}/{total_bugs} ({recall_pct:.1f}%)")
    print(f"Clean False Failures  : {false_failures}/{clean_total} ({false_failure_pct:.1f}%)")
    print(f"Saved JSON            : {json_path}")
    print(f"Saved Markdown        : {md_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
