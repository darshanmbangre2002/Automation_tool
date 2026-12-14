from __future__ import annotations

import json
import logging
import os
import re
from typing import Any
from urllib.parse import urlparse

from config.safety import element_destructive_reason
from config.settings import DEFAULT_AI_PROVIDER, GEMINI_MODEL, OPENAI_MODEL

logger = logging.getLogger("TestCaseGenerator")


def urlparse_path(url: str) -> str:
    parsed = urlparse(url)
    return parsed.path if parsed.path else "/"


class TestCaseGenerator:
    """Designs test cases from a crawled page map via rules or optional LLM providers."""

    __test__ = False

    def __init__(
        self,
        page_map: dict[str, dict[str, Any]],
        api_key: str | None = None,
        provider: str = DEFAULT_AI_PROVIDER,
        safe_mode: bool = True,
    ) -> None:
        self.page_map = page_map
        self.provider = provider.lower()
        self.safe_mode = safe_mode

        if not api_key:
            if self.provider == "gemini":
                self.api_key = os.getenv("GEMINI_API_KEY")
            elif self.provider == "openai":
                self.api_key = os.getenv("OPENAI_API_KEY")
            else:
                self.api_key = None
        else:
            self.api_key = api_key

    def generate_tests(self) -> list[dict[str, Any]]:
        """Route test generation to the configured engine, falling back to rules."""
        if self.provider in {"gemini", "openai"} and self.api_key:
            try:
                if self.provider == "gemini":
                    return self._generate_ai_gemini()
                return self._generate_ai_openai()
            except Exception as exc:  # noqa: BLE001 — fallback to deterministic rules
                logger.error(
                    "AI Test Generation failed (%s). Falling back to Rule-Based Engine.",
                    exc,
                )
                return self._generate_rules_based()
        logger.info("Using Rule-Based Test Generation Engine.")
        return self._generate_rules_based()

    def _generate_rules_based(self) -> list[dict[str, Any]]:
        """Deterministic rule-based test case generator with concrete assertion oracles."""
        test_cases: list[dict[str, Any]] = []
        tc_counter = 1

        for url, page_data in self.page_map.items():
            page_name = page_data.get("page_name", "Page")
            elements = page_data.get("elements", [])

            inputs = [el for el in elements if el["type"] not in ("button", "submit")]
            buttons = [el for el in elements if el["type"] == "button"]

            if not inputs and not buttons:
                load_assertions: list[dict[str, str]] = [
                    {
                        "type": "no_5xx",
                        "value": "",
                        "description": "Verify no HTTP 5xx responses occur on load",
                    },
                    {
                        "type": "no_console_errors",
                        "value": "",
                        "description": "Verify no browser console errors occur on load",
                    },
                ]
                path_part = urlparse_path(url)
                if path_part and path_part != "/":
                    load_assertions.append(
                        {
                            "type": "url_contains",
                            "value": path_part,
                            "description": "Verify expected path in URL",
                        }
                    )
                test_cases.append(
                    {
                        "id": f"TC{tc_counter:03d}",
                        "name": f"verify_load_{self._clean_name(page_name)}",
                        "page_url": url,
                        "description": f"Verify that {page_name} loads without HTTP 5xx or console errors.",
                        "actions": [
                            {
                                "type": "navigate",
                                "xpath": "",
                                "value": url,
                                "label": f"Navigate to {page_name}",
                            }
                        ],
                        "assertions": load_assertions,
                    }
                )
                tc_counter += 1
                continue

            # 1. Happy Path: fill all fields with valid values and submit
            happy_actions: list[dict[str, Any]] = [
                {
                    "type": "navigate",
                    "xpath": "",
                    "value": url,
                    "label": f"Navigate to {page_name}",
                }
            ]
            for inp in inputs:
                val = self._get_valid_mock_value(inp)
                if val is not None:
                    happy_actions.append(
                        {
                            "type": "fill"
                            if inp["type"] not in ("checkbox", "radio", "select")
                            else inp["type"],
                            "xpath": inp["xpath"],
                            "value": val,
                            "label": f"Fill {inp['labelText']}",
                        }
                    )

            submit_btn = self._find_submit_button(buttons)
            if submit_btn:
                happy_actions.append(
                    {
                        "type": "click",
                        "xpath": submit_btn["xpath"],
                        "value": "",
                        "label": f"Click {submit_btn['labelText']}",
                        "target_element": submit_btn,
                    }
                )

            test_cases.append(
                {
                    "id": f"TC{tc_counter:03d}",
                    "name": f"happy_path_{self._clean_name(page_name)}",
                    "page_url": url,
                    "description": f"Happy path for {page_name}: fill all inputs and submit.",
                    "actions": happy_actions,
                    "assertions": [
                        {
                            "type": "no_5xx",
                            "value": "",
                            "description": "Verify no HTTP 5xx responses occur",
                        },
                        {
                            "type": "no_console_errors",
                            "value": "",
                            "description": "Verify no browser console errors occur",
                        },
                    ],
                }
            )
            tc_counter += 1

            # 2. Negative/Validation Cases for Required Fields
            for inp in inputs:
                if (
                    inp.get("required")
                    or "required" in inp.get("placeholder", "").lower()
                    or "required" in inp.get("labelText", "").lower()
                ):
                    neg_actions: list[dict[str, Any]] = [
                        {
                            "type": "navigate",
                            "xpath": "",
                            "value": url,
                            "label": f"Navigate to {page_name}",
                        }
                    ]
                    for inner_inp in inputs:
                        if inner_inp["xpath"] == inp["xpath"]:
                            continue
                        val = self._get_valid_mock_value(inner_inp)
                        if val is not None:
                            neg_actions.append(
                                {
                                    "type": "fill"
                                    if inner_inp["type"]
                                    not in ("checkbox", "radio", "select")
                                    else inner_inp["type"],
                                    "xpath": inner_inp["xpath"],
                                    "value": val,
                                    "label": f"Fill {inner_inp['labelText']}",
                                }
                            )
                    if submit_btn:
                        neg_actions.append(
                            {
                                "type": "click",
                                "xpath": submit_btn["xpath"],
                                "value": "",
                                "label": f"Click {submit_btn['labelText']}",
                            }
                        )

                    test_cases.append(
                        {
                            "id": f"TC{tc_counter:03d}",
                            "name": (
                                f"blank_required_{self._clean_name(inp['labelText'])}"
                                f"_{self._clean_name(page_name)}"
                            ),
                            "page_url": url,
                            "description": f"Negative test: Leave required field '{inp['labelText']}' blank.",
                            "actions": neg_actions,
                            "assertions": [
                                {
                                    "type": "inline_validation",
                                    "value": inp["xpath"],
                                    "description": f"Verify inline validation near '{inp['labelText']}'",
                                },
                                {
                                    "type": "no_5xx",
                                    "value": "",
                                    "description": "Verify no HTTP 5xx responses occur",
                                },
                            ],
                        }
                    )
                    tc_counter += 1

            # 3. Validation Cases for Email Inputs
            for inp in inputs:
                if (
                    inp["type"] == "email"
                    or "email" in inp["name"].lower()
                    or "email" in inp["labelText"].lower()
                ):
                    email_actions: list[dict[str, Any]] = [
                        {
                            "type": "navigate",
                            "xpath": "",
                            "value": url,
                            "label": f"Navigate to {page_name}",
                        },
                        {
                            "type": "fill",
                            "xpath": inp["xpath"],
                            "value": "invalid-email-format",
                            "label": "Fill invalid email",
                        },
                    ]
                    if submit_btn:
                        email_actions.append(
                            {
                                "type": "click",
                                "xpath": submit_btn["xpath"],
                                "value": "",
                                "label": "Submit",
                            }
                        )

                    test_cases.append(
                        {
                            "id": f"TC{tc_counter:03d}",
                            "name": f"invalid_email_{self._clean_name(page_name)}",
                            "page_url": url,
                            "description": f"Boundary/Validation test: Enter invalid email format in {inp['labelText']}.",
                            "actions": email_actions,
                            "assertions": [
                                {
                                    "type": "inline_validation",
                                    "value": inp["xpath"],
                                    "description": "Verify inline validation error near email field",
                                },
                                {
                                    "type": "no_5xx",
                                    "value": "",
                                    "description": "Verify no HTTP 5xx responses occur",
                                },
                            ],
                        }
                    )
                    tc_counter += 1

            # 4. Security Cases (SQL Injection and XSS Payload Validation)
            text_inputs = [
                inp for inp in inputs if inp["type"] in ("text", "search", "textarea")
            ]
            if text_inputs:
                target_inp = text_inputs[0]

                sqli_actions: list[dict[str, Any]] = [
                    {
                        "type": "navigate",
                        "xpath": "",
                        "value": url,
                        "label": f"Navigate to {page_name}",
                    },
                    {
                        "type": "fill",
                        "xpath": target_inp["xpath"],
                        "value": "' OR '1'='1",
                        "label": "Inject SQL payload",
                    },
                ]
                if submit_btn:
                    sqli_actions.append(
                        {
                            "type": "click",
                            "xpath": submit_btn["xpath"],
                            "value": "",
                            "label": "Submit",
                        }
                    )

                test_cases.append(
                    {
                        "id": f"TC{tc_counter:03d}",
                        "name": f"security_sqli_{self._clean_name(page_name)}",
                        "page_url": url,
                        "description": f"Security test: Inject SQL payload into '{target_inp['labelText']}'.",
                        "actions": sqli_actions,
                        "assertions": [
                            {
                                "type": "element_hidden",
                                "value": "//*[contains(text(), 'SQL Error')]",
                                "description": "Ensure no database errors leak in elements",
                            },
                            {
                                "type": "no_5xx",
                                "value": "",
                                "description": "Verify no HTTP 5xx responses occur",
                            },
                        ],
                    }
                )
                tc_counter += 1

                xss_actions: list[dict[str, Any]] = [
                    {
                        "type": "navigate",
                        "xpath": "",
                        "value": url,
                        "label": f"Navigate to {page_name}",
                    },
                    {
                        "type": "fill",
                        "xpath": target_inp["xpath"],
                        "value": "<script>alert('xss')</script>",
                        "label": "Inject XSS payload",
                    },
                ]
                if submit_btn:
                    xss_actions.append(
                        {
                            "type": "click",
                            "xpath": submit_btn["xpath"],
                            "value": "",
                            "label": "Submit",
                        }
                    )

                test_cases.append(
                    {
                        "id": f"TC{tc_counter:03d}",
                        "name": f"security_xss_{self._clean_name(page_name)}",
                        "page_url": url,
                        "description": f"Security test: Inject Cross-Site Scripting (XSS) payload into '{target_inp['labelText']}'.",
                        "actions": xss_actions,
                        "assertions": [
                            {
                                "type": "element_hidden",
                                "value": "//*[contains(text(), '<script>')]",
                                "description": "Verify XSS input is sanitized",
                            },
                            {
                                "type": "no_5xx",
                                "value": "",
                                "description": "Verify no HTTP 5xx responses occur",
                            },
                        ],
                    }
                )
                tc_counter += 1

            # 5. Safe-mode records for any destructive buttons left unclicked
            if self.safe_mode:
                for btn in buttons:
                    reason = element_destructive_reason(btn)
                    if reason:
                        test_cases.append(
                            {
                                "id": f"TC{tc_counter:03d}",
                                "name": f"skipped_unsafe_{self._clean_name(btn['labelText'])}_{self._clean_name(page_name)}",
                                "page_url": url,
                                "description": reason,
                                "skip_reason": reason,
                                "actions": [],
                                "assertions": [],
                            }
                        )
                        tc_counter += 1

        return test_cases

    def _generate_ai_gemini(self) -> list[dict[str, Any]]:
        """Use Gemini API to generate scenarios."""
        import google.generativeai as genai

        genai.configure(api_key=self.api_key)
        prompt = self._build_ai_prompt()
        system_instruction = (
            "You are a senior QA automation engineer. Output clean, valid JSON only."
        )

        try:
            model = genai.GenerativeModel(
                model_name=GEMINI_MODEL,
                system_instruction=system_instruction,
            )
            response = model.generate_content(
                prompt,
                generation_config={"response_mime_type": "application/json"},
            )
            data = json.loads(response.text)
            return data.get("test_cases", [])
        except Exception as exc:
            logger.error("Gemini API call execution error: %s", exc)
            raise

    def _generate_ai_openai(self) -> list[dict[str, Any]]:
        """Use OpenAI API to generate scenarios."""
        from openai import OpenAI

        prompt = self._build_ai_prompt()

        try:
            client = OpenAI(api_key=self.api_key)
            completion = client.chat.completions.create(
                model=OPENAI_MODEL,
                messages=[
                    {
                        "role": "system",
                        "content": "You are a senior QA automation engineer. Output clean, valid JSON only.",
                    },
                    {"role": "user", "content": prompt},
                ],
                max_tokens=4000,
                response_format={"type": "json_object"},
            )
            content = completion.choices[0].message.content or "{}"
            data = json.loads(content)
            return data.get("test_cases", [])
        except Exception as exc:
            logger.error("OpenAI API call execution error: %s", exc)
            raise

    def _build_ai_prompt(self) -> str:
        """Construct prompt containing DOM schemas."""
        return f"""
You are an expert QA Automation System. Analyze this page schema mapping (crawled forms and buttons) and generate standard test cases.
Test cases must be represented as a JSON array named "test_cases".

Each test case MUST follow this schema structure:
{{
  "id": "TC001",
  "name": "snake_case_test_case_name",
  "page_url": "http://example.com/url_where_test_starts",
  "description": "Short explanation of the test scenario",
  "actions": [
    {{
      "type": "navigate" | "fill" | "click" | "check" | "uncheck" | "select",
      "xpath": "element xpath or empty string",
      "value": "text to fill or select value",
      "label": "Human readable action name"
    }}
  ],
  "assertions": [
    {{
      "type": "url_contains" | "element_visible" | "text_visible" | "element_hidden" | "inline_validation" | "no_5xx" | "no_console_errors",
      "value": "string or xpath target",
      "description": "Validation criteria description"
    }}
  ]
}}

Here is the Page DOM Map:
{json.dumps(self.page_map, indent=2)}

Output ONLY valid JSON containing the "test_cases" key matching the specified schema. No markdown wrapping.
"""

    def _clean_name(self, text: str) -> str:
        cleaned = re.sub(r"[^a-zA-Z0-9\s_]", "", text)
        cleaned = cleaned.replace(" ", "_").lower()
        return cleaned or "field"

    def _get_valid_mock_value(self, input_el: dict[str, Any]) -> str | None:
        """Return typical valid inputs for form fields."""
        t = input_el["type"].lower()
        name = input_el["name"].lower()
        lbl = input_el["labelText"].lower()

        if t == "date" or "date" in name or "date" in lbl:
            return "2026-06-01"
        if t == "email" or "email" in name or "email" in lbl:
            return "user@example.com"
        if t == "password" or "password" in name or "password" in lbl:
            return "SafePassword123!"
        if t == "tel" or "phone" in name or "phone" in lbl or "tel" in name:
            return "+15555551234"
        if t == "number" or "age" in name or "quantity" in name or "count" in name:
            return "5"
        if t == "select" and input_el.get("options"):
            non_empty = [
                opt for opt in input_el["options"] if str(opt.get("value", "")).strip()
            ]
            chosen = non_empty[0] if non_empty else input_el["options"][0]
            return str(chosen.get("value", ""))
        if t in ("checkbox", "radio"):
            return "check"
        return "Test Value"

    def _find_submit_button(
        self, buttons: list[dict[str, Any]]
    ) -> dict[str, Any] | None:
        """Find the primary non-destructive submit button."""
        safe_buttons = [
            btn
            for btn in buttons
            if not (self.safe_mode and element_destructive_reason(btn))
        ]
        for btn in safe_buttons:
            lbl = btn["labelText"].lower()
            if any(
                kw in lbl
                for kw in ("submit", "login", "save", "send", "register", "create")
            ):
                return btn
        if safe_buttons:
            return safe_buttons[0]
        return None
