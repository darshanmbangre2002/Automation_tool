import os
import json
import logging
import re
from urllib.parse import urlparse
from config.settings import GEMINI_MODEL, OPENAI_MODEL

logger = logging.getLogger("TestCaseGenerator")

def urlparse_path(url):
    parsed = urlparse(url)
    return parsed.path if parsed.path else "/"


class TestCaseGenerator:
    def __init__(self, page_map, api_key=None, provider="rules"):
        self.page_map = page_map
        self.provider = provider.lower()
        
        # Resolve API keys from parameter or environment fallback
        if not api_key:
            if self.provider == "gemini":
                self.api_key = os.getenv("GEMINI_API_KEY")
            elif self.provider == "openai":
                self.api_key = os.getenv("OPENAI_API_KEY")
            else:
                self.api_key = None
        else:
            self.api_key = api_key

    def generate_tests(self):
        """
        Main generator entry. Route to the appropriate engine based on settings.
        """
        if (self.provider == "gemini" or self.provider == "openai") and self.api_key:
            try:
                if self.provider == "gemini":
                    return self._generate_ai_gemini()
                else:
                    return self._generate_ai_openai()
            except Exception as e:
                logger.error(f"AI Test Generation failed ({e}). Falling back to Rule-Based Engine.")
                return self._generate_rules_based()
        else:
            logger.info("Using Rule-Based Test Generation Engine.")
            return self._generate_rules_based()

    def _generate_rules_based(self):
        """
        Rule-Based Fallback Engine.
        Analyzes fields on each page to automatically generate structured test cases.
        """
        test_cases = []
        tc_counter = 1

        for url, page_data in self.page_map.items():
            page_name = page_data.get("page_name", "Page")
            elements = page_data.get("elements", [])
            
            inputs = [el for el in elements if el["type"] not in ["button", "submit"]]
            buttons = [el for el in elements if el["type"] == "button"]
            
            if not inputs and not buttons:
                # Page has no interactive elements, generate a basic page load test
                test_cases.append({
                    "id": f"TC{tc_counter:03d}",
                    "name": f"verify_load_{self._clean_name(page_name)}",
                    "page_url": url,
                    "description": f"Verify that the page {page_name} loads successfully.",
                    "actions": [
                        {"type": "navigate", "xpath": "", "value": url, "label": f"Navigate to {page_name}"}
                    ],
                    "assertions": [
                        {"type": "url_contains", "value": urlparse_path(url), "description": "Verify current URL"}
                    ]
                })
                tc_counter += 1
                continue

            # 1. Happy Path: Fill all fields with standard valid values and click the first button
            happy_actions = [{"type": "navigate", "xpath": "", "value": url, "label": f"Navigate to {page_name}"}]
            for inp in inputs:
                val = self._get_valid_mock_value(inp)
                if val is not None:
                    happy_actions.append({
                        "type": "fill" if inp["type"] not in ["checkbox", "radio", "select"] else inp["type"],
                        "xpath": inp["xpath"],
                        "value": val,
                        "label": f"Fill {inp['labelText']}"
                    })
            
            # Click the main button (submit or first button)
            submit_btn = self._find_submit_button(buttons)
            if submit_btn:
                happy_actions.append({
                    "type": "click",
                    "xpath": submit_btn["xpath"],
                    "value": "",
                    "label": f"Click {submit_btn['labelText']}"
                })
                
            test_cases.append({
                "id": f"TC{tc_counter:03d}",
                "name": f"happy_path_{self._clean_name(page_name)}",
                "page_url": url,
                "description": f"Happy path for {page_name}: fill all inputs and submit.",
                "actions": happy_actions,
                "assertions": [
                    {"type": "url_contains", "value": "", "description": "Verify action completes without error page"}
                ]
            })
            tc_counter += 1

            # 2. Negative/Validation Cases for Required Fields
            for inp in inputs:
                if inp.get("required") or "required" in inp.get("placeholder", "").lower() or "required" in inp.get("labelText", "").lower():
                    # Leave required field blank, fill others
                    neg_actions = [{"type": "navigate", "xpath": "", "value": url, "label": f"Navigate to {page_name}"}]
                    for inner_inp in inputs:
                        if inner_inp["xpath"] == inp["xpath"]:
                            continue  # Skip this required field
                        val = self._get_valid_mock_value(inner_inp)
                        if val is not None:
                            neg_actions.append({
                                "type": "fill" if inner_inp["type"] not in ["checkbox", "radio", "select"] else inner_inp["type"],
                                "xpath": inner_inp["xpath"],
                                "value": val,
                                "label": f"Fill {inner_inp['labelText']}"
                            })
                    if submit_btn:
                        neg_actions.append({
                            "type": "click",
                            "xpath": submit_btn["xpath"],
                            "value": "",
                            "label": f"Click {submit_btn['labelText']}"
                        })
                    
                    test_cases.append({
                        "id": f"TC{tc_counter:03d}",
                        "name": f"blank_required_{self._clean_name(inp['labelText'])}_{self._clean_name(page_name)}",
                        "page_url": url,
                        "description": f"Negative test: Leave required field '{inp['labelText']}' blank.",
                        "actions": neg_actions,
                        "assertions": [
                            # We assert that some error message element is visible or validation popup exists
                            {"type": "text_visible", "value": "required", "description": "Look for validation errors"}
                        ]
                    })
                    tc_counter += 1

            # 3. Validation Cases for Email Inputs
            for inp in inputs:
                if inp["type"] == "email" or "email" in inp["name"].lower() or "email" in inp["labelText"].lower():
                    email_actions = [
                        {"type": "navigate", "xpath": "", "value": url, "label": f"Navigate to {page_name}"},
                        {"type": "fill", "xpath": inp["xpath"], "value": "invalid-email-format", "label": f"Fill invalid email"}
                    ]
                    if submit_btn:
                        email_actions.append({"type": "click", "xpath": submit_btn["xpath"], "value": "", "label": "Submit"})
                    
                    test_cases.append({
                        "id": f"TC{tc_counter:03d}",
                        "name": f"invalid_email_{self._clean_name(page_name)}",
                        "page_url": url,
                        "description": f"Boundary/Validation test: Enter invalid email format in {inp['labelText']}.",
                        "actions": email_actions,
                        "assertions": [
                            {"type": "text_visible", "value": "email", "description": "Verify invalid email error is displayed"}
                        ]
                    })
                    tc_counter += 1

            # 4. Security Cases (SQL Injection and XSS Payload Validation)
            text_inputs = [inp for inp in inputs if inp["type"] in ["text", "search", "textarea"]]
            if text_inputs:
                target_inp = text_inputs[0] # Pick the first text input for security injection testing
                
                # SQL injection test case
                sqli_actions = [
                    {"type": "navigate", "xpath": "", "value": url, "label": f"Navigate to {page_name}"},
                    {"type": "fill", "xpath": target_inp["xpath"], "value": "' OR '1'='1", "label": f"Inject SQL payload"}
                ]
                if submit_btn:
                    sqli_actions.append({"type": "click", "xpath": submit_btn["xpath"], "value": "", "label": "Submit"})
                
                test_cases.append({
                    "id": f"TC{tc_counter:03d}",
                    "name": f"security_sqli_{self._clean_name(page_name)}",
                    "page_url": url,
                    "description": f"Security test: Inject SQL payload into '{target_inp['labelText']}'.",
                    "actions": sqli_actions,
                    "assertions": [
                        {"type": "element_hidden", "value": "//*[contains(text(), 'SQL Error')]", "description": "Ensure no database errors leak in elements"}
                    ]
                })
                tc_counter += 1

                # XSS injection test case
                xss_actions = [
                    {"type": "navigate", "xpath": "", "value": url, "label": f"Navigate to {page_name}"},
                    {"type": "fill", "xpath": target_inp["xpath"], "value": "<script>alert('xss')</script>", "label": f"Inject XSS payload"}
                ]
                if submit_btn:
                    xss_actions.append({"type": "click", "xpath": submit_btn["xpath"], "value": "", "label": "Submit"})

                test_cases.append({
                    "id": f"TC{tc_counter:03d}",
                    "name": f"security_xss_{self._clean_name(page_name)}",
                    "page_url": url,
                    "description": f"Security test: Inject Cross-Site Scripting (XSS) payload into '{target_inp['labelText']}'.",
                    "actions": xss_actions,
                    "assertions": [
                        {"type": "element_hidden", "value": "//*[contains(text(), '<script>')]", "description": "Verify XSS input is sanitized"}
                    ]
                })
                tc_counter += 1

        return test_cases

    def _generate_ai_gemini(self):
        """
        Uses Gemini API to generate scenarios.
        """
        import google.generativeai as genai
        genai.configure(api_key=self.api_key)
        
        prompt = self._build_ai_prompt()
        system_instruction = "You are a senior QA automation engineer. Output clean, valid JSON only."
        
        try:
            model = genai.GenerativeModel(
                model_name=GEMINI_MODEL,
                system_instruction=system_instruction
            )
            
            # Request JSON output
            response = model.generate_content(
                prompt,
                generation_config={"response_mime_type": "application/json"}
            )
            data = json.loads(response.text)
            return data.get("test_cases", [])
        except Exception as e:
            logger.error(f"Gemini API call execution error: {e}")
            raise e

    def _generate_ai_openai(self):
        """
        Uses OpenAI API to generate scenarios.
        """
        from openai import OpenAI
        
        prompt = self._build_ai_prompt()
        
        try:
            client = OpenAI(api_key=self.api_key)
            completion = client.chat.completions.create(
                model=OPENAI_MODEL,
                messages=[
                    {"role": "system", "content": "You are a senior QA automation engineer. Output clean, valid JSON only."},
                    {"role": "user", "content": prompt}
                ],
                max_tokens=4000,
                response_format={"type": "json_object"}
            )
            data = json.loads(completion.choices[0].message.content)
            return data.get("test_cases", [])
        except Exception as e:
            logger.error(f"OpenAI API call execution error: {e}")
            raise e

    def _build_ai_prompt(self):
        """
        Constructs system prompt containing DOM schemas.
        """
        prompt = f"""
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
      "type": "url_contains" | "element_visible" | "text_visible" | "element_hidden",
      "value": "string or xpath target",
      "description": "Validation criteria description"
    }}
  ]
}}

Action constraints:
- For "select" actions, the "value" MUST exactly match one of the available option values (or text if value is empty) as defined in the element's options list.
- For "check" or "uncheck" actions, target a valid checkbox or radio element. The "value" can be left empty.
- Ensure all XPaths match the page DOM Map exactly.

Generate:
1. Happy path flows that complete forms.
2. Boundary field inputs (missing required fields, bad emails, text fields filled with numbers).
3. Security test cases (common SQL injections, basic alert script tags).

Here is the Page DOM Map:
{json.dumps(self.page_map, indent=2)}

Output ONLY valid JSON containing the "test_cases" key matching the specified schema. No markdown wrapping.
"""
        return prompt

    def _clean_name(self, text):
        cleaned = re.sub(r'[^a-zA-Z0-9\s_]', '', text)
        cleaned = cleaned.replace(" ", "_").lower()
        return cleaned or "field"

    def _get_valid_mock_value(self, input_el):
        """
        Returns typical inputs for different form fields.
        """
        t = input_el["type"].lower()
        name = input_el["name"].lower()
        lbl = input_el["labelText"].lower()

        # Date input
        if t == "date" or "date" in name or "date" in lbl:
            return "2026-06-01"
        # Email input
        if t == "email" or "email" in name or "email" in lbl:
            return "user@example.com"
        # Password
        if t == "password" or "password" in name or "password" in lbl:
            return "SafePassword123!"
        # Telephone
        if t == "tel" or "phone" in name or "phone" in lbl or "tel" in name:
            return "+15555551234"
        # Number
        if t == "number" or "age" in name or "quantity" in name or "count" in name:
            return "5"
        # Select options
        if t == "select" and input_el.get("options"):
            return input_el["options"][0]["value"]
        # Checkbox or radio
        if t in ["checkbox", "radio"]:
            return "check"

        # General text input
        return "Test Value"

    def _find_submit_button(self, buttons):
        """
        Finds the primary submit button.
        """
        for btn in buttons:
            lbl = btn["labelText"].lower()
            if "submit" in lbl or "login" in lbl or "save" in lbl or "send" in lbl or "register" in lbl or "create" in lbl:
                return btn
        # Fallback to the first button
        if buttons:
            return buttons[0]
        return None


