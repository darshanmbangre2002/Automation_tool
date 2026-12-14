# AI-Powered Autonomous Test Automation Platform

This project implements an AI-Powered Autonomous Test Automation Platform. It crawls web pages, extracts interactive elements, generates robust XPaths, uses AI (or a smart rule-based system as a fallback) to design test scenarios/cases, generates fully working Playwright Python code, executes the tests in parallel, takes screenshots of errors, and outputs downloadable Excel, PDF, and interactive HTML dashboards.

## User Review Required

> [!IMPORTANT]
> The platform runs Python Playwright tests locally. You will need to install the dependencies in `requirements.txt` and run `playwright install` to set up browser binaries (Chromium, Firefox, WebKit) on your system. We will guide you through this setup.
> 
> The platform works in two modes:
> 1. **Rule-Based Engine (Default):** Runs immediately without any API keys. It automatically generates input boundary checks, special characters, empty fields, and basic security tests.
> 2. **AI-Powered Engine:** If you provide a Gemini or OpenAI API key in the UI settings, it will use LLM capabilities to generate custom workflow test scenarios (e.g. end-to-end multi-page logic, industry-specific validation rules).

## Proposed Changes

We will create the project inside `d:\automation tool` with the following structure:

### Backend Structure

#### [NEW] [settings.py](file:///d:/automation%20tool/config/settings.py)
Global configuration variables, default test scopes, paths, and API settings.

#### [NEW] [site_mapper.py](file:///d:/automation%20tool/crawler/site_mapper.py)
Crawls the target site using Playwright and BeautifulSoup to build a navigation sitemap within the same domain.

#### [NEW] [xpath_generator.py](file:///d:/automation%20tool/crawler/xpath_generator.py)
Utility to generate unique, robust, and readable XPaths for interactive page elements (IDs, names, labels, aria attributes, classes, etc.).

#### [NEW] [dom_extractor.py](file:///d:/automation%20tool/crawler/dom_extractor.py)
Extracts input fields, textareas, selects, checkboxes, radio buttons, buttons, and error popups/messages.

#### [NEW] [page_analyzer.py](file:///d:/automation%20tool/crawler/page_analyzer.py)
Orchestrates crawler execution, loading pages, extracting interactive structures, and exporting them as a clean page map JSON.

#### [NEW] [testcase_generator.py](file:///d:/automation%20tool/ai_engine/testcase_generator.py)
Generates test scenarios and validation rules. It parses the page map and generates JSON specifications for test cases using LLMs (Gemini/OpenAI) or rule-based fallback logic.

#### [NEW] [playwright_generator.py](file:///d:/automation%20tool/automation/playwright_generator.py)
Compiles test cases and page maps into executable Python Pytest code using the Playwright API.

#### [NEW] [test_runner.py](file:///d:/automation%20tool/automation/test_runner.py)
Executes generated tests in parallel (using `pytest` and `pytest-xdist` or standard parallel subprocess runner), capturing live outputs, screenshots, and logs.

#### [NEW] [excel_report.py](file:///d:/automation%20tool/reports/excel_report.py)
Builds a professional Excel report utilizing `pandas` and `openpyxl` with charts, statistics, and embedded screenshots/hyperlinks.

#### [NEW] [pdf_report.py](file:///d:/automation%20tool/reports/pdf_report.py)
Generates a downloadable PDF execution summary report.

#### [NEW] [app.py](file:///d:/automation%20tool/app.py)
FastAPI or Flask web server that handles API endpoints (crawling, code generation, running, downloading reports) and serves static web UI assets.

### Frontend Web UI (Glassmorphic Interface)

We will serve a highly polished single-page interface using HTML, Vanilla CSS, and JavaScript.

#### [NEW] [index.html](file:///d:/automation%20tool/static/index.html)
Main HTML page containing layout structures, Google Fonts (`Inter` and `Outfit`), configuration panels, progress tracker, and dashboard components.

#### [NEW] [style.css](file:///d:/automation%20tool/static/style.css)
Sleek dark mode theme with glassmorphic cards, harmonized HSL neon-accent colors (indigo, cyan, emerald), glowing buttons, custom inputs, scrollbars, and keyframe animations.

#### [NEW] [app.js](file:///d:/automation%20tool/static/app.js)
Frontend logic that manages real-time status updates, tab navigation, tree views for DOM layouts, code rendering, and triggering/downloading reports.

## Verification Plan

### Automated Verification
We will run:
1. `pip install -r requirements.txt` followed by `playwright install`.
2. Start the web server: `python app.py`.
3. Open a browser to the localhost address and run a crawl against a test page or standard form website to verify end-to-end execution.

### Manual Verification
- Verify generated Playwright python files in `output/generated_tests/`.
- Verify the Excel report is generated in `output/reports/` with screenshot links.
- Verify screenshots are successfully captured inside `output/screenshots/` on assertion failure.
- Open the Excel sheet to ensure styling and formatting match professional standards.
