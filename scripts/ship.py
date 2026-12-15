#!/usr/bin/env python3
"""Cross-platform quality gate, secret scan, commit, rebase, and push helper."""

from __future__ import annotations

import argparse
import os
import re
import shutil
import socket
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlparse

EXPECTED_BRANCH = "main"
EXPECTED_ORIGIN = "https://github.com/darshanmbangre2002/Automation_tool.git"
CONVENTIONAL_COMMIT_RE = re.compile(
    r"^(feat|fix|chore|docs|refactor|test|ci|build|perf|style|revert)"
    r"(\([a-zA-Z0-9_.\-/]+\))?!?: .+"
)

# Built from parts to avoid self-matching during secret scans.
SECRET_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    (
        "Private key block",
        re.compile("-----BEGIN " + "(?:RSA |EC |DSA |OPENSSH |PGP )?PRIVATE KEY-----"),
    ),
    ("Google/Gemini API key", re.compile("AIza" + "[0-9A-Za-z_-]{35}")),
    ("Google/Gemini token", re.compile(r"AQ\." + "[0-9A-Za-z_-]{20,}")),
    (
        "OpenAI/Anthropic/Stripe key",
        re.compile("sk-" + "(?:proj-|ant-|live_|test_)?[0-9A-Za-z_-]{20,}"),
    ),
    ("Groq API key", re.compile("gsk_" + "[0-9A-Za-z]{20,}")),
    (
        "GitHub token",
        re.compile("(?:ghp|gho|ghu|ghs|ghr)_" + "[0-9A-Za-z]{30,}"),
    ),
    ("GitHub fine-grained PAT", re.compile("github_pat_" + "[0-9A-Za-z_]{20,}")),
    ("AWS access key ID", re.compile("AKIA" + "[0-9A-Z]{16}")),
    ("Slack token", re.compile("xox" + "[baprs]-[0-9A-Za-z-]{10,}")),
]

FORBIDDEN_EXTS = {".db", ".sqlite", ".sqlite3", ".pem", ".key"}


def run_cmd(
    args: list[str],
    *,
    cwd: Path,
    capture: bool = True,
    check: bool = True,
) -> subprocess.CompletedProcess[str]:
    """Run a command without a shell and return the CompletedProcess."""
    return subprocess.run(
        args,
        cwd=str(cwd),
        text=True,
        capture_output=capture,
        check=check,
    )


def fail(message: str) -> None:
    """Print an error loudly and exit with status 1."""
    print(f"\n[SHIP ERROR] {message}", file=sys.stderr)
    sys.exit(1)


def find_repo_root() -> Path:
    """Return the Git repository root using pathlib."""
    proc = run_cmd(["git", "rev-parse", "--show-toplevel"], cwd=Path.cwd(), check=False)
    if proc.returncode != 0:
        fail(f"Not inside a git repository: {proc.stderr.strip()}")
    return Path(proc.stdout.strip()).resolve()


def check_branch_and_origin(repo_root: Path) -> None:
    """Verify current branch is main and origin matches the expected URL."""
    branch_proc = run_cmd(
        ["git", "rev-parse", "--abbrev-ref", "HEAD"], cwd=repo_root, check=False
    )
    if branch_proc.returncode != 0:
        fail(f"Could not determine current branch: {branch_proc.stderr.strip()}")
    branch = branch_proc.stdout.strip()
    if branch != EXPECTED_BRANCH:
        fail(f"Must be on branch '{EXPECTED_BRANCH}', found '{branch}'.")

    origin_proc = run_cmd(
        ["git", "remote", "get-url", "origin"], cwd=repo_root, check=False
    )
    if origin_proc.returncode != 0:
        fail(f"Remote 'origin' is not configured: {origin_proc.stderr.strip()}")
    origin_url = origin_proc.stdout.strip()
    if origin_url != EXPECTED_ORIGIN:
        fail(f"Remote 'origin' must be '{EXPECTED_ORIGIN}', found '{origin_url}'.")


def find_python_tool(tool_name: str) -> list[str] | None:
    """Resolve a Python CLI tool in the current interpreter or PATH."""
    probe = subprocess.run(
        [sys.executable, "-m", tool_name, "--version"],
        capture_output=True,
        text=True,
        check=False,
    )
    if probe.returncode == 0:
        return [sys.executable, "-m", tool_name]
    exe = shutil.which(tool_name)
    if exe:
        return [exe]
    return None


def is_ruff_configured(repo_root: Path) -> bool:
    """Return True if ruff config files exist in the repository."""
    if (repo_root / "ruff.toml").exists() or (repo_root / ".ruff.toml").exists():
        return True
    pyproject = repo_root / "pyproject.toml"
    if pyproject.exists():
        return "[tool.ruff" in pyproject.read_text(encoding="utf-8", errors="ignore")
    return False


def is_pytest_configured(repo_root: Path) -> bool:
    """Return True if pytest tests or config exist in the repository."""
    if (repo_root / "tests").is_dir():
        return True
    pyproject = repo_root / "pyproject.toml"
    if pyproject.exists():
        return "[tool.pytest" in pyproject.read_text(encoding="utf-8", errors="ignore")
    return False


def is_mypy_configured(repo_root: Path) -> bool:
    """Return True if packages/core and mypy configuration exist."""
    if not (repo_root / "packages" / "core").is_dir():
        return False
    if (repo_root / "mypy.ini").exists():
        return True
    pyproject = repo_root / "pyproject.toml"
    if pyproject.exists():
        return "[tool.mypy" in pyproject.read_text(encoding="utf-8", errors="ignore")
    return False


def read_env_value(repo_root: Path, key: str) -> str | None:
    """Read an environment variable from os.environ or .env without logging it."""
    if key in os.environ and os.environ[key].strip():
        return os.environ[key].strip()
    env_file = repo_root / ".env"
    if not env_file.exists():
        return None
    for raw_line in env_file.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        if k.strip() == key and v.strip():
            return v.strip()
    return None


def is_database_reachable(repo_root: Path) -> bool:
    """Check whether the configured MySQL test/app database accepts TCP connections."""
    db_url = read_env_value(repo_root, "TEST_DATABASE_URL") or read_env_value(
        repo_root, "DATABASE_URL"
    )
    if not db_url:
        return False
    parsed = urlparse(db_url)
    host = parsed.hostname
    if not host:
        return False
    port = parsed.port or 3306
    try:
        with socket.create_connection((host, port), timeout=2.0):
            return True
    except OSError:
        return False


def run_quality_gates(repo_root: Path) -> None:
    """Run ruff, mypy (when packages/core exists), and pytest."""
    # 1. ruff
    ruff_cmd = find_python_tool("ruff")
    if not is_ruff_configured(repo_root):
        print("[SKIP] ruff is not configured yet.")
    elif ruff_cmd is None:
        fail("ruff is configured in the repo, but the 'ruff' package is not installed.")
    else:
        print("[GATE] Running ruff check .")
        proc = run_cmd([*ruff_cmd, "check", "."], cwd=repo_root, capture=False, check=False)
        if proc.returncode != 0:
            fail("ruff check failed. Fix lint issues before shipping.")

    # 2. mypy on packages/core and src/autotestai (when present)
    if is_mypy_configured(repo_root):
        mypy_cmd = find_python_tool("mypy")
        if mypy_cmd is None:
            fail("mypy is configured for packages/core, but 'mypy' is not installed.")
        mypy_targets = ["packages/core"]
        if (repo_root / "src" / "autotestai").is_dir():
            mypy_targets.append("src/autotestai")
        print(f"[GATE] Running mypy {' '.join(mypy_targets)}")
        proc = run_cmd(
            [*mypy_cmd, *mypy_targets], cwd=repo_root, capture=False, check=False
        )
        if proc.returncode != 0:
            fail("mypy failed.")

    # 3. pytest
    pytest_cmd = find_python_tool("pytest")
    if not is_pytest_configured(repo_root):
        print("[SKIP] pytest is not configured yet (no tests/ directory or pytest config).")
        return
    if pytest_cmd is None:
        fail("pytest is configured, but 'pytest' is not installed.")

    db_reachable = is_database_reachable(repo_root)
    cmd = [*pytest_cmd]
    pyproject = repo_root / "pyproject.toml"
    has_pytest_cfg = pyproject.exists() and "[tool.pytest" in pyproject.read_text(
        encoding="utf-8", errors="ignore"
    )
    if not has_pytest_cfg and (repo_root / "tests").is_dir():
        cmd.append("tests")
    if not db_reachable:
        print(
            "\n"
            + "=" * 72
            + "\nWARNING: Database is unreachable or not configured."
            + "\nRunning ONLY tests not marked 'db' — db tests did NOT run!"
            + "\n"
            + "=" * 72
        )
        cmd.extend(["-m", "not db"])
    else:
        print("[GATE] Database reachable. Running full pytest suite.")

    proc = run_cmd(cmd, cwd=repo_root, capture=False, check=False)
    if proc.returncode != 0:
        fail(f"pytest failed with exit code {proc.returncode}.")


def is_forbidden_path(rel_path: str) -> str | None:
    """Return a reason string if rel_path must never be committed."""
    normalized = rel_path.replace("\\", "/")
    path_obj = Path(normalized)
    name = path_obj.name

    if name == ".env" or (name.startswith(".env.") and name != ".env.example"):
        return f"Forbidden environment file: {normalized}"
    if "storage_state" in name.lower():
        return f"Forbidden Playwright storage_state artifact: {normalized}"
    if normalized == "output" or normalized.startswith("output/"):
        return f"Forbidden runtime output path: {normalized}"
    if path_obj.suffix.lower() in FORBIDDEN_EXTS:
        return f"Forbidden database/key file extension: {normalized}"
    return None


def scan_staged_for_secrets(repo_root: Path) -> None:
    """Stage changes, inspect staged paths and diff for secrets, and fail loudly on hits."""
    run_cmd(["git", "add", "-A"], cwd=repo_root, capture=False)

    names_proc = run_cmd(
        ["git", "diff", "--cached", "--name-only"], cwd=repo_root, check=True
    )
    staged_files = [line.strip() for line in names_proc.stdout.splitlines() if line.strip()]
    if not staged_files:
        fail("Nothing staged to commit.")

    violations: list[str] = []
    for rel_path in staged_files:
        reason = is_forbidden_path(rel_path)
        if reason:
            violations.append(reason)

    diff_proc = run_cmd(
        ["git", "diff", "--cached", "--unified=0", "--no-color"],
        cwd=repo_root,
        check=False,
    )
    current_file = "<unknown>"
    for line in diff_proc.stdout.splitlines():
        if line.startswith("+++ b/"):
            current_file = line[6:].strip()
            continue
        if not line.startswith("+") or line.startswith("+++"):
            continue
        added_content = line[1:]
        for label, pattern in SECRET_PATTERNS:
            if pattern.search(added_content):
                violations.append(f"{label} detected in staged diff of {current_file}")

    if violations:
        run_cmd(["git", "reset"], cwd=repo_root, capture=False, check=False)
        details = "\n  - ".join(violations)
        fail(f"Secret scan blocked commit (all changes unstaged):\n  - {details}")


def commit_rebase_and_push(repo_root: Path, message: str) -> str:
    """Commit staged changes, rebase onto origin/main, push, and return short SHA."""
    commit_proc = run_cmd(["git", "commit", "-m", message], cwd=repo_root, check=False)
    if commit_proc.returncode != 0:
        fail(f"git commit failed:\n{commit_proc.stdout}\n{commit_proc.stderr}")

    rebase_proc = run_cmd(
        ["git", "pull", "--rebase", "origin", EXPECTED_BRANCH],
        cwd=repo_root,
        capture=False,
        check=False,
    )
    if rebase_proc.returncode != 0:
        fail("git pull --rebase origin main failed. Resolve conflicts manually.")

    push_proc = run_cmd(
        ["git", "push", "origin", EXPECTED_BRANCH],
        cwd=repo_root,
        check=False,
    )
    if push_proc.returncode != 0:
        print("[WARN] Initial git push failed; running git pull --rebase and retrying once...")
        retry_rebase = run_cmd(
            ["git", "pull", "--rebase", "origin", EXPECTED_BRANCH],
            cwd=repo_root,
            capture=False,
            check=False,
        )
        if retry_rebase.returncode != 0:
            fail("Retry pull --rebase failed after push error.")
        retry_push = run_cmd(
            ["git", "push", "origin", EXPECTED_BRANCH],
            cwd=repo_root,
            check=False,
        )
        if retry_push.returncode != 0:
            fail(
                "git push origin main failed after retry:\n"
                f"{retry_push.stdout}\n{retry_push.stderr}"
            )

    sha_proc = run_cmd(["git", "rev-parse", "--short", "HEAD"], cwd=repo_root, check=True)
    return sha_proc.stdout.strip()


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run quality gates, scan for secrets, commit, rebase, and push to origin/main."
    )
    parser.add_argument("message", help="Conventional Commit message, e.g. 'feat(core): add oracle'")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv if argv is not None else sys.argv[1:])
    message = args.message.strip()
    if not CONVENTIONAL_COMMIT_RE.match(message):
        fail(
            "Commit message must follow Conventional Commits "
            "(e.g. 'feat(crawler): analyze every visited page')."
        )

    repo_root = find_repo_root()
    check_branch_and_origin(repo_root)
    run_quality_gates(repo_root)
    scan_staged_for_secrets(repo_root)
    short_sha = commit_rebase_and_push(repo_root, message)
    print(f"[SHIPPED] {short_sha} -> {EXPECTED_BRANCH} ({message})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
    