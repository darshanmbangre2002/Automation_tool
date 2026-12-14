import os
from pathlib import Path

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
SCREENSHOTS_DIR = OUTPUT_DIR / "screenshots"
REPORTS_DIR = OUTPUT_DIR / "reports"
LOGS_DIR = OUTPUT_DIR / "logs"
GENERATED_TESTS_DIR = OUTPUT_DIR / "generated_tests"

# Ensure directories exist
for path in [OUTPUT_DIR, SCREENSHOTS_DIR, REPORTS_DIR, LOGS_DIR, GENERATED_TESTS_DIR]:
    path.mkdir(parents=True, exist_ok=True)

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

