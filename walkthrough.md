# AI-Powered Autonomous Test Automation Platform: Project Overview

This documentation provides an end-to-end overview of the **AI-Powered Autonomous Test Automation Platform**, explaining the system architecture, file structures, components, and how to run and verify the platform.

---

## 1. System Architecture & Workflow

The platform operates as a multi-stage execution pipeline served through a FastAPI backend and a responsive, glassmorphic single-page web UI:

```mermaid
graph TD
    UI[Web UI Dashboard] -->|1. Submit URL & Options| API[FastAPI Server]
    API -->|2. Start Pipeline| Mapper[SiteMapper Crawler]
    Mapper -->|3. Extract URLs| Analyzer[PageAnalyzer DOM Scraper]
    Analyzer -->|4. Analyze Fields & XPaths| TestGen[TestCaseGenerator AI/Rules Engine]
    TestGen -->|5. Design Scenarios| CodeGen[PlaywrightGenerator Compiler]
    CodeGen -->|6. Write pytest File| Runner[TestRunner Pytest Executer]
    Runner -->|7. Run Parallel Browser & Screen Errors| ExcelGen[ExcelReportGenerator]
    Runner -->|8. Save Failures| PDFGen[PDFReportGenerator]
    ExcelGen -->|9. Build charts/links| UI
    PDFGen -->|10. Inline screenshots| UI
```

### The 6 Execution Steps
1. **Site Crawling (`SiteMapper`):** Performs a BFS crawl of the target domain up to a user-specified depth. If login credentials are provided, it performs the login action first and preserves the session cookies for all subsequent subpages.
2. **DOM Schema Extraction (`DOMExtractor` & `PageAnalyzer`):** Dynamically evaluates each page in the browser context to find interactive inputs (textboxes, selects, dropdowns, check/radio triggers, buttons) and maps them to robust, unique XPaths.
3. **AI / Rule-Based Test Design (`TestCaseGenerator`):** Designs valid happy-paths, negative boundary conditions (blank required fields, invalid emails), and security checks (SQL injection, XSS inputs) using an LLM (Gemini/OpenAI) or falls back to an integrated rule-based schema generator.
4. **Test Compiler (`PlaywrightGenerator`):** Writes Python Playwright pytest code from the generated test specifications. Each test case is wrapped in a recovery block that snaps page screenshots upon assertion failures.
5. **Parallel Browser Runner (`TestRunner`):** Runs the pytest suite across multiple threads (using `pytest-xdist`) and outputs a JUnit XML report showing case outcomes and run durations.
6. **Report compilation (`reports/`):** Consolidates the outputs into a stylized Excel worksheet with statistics and clickable failure screenshots, and a PDF document embedding screenshots directly in the analysis.

---

## 2. Directory Structure

```
d:/automation tool/
├── config/
│   └── settings.py          # Directories, timeouts, LLM choices
├── crawler/
│   ├── site_mapper.py       # Async crawling & login session cookies
│   ├── xpath_generator.py   # Injected JavaScript XPath solver
│   ├── dom_extractor.py     # Element parser and label resolver
│   └── page_analyzer.py     # Crawler controller
├── ai_engine/
│   └── testcase_generator.py# Dual-engine (AI / rules) case planner
├── automation/
│   ├── playwright_generator.py # pytest Playwright compiler
│   └── test_runner.py       # Pytest execution & JUnit parser
├── reports/
│   ├── excel_report.py      # Stylized Excel workbook builder
│   └── pdf_report.py        # PDF compiler with inline screenshots
├── static/
│   ├── index.html           # Single-page control panel
│   ├── style.css            # Dark mode glassmorphic styling
│   └── app.js               # Event bindings and UI state poller
├── output/                  # Generated assets folder
│   ├── screenshots/         # Failed test screenshot frames
│   ├── reports/             # Resulting PDF and Excel files
│   └── generated_tests/     # Executable Playwright files
├── app.py                   # FastAPI app router
├── requirements.txt         # Library dependencies
└── .env                     # Default API keys
```

---

## 3. Detailed Component Breakdown

### A. Configuration & Server Setup
*   [settings.py](file:///d:/automation%20tool/config/settings.py): Establishes output paths, defaults, and reads the local `.env` file to register variables (like `GEMINI_API_KEY`) into standard environment slots.
*   [app.py](file:///d:/automation%20tool/app.py): Exposes a Web UI, mounts static assets, registers download routes for Excel/PDF reports, and spins up a background thread when a run begins to keep the API server responsive.

### B. Crawler & DOM Extractor
*   [site_mapper.py](file:///d:/automation%20tool/crawler/site_mapper.py): Uses Playwright Chromium context to log into applications, store session headers, and execute BFS mapping.
*   [xpath_generator.py](file:///d:/automation%20tool/crawler/xpath_generator.py): Injects a JS function into browser pages to determine robust XPaths, prioritizing IDs, unique name fields, placeholders, test-ids, button labels, and falls back to structural paths.
*   [dom_extractor.py](file:///d:/automation%20tool/crawler/dom_extractor.py): Resolves user labels (e.g., placeholder text, aria-labels, parent label text) and returns element details.
*   [page_analyzer.py](file:///d:/automation%20tool/crawler/page_analyzer.py): Runs page navigations, collects metadata, and exports structured Page Map JSONs.

### C. Test Case Planner & Compiler
*   [testcase_generator.py](file:///d:/automation%20tool/ai_engine/testcase_generator.py): Routes test designs. If `GEMINI_API_KEY` or `OPENAI_API_KEY` is provided, it submits DOM schemas to LLM prompts. Otherwise, it triggers the rule-based engine to generate Happy Paths, missing values, bad emails, SQLi, and XSS cases.
*   [playwright_generator.py](file:///d:/automation%20tool/automation/playwright_generator.py): Compiles JSON case files into Python `pytest` code using standard Playwright commands (`fill()`, `click()`, `select_option()`). Each test function wraps assertions in a try-except block that saves failure screenshots to `output/screenshots/<TC_ID>.png`.

### D. Runner & Reports
*   [test_runner.py](file:///d:/automation%20tool/automation/test_runner.py): Initiates pytest runs (adding `-n` for parallel CPU threading). It compiles a JUnit XML result, parses it to extract test status/durations, and resolves matching screenshot files.
*   [excel_report.py](file:///d:/automation%20tool/reports/excel_report.py): Styles openpyxl sheets. Sheet 1 displays statistics (Total, Pass, Fail, Pass Percentage) and metadata. Sheet 2 is a color-coded details grid containing clickable local hyperlinks to captured screenshot paths.
*   [pdf_report.py](file:///d:/automation%20tool/reports/pdf_report.py): Generates an execution report using `fpdf2`. Failed tests list the error details and embed the failure screenshots directly inline.

---

## 4. How to Run the Platform

### Step 1: Install Dependencies
Run the installation (we already completed this in the workspace):
```bash
python -m pip install -r requirements.txt
```

### Step 2: Install Playwright Browsers
Install the default Chromium browser instance (currently running in the background):
```bash
python -m playwright install chromium
```

### Step 3: Run the Server
Launch the server from the project directory:
```bash
python app.py
```

### Step 4: Open the Dashboard
Open your web browser and navigate to:
```
http://127.0.0.1:8000
```
Enter a URL (e.g., `https://the-internet.herokuapp.com/login`), configure depth/login details if needed, select your preferred engine (Gemini AI uses the key saved in `.env` automatically), and click **Start Autonomous Run**. Review logs, maps, test code, and execution tables in real-time, and download your final reports!
