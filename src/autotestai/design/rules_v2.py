from __future__ import annotations

import hashlib
import re
from typing import Any
from urllib.parse import urlparse

from autotestai.crawler import normalize_url
from autotestai.ir import (
    IR_VERSION,
    ElementFingerprint,
    ExpectedResult,
    IRStep,
    LocatorCandidate,
    TargetLocator,
    TestCaseIR,
    TestSuiteIR,
)
from config.safety import element_destructive_reason
from packages.core.config import load_settings

_SAFE_PASSWORD = "SafePassword123!"  # pragma: allowlist secret


def deterministic_tc_id(page_url: str, intent: str) -> str:
    """Compute a deterministic TC ID from normalized page URL and test intent."""
    norm = normalize_url(page_url) if page_url.startswith(("http", "file")) else page_url
    digest = hashlib.sha256(f"{norm}|{intent}".encode()).hexdigest()
    num = int(digest[:10], 16) % 100_000_000
    return f"TC{num:08d}"


def is_host_allowlisted(url: str, allowlist: list[str] | None = None) -> bool:
    """Check whether security payloads are authorized for the URL's host."""
    parsed = urlparse(url)
    if parsed.scheme == "file":
        return True
    host = (parsed.hostname or "").lower()
    if not host:
        return False
    allowed = {h.lower() for h in (allowlist or load_settings().allowed_security_hosts)}
    allowed.update({"localhost", "127.0.0.1", "::1"})
    return host in allowed


def _slug(text: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9\s_]", "", text).strip().replace(" ", "_").lower()
    return cleaned or "item"


def _build_target_locator(el: dict[str, Any]) -> TargetLocator:
    raw_cands = el.get("locators") or []
    candidates: list[LocatorCandidate] = []
    for item in raw_cands:
        if isinstance(item, dict) and item.get("value"):
            candidates.append(
                LocatorCandidate(
                    strategy=str(item.get("strategy", "xpath")),
                    value=str(item["value"]),
                    rank=int(item.get("rank", 8)),
                    is_fragile=bool(item.get("is_fragile", False)),
                    unique_count=int(item.get("unique_count", 1)),
                )
            )
    primary = str(el.get("primary") or el.get("xpath") or "").strip()
    strategy = str(el.get("strategy") or "xpath")
    if not candidates and primary:
        candidates = [LocatorCandidate(strategy=strategy, value=primary, rank=8)]
    fp_raw = el.get("fingerprint")
    fingerprint = (
        ElementFingerprint(**fp_raw) if isinstance(fp_raw, dict) and fp_raw.get("tag") else None
    )
    return TargetLocator(
        primary=primary,
        strategy=strategy,
        candidates=candidates,
        fingerprint=fingerprint,
    )


def _step_action_for_element(el: dict[str, Any]) -> str:
    t = str(el.get("type", "text")).lower()
    if t == "select":
        return "select"
    if t in ("checkbox", "radio"):
        return "check"
    return "fill"


def _valid_value_for_element(el: dict[str, Any]) -> str:
    t = str(el.get("type", "text")).lower()
    name = str(el.get("name", "")).lower()
    lbl = str(el.get("labelText", "")).lower()

    if t == "date" or "date" in name or "date" in lbl:
        return "2026-06-15"
    if t == "email" or "email" in name or "email" in lbl:
        return "user@example.com"
    if t == "password" or "password" in name or "password" in lbl:
        return _SAFE_PASSWORD
    if t == "tel" or "phone" in name or "phone" in lbl:
        return "+15555551234"
    if t == "url" or "website" in name:
        return "https://example.com"
    if t == "number" or any(k in name or k in lbl for k in ("qty", "quantity", "count", "age", "amount")):
        return "5"
    if t == "select":
        opts = el.get("options") or []
        non_empty = [o for o in opts if str(o.get("value", "")).strip()]
        chosen = non_empty[0] if non_empty else (opts[0] if opts else None)
        return str(chosen.get("value", "")) if chosen else ""
    if t in ("checkbox", "radio"):
        return "check"
    return "Test Value"


def _detect_page_role(url: str, page_name: str, inputs: list[dict[str, Any]], buttons: list[dict[str, Any]]) -> str:
    text_blob = f"{url} {page_name} " + " ".join(
        f"{el.get('labelText','')} {el.get('name','')} {el.get('id','')}"
        for el in [*inputs, *buttons]
    )
    lower = text_blob.lower()
    if any(el.get("type") == "password" for el in inputs) or "login" in lower or "sign in" in lower:
        return "login"
    if any(k in lower for k in ("search", "query", "filter")):
        return "search"
    if any(k in lower for k in ("create", "new", "add", "register", "order", "checkout", "submit")):
        return "create"
    if any(k in lower for k in ("edit", "update")):
        return "update"
    return "form"


class RulesEngineV2:
    """Deterministic Rule-Based Test Design Engine v2 producing canonical Test IR v1."""

    def __init__(
        self,
        *,
        safe_mode: bool = True,
        allowlist: list[str] | None = None,
    ) -> None:
        self.safe_mode = safe_mode
        self.allowlist = allowlist

    def _safe_submit_button(self, buttons: list[dict[str, Any]]) -> dict[str, Any] | None:
        safe_btns = [
            b
            for b in buttons
            if not (self.safe_mode and element_destructive_reason(b))
        ]
        for b in safe_btns:
            lbl = str(b.get("labelText", "")).lower()
            if any(k in lbl for k in ("submit", "login", "save", "send", "register", "create", "search", "order")):
                return b
        return safe_btns[0] if safe_btns else None

    def _build_fill_steps(
        self,
        url: str,
        page_name: str,
        inputs: list[dict[str, Any]],
        *,
        override_target: str | None = None,
        override_value: str | None = None,
        skip_target: str | None = None,
    ) -> list[IRStep]:
        steps: list[IRStep] = [
            IRStep(
                action="navigate",
                target=url,
                data="",
                intent=f"Navigate to {page_name}",
            )
        ]
        for inp in inputs:
            tgt = _build_target_locator(inp)
            if skip_target and tgt.primary == skip_target:
                continue
            val = (
                override_value
                if override_target and tgt.primary == override_target and override_value is not None
                else _valid_value_for_element(inp)
            )
            action = _step_action_for_element(inp)
            steps.append(
                IRStep(
                    action=action,  # type: ignore[arg-type]
                    target=tgt,
                    data=val,
                    intent=f"{action} {inp.get('labelText', 'field')}",
                )
            )
        return steps

    def generate_suite(self, page_map: dict[str, dict[str, Any]]) -> TestSuiteIR:
        """Generate a deterministic TestSuiteIR from a crawled page_map."""
        cases: list[TestCaseIR] = []
        seen_ids: set[str] = set()

        def _add_case(case: TestCaseIR) -> None:
            base_id = case.id
            candidate_id = base_id
            suffix = 2
            while candidate_id in seen_ids:
                candidate_id = f"{base_id}_{suffix}"
                suffix += 1
            seen_ids.add(candidate_id)
            cases.append(case.model_copy(update={"id": candidate_id}))

        ordered_urls = sorted(page_map.keys())
        discovered_roles: list[tuple[str, str, list[dict[str, Any]], dict[str, Any] | None]] = []

        for url in ordered_urls:
            page_data = page_map[url]
            page_name = str(page_data.get("page_name", "Page"))
            elements = page_data.get("elements", [])

            inputs = [
                el
                for el in elements
                if el.get("type") not in ("button", "submit", "link")
            ]
            buttons = [el for el in elements if el.get("type") == "button"]
            submit_btn = self._safe_submit_button(buttons)
            page_role = _detect_page_role(url, page_name, inputs, buttons)
            discovered_roles.append((url, page_role, inputs, submit_btn))

            if not inputs and not buttons:
                intent = f"verify_load_{_slug(page_name)}"
                load_oracles = [
                    ExpectedResult(oracle="no_5xx", description="No HTTP 5xx on load"),
                    ExpectedResult(
                        oracle="http_status",
                        parameters={"forbidden": [404, 500]},
                        description="No HTTP 404/500 document errors on load",
                    ),
                    ExpectedResult(
                        oracle="no_console_errors",
                        description="No console errors on load",
                    ),
                ]
                path_part = urlparse(url).path
                if path_part and path_part != "/":
                    load_oracles.append(
                        ExpectedResult(
                            oracle="url_contains",
                            parameters={"substring": path_part},
                            description="Expected path present in URL",
                        )
                    )
                _add_case(
                    TestCaseIR(
                        id=deterministic_tc_id(url, intent),
                        title=intent,
                        page_url=url,
                        description=f"Verify {page_name} loads cleanly.",
                        steps=[
                            IRStep(
                                action="navigate",
                                target=url,
                                intent=f"Open {page_name}",
                            )
                        ],
                        expected_results=load_oracles,
                        tags=["flow"],
                        priority="medium",
                        source="rule",
                        status="draft",
                    )
                )
                continue

            # 1. Happy Path / Primary Form Flow
            happy_steps = self._build_fill_steps(url, page_name, inputs)
            if submit_btn:
                happy_steps.append(
                    IRStep(
                        action="click",
                        target=_build_target_locator(submit_btn),
                        intent=f"Submit {page_name} ({submit_btn.get('labelText', '')})",
                    )
                )
            happy_oracles: list[ExpectedResult] = [
                ExpectedResult(oracle="no_5xx", description="No HTTP 5xx responses"),
                ExpectedResult(
                    oracle="http_status",
                    parameters={"forbidden": [404, 500]},
                    description="No HTTP 404/500 error responses",
                ),
                ExpectedResult(
                    oracle="no_console_errors",
                    description="No browser console errors",
                ),
                ExpectedResult(
                    oracle="no_js_dialog",
                    description="No unexpected JavaScript alert/confirm dialog",
                ),
            ]
            # Password must never be echoed in the URL query string
            if any(inp.get("type") == "password" for inp in inputs):
                happy_oracles.append(
                    ExpectedResult(
                        oracle="url_not_contains",
                        parameters={"substring": _SAFE_PASSWORD},
                        description="Password must not leak into URL query parameters",
                    )
                )

            happy_intent = f"happy_path_{page_role}_{_slug(page_name)}"
            _add_case(
                TestCaseIR(
                    id=deterministic_tc_id(url, happy_intent),
                    title=happy_intent,
                    page_url=url,
                    description=f"Happy path {page_role} flow for {page_name}.",
                    steps=happy_steps,
                    expected_results=happy_oracles,
                    tags=["flow"],
                    priority="high",
                    source="rule",
                    status="draft",
                )
            )

            # 2. Equivalence classes & boundary cases per input field
            for idx, inp in enumerate(inputs):
                tgt = _build_target_locator(inp)
                t = str(inp.get("type", "text")).lower()
                name = str(inp.get("name", "")).lower()
                lbl = str(inp.get("labelText", "field"))
                lbl_slug = _slug(lbl)
                is_req = bool(inp.get("required")) or "required" in (
                    str(inp.get("placeholder", "")).lower() + " " + lbl.lower()
                )

                def _with_submit(
                    steps: list[IRStep],
                    _submit_btn: dict[str, Any] | None = submit_btn,
                ) -> list[IRStep]:
                    if _submit_btn:
                        steps.append(
                            IRStep(
                                action="click",
                                target=_build_target_locator(_submit_btn),
                                intent="Submit form",
                            )
                        )
                    return steps

                # 2a. Empty (required) & Whitespace-only
                if is_req:
                    blank_intent = f"empty_required_{lbl_slug}_{idx}"
                    _add_case(
                        TestCaseIR(
                            id=deterministic_tc_id(url, blank_intent),
                            title=blank_intent,
                            page_url=url,
                            description=f"Leave required '{lbl}' empty and verify inline validation.",
                            steps=_with_submit(
                                self._build_fill_steps(
                                    url, page_name, inputs, skip_target=tgt.primary
                                )
                            ),
                            expected_results=[
                                ExpectedResult(
                                    oracle="inline_validation",
                                    parameters={"target": tgt.primary},
                                    description=f"Inline validation required for '{lbl}'",
                                ),
                                ExpectedResult(oracle="no_5xx"),
                            ],
                            tags=["validation"],
                            priority="high",
                            source="rule",
                        )
                    )

                    if t in ("text", "search", "textarea", "email", "password"):
                        ws_intent = f"whitespace_only_{lbl_slug}_{idx}"
                        _add_case(
                            TestCaseIR(
                                id=deterministic_tc_id(url, ws_intent),
                                title=ws_intent,
                                page_url=url,
                                description=f"Enter whitespace only in required '{lbl}'.",
                                steps=_with_submit(
                                    self._build_fill_steps(
                                        url,
                                        page_name,
                                        inputs,
                                        override_target=tgt.primary,
                                        override_value="   ",
                                    )
                                ),
                                expected_results=[
                                    ExpectedResult(
                                        oracle="inline_validation",
                                        parameters={"target": tgt.primary},
                                        description=f"Reject whitespace-only '{lbl}'",
                                    ),
                                    ExpectedResult(oracle="no_5xx"),
                                ],
                                tags=["validation", "boundary"],
                                priority="medium",
                                source="rule",
                            )
                        )

                # 2b. Email format
                if t == "email" or "email" in name or "email" in lbl.lower():
                    email_intent = f"invalid_email_{lbl_slug}_{idx}"
                    _add_case(
                        TestCaseIR(
                            id=deterministic_tc_id(url, email_intent),
                            title=email_intent,
                            page_url=url,
                            description=f"Submit invalid email format in '{lbl}'.",
                            steps=_with_submit(
                                self._build_fill_steps(
                                    url,
                                    page_name,
                                    inputs,
                                    override_target=tgt.primary,
                                    override_value="invalid-email-format",
                                )
                            ),
                            expected_results=[
                                ExpectedResult(
                                    oracle="inline_validation",
                                    parameters={"target": tgt.primary},
                                    description="Invalid email inline validation expected",
                                ),
                                ExpectedResult(oracle="no_5xx"),
                            ],
                            tags=["validation"],
                            priority="high",
                            source="rule",
                        )
                    )

                # 2c. Phone format
                if t == "tel" or "phone" in name or "phone" in lbl.lower():
                    phone_intent = f"invalid_phone_{lbl_slug}_{idx}"
                    _add_case(
                        TestCaseIR(
                            id=deterministic_tc_id(url, phone_intent),
                            title=phone_intent,
                            page_url=url,
                            description=f"Submit invalid phone format in '{lbl}'.",
                            steps=_with_submit(
                                self._build_fill_steps(
                                    url,
                                    page_name,
                                    inputs,
                                    override_target=tgt.primary,
                                    override_value="not-a-phone",
                                )
                            ),
                            expected_results=[
                                ExpectedResult(
                                    oracle="inline_validation",
                                    parameters={"target": tgt.primary},
                                    description="Invalid phone validation expected",
                                ),
                                ExpectedResult(oracle="no_5xx"),
                            ],
                            tags=["validation"],
                            priority="medium",
                            source="rule",
                        )
                    )

                # 2d. Numeric limits (negative / zero / huge)
                if t == "number" or any(
                    k in name or k in lbl.lower()
                    for k in ("qty", "quantity", "count", "age", "amount")
                ):
                    for tag_lbl, num_val, expect_invalid in (
                        ("negative", "-5", True),
                        ("zero", "0", False),
                        ("upper_limit", "9999999", False),
                    ):
                        num_intent = f"numeric_{tag_lbl}_{lbl_slug}_{idx}"
                        oracles = [ExpectedResult(oracle="no_5xx")]
                        if expect_invalid:
                            oracles.insert(
                                0,
                                ExpectedResult(
                                    oracle="inline_validation",
                                    parameters={"target": tgt.primary},
                                    description=f"Negative numeric value should be rejected in '{lbl}'",
                                ),
                            )
                        _add_case(
                            TestCaseIR(
                                id=deterministic_tc_id(url, num_intent),
                                title=num_intent,
                                page_url=url,
                                description=f"Numeric boundary ({tag_lbl}={num_val}) on '{lbl}'.",
                                steps=_with_submit(
                                    self._build_fill_steps(
                                        url,
                                        page_name,
                                        inputs,
                                        override_target=tgt.primary,
                                        override_value=num_val,
                                    )
                                ),
                                expected_results=oracles,
                                tags=["boundary", "validation"] if expect_invalid else ["boundary"],
                                priority="high" if expect_invalid else "medium",
                                source="rule",
                            )
                        )

                # 2e. Date boundary/format
                if t == "date" or "date" in name or "date" in lbl.lower():
                    date_intent = f"date_boundary_{lbl_slug}_{idx}"
                    _add_case(
                        TestCaseIR(
                            id=deterministic_tc_id(url, date_intent),
                            title=date_intent,
                            page_url=url,
                            description=f"Submit boundary date in '{lbl}'.",
                            steps=_with_submit(
                                self._build_fill_steps(
                                    url,
                                    page_name,
                                    inputs,
                                    override_target=tgt.primary,
                                    override_value="1900-01-01",
                                )
                            ),
                            expected_results=[
                                ExpectedResult(oracle="no_5xx"),
                                ExpectedResult(oracle="no_console_errors"),
                            ],
                            tags=["boundary"],
                            priority="low",
                            source="rule",
                        )
                    )

                # 2f. Length boundaries (min & max), special characters, unicode
                if t in ("text", "search", "textarea", "password"):
                    max_len = inp.get("maxLength")
                    over_len = (int(max_len) + 20) if max_len else 300
                    max_intent = f"max_length_{lbl_slug}_{idx}"
                    max_oracles: list[ExpectedResult] = [ExpectedResult(oracle="no_5xx")]
                    if max_len or any(k in name or k in lbl.lower() for k in ("bio", "note", "comment", "title", "name")):
                        max_oracles.insert(
                            0,
                            ExpectedResult(
                                oracle="inline_validation",
                                parameters={"target": tgt.primary},
                                description=f"Over-limit length ({over_len} chars) validation on '{lbl}'",
                            ),
                        )
                    _add_case(
                        TestCaseIR(
                            id=deterministic_tc_id(url, max_intent),
                            title=max_intent,
                            page_url=url,
                            description=f"Max length boundary ({over_len} chars) on '{lbl}'.",
                            steps=_with_submit(
                                self._build_fill_steps(
                                    url,
                                    page_name,
                                    inputs,
                                    override_target=tgt.primary,
                                    override_value="A" * over_len,
                                )
                            ),
                            expected_results=max_oracles,
                            tags=["boundary"],
                            priority="medium",
                            source="rule",
                        )
                    )

                    min_intent = f"min_length_{lbl_slug}_{idx}"
                    _add_case(
                        TestCaseIR(
                            id=deterministic_tc_id(url, min_intent),
                            title=min_intent,
                            page_url=url,
                            description=f"Min length boundary (1 char) on '{lbl}'.",
                            steps=_with_submit(
                                self._build_fill_steps(
                                    url,
                                    page_name,
                                    inputs,
                                    override_target=tgt.primary,
                                    override_value="a",
                                )
                            ),
                            expected_results=[ExpectedResult(oracle="no_5xx")],
                            tags=["boundary"],
                            priority="low",
                            source="rule",
                        )
                    )

            # Page-level special characters & unicode on primary text field
            text_inputs = [
                inp for inp in inputs if inp.get("type") in ("text", "search", "textarea")
            ]
            if text_inputs:
                first_txt = text_inputs[0]
                first_tgt = _build_target_locator(first_txt)
                first_lbl = str(first_txt.get("labelText", "input"))

                def _submit_steps(
                    val: str,
                    _url: str = url,
                    _page_name: str = page_name,
                    _inputs: list[dict[str, Any]] = inputs,
                    _first_tgt: TargetLocator = first_tgt,
                    _submit_btn: dict[str, Any] | None = submit_btn,
                ) -> list[IRStep]:
                    steps = self._build_fill_steps(
                        _url,
                        _page_name,
                        _inputs,
                        override_target=_first_tgt.primary,
                        override_value=val,
                    )
                    if _submit_btn:
                        steps.append(
                            IRStep(
                                action="click",
                                target=_build_target_locator(_submit_btn),
                                intent="Submit form",
                            )
                        )
                    return steps

                spec_intent = f"special_chars_{_slug(page_name)}"
                _add_case(
                    TestCaseIR(
                        id=deterministic_tc_id(url, spec_intent),
                        title=spec_intent,
                        page_url=url,
                        description=f"Special characters & apostrophe in '{first_lbl}'.",
                        steps=_submit_steps("O'Connor & Co. !@#"),
                        expected_results=[
                            ExpectedResult(
                                oracle="no_5xx",
                                description="Special characters must not cause HTTP 500",
                            ),
                            ExpectedResult(oracle="no_sql_error"),
                        ],
                        tags=["boundary"],
                        priority="high",
                        source="rule",
                    )
                )

                uni_intent = f"unicode_input_{_slug(page_name)}"
                _add_case(
                    TestCaseIR(
                        id=deterministic_tc_id(url, uni_intent),
                        title=uni_intent,
                        page_url=url,
                        description=f"Unicode input in '{first_lbl}'.",
                        steps=_submit_steps("José 日本語 🚀"),
                        expected_results=[
                            ExpectedResult(oracle="no_5xx"),
                            ExpectedResult(oracle="no_console_errors"),
                        ],
                        tags=["boundary"],
                        priority="low",
                        source="rule",
                    )
                )

                # 3. Security cases only on allowlisted hosts
                if is_host_allowlisted(url, self.allowlist):
                    sqli_intent = f"security_sqli_{_slug(page_name)}"
                    _add_case(
                        TestCaseIR(
                            id=deterministic_tc_id(url, sqli_intent),
                            title=sqli_intent,
                            page_url=url,
                            description=f"SQL injection check on '{first_lbl}'.",
                            steps=_submit_steps("' OR '1'='1"),
                            expected_results=[
                                ExpectedResult(
                                    oracle="no_sql_error",
                                    description="No SQL error messages leaked in DOM",
                                ),
                                ExpectedResult(oracle="no_5xx"),
                            ],
                            tags=["security"],
                            priority="high",
                            source="rule",
                        )
                    )

                    xss_intent = f"security_xss_{_slug(page_name)}"
                    _add_case(
                        TestCaseIR(
                            id=deterministic_tc_id(url, xss_intent),
                            title=xss_intent,
                            page_url=url,
                            description=f"Reflected XSS check on '{first_lbl}'.",
                            steps=_submit_steps("<script>alert('xss')</script>"),
                            expected_results=[
                                ExpectedResult(
                                    oracle="no_xss_reflection",
                                    parameters={"payload": "<script>alert('xss')</script>"},
                                    description="XSS payload must not render unescaped",
                                ),
                                ExpectedResult(
                                    oracle="no_js_dialog",
                                    description="No script dialog fired",
                                ),
                                ExpectedResult(oracle="no_5xx"),
                            ],
                            tags=["security"],
                            priority="high",
                            source="rule",
                        )
                    )

            # 4. Duplicate submission test on create/register forms
            if page_role == "create" and inputs and submit_btn:
                dup_intent = f"duplicate_submit_{_slug(page_name)}"
                once_steps = self._build_fill_steps(url, page_name, inputs)
                once_steps.append(
                    IRStep(
                        action="click",
                        target=_build_target_locator(submit_btn),
                        intent="First submit",
                    )
                )
                second_steps = self._build_fill_steps(url, page_name, inputs)
                second_steps.append(
                    IRStep(
                        action="click",
                        target=_build_target_locator(submit_btn),
                        intent="Duplicate second submit",
                    )
                )
                _add_case(
                    TestCaseIR(
                        id=deterministic_tc_id(url, dup_intent),
                        title=dup_intent,
                        page_url=url,
                        description=f"Submit duplicate payload twice on {page_name}.",
                        steps=[*once_steps, *second_steps],
                        expected_results=[
                            ExpectedResult(oracle="no_5xx"),
                            ExpectedResult(oracle="no_console_errors"),
                        ],
                        tags=["boundary", "flow"],
                        priority="medium",
                        source="rule",
                    )
                )

            # 5. Safe-mode skipped records for destructive buttons
            if self.safe_mode:
                for btn in buttons:
                    reason = element_destructive_reason(btn)
                    if reason:
                        skip_intent = f"skipped_unsafe_{_slug(str(btn.get('labelText', 'btn')))}"
                        _add_case(
                            TestCaseIR(
                                id=deterministic_tc_id(url, skip_intent),
                                title=skip_intent,
                                page_url=url,
                                description=reason,
                                steps=[],
                                expected_results=[],
                                tags=["flow"],
                                priority="low",
                                source="rule",
                                status="skipped",
                                skip_reason=reason,
                            )
                        )

        # 6. Form-level CRUD multi-page flow when create + another page exist
        create_pages = [item for item in discovered_roles if item[1] == "create"]
        if len(discovered_roles) > 1 and create_pages:
            c_url, _, c_inputs, c_btn = create_pages[0]
            other_url = next(
                (item[0] for item in discovered_roles if item[0] != c_url), ""
            )
            if c_inputs and c_btn and other_url:
                crud_steps = self._build_fill_steps(c_url, "Create", c_inputs)
                crud_steps.append(
                    IRStep(
                        action="click",
                        target=_build_target_locator(c_btn),
                        intent="Submit create form",
                    )
                )
                crud_steps.append(
                    IRStep(
                        action="navigate",
                        target=other_url,
                        intent="Verify target list/view page after create",
                    )
                )
                crud_intent = "crud_create_and_verify_flow"
                _add_case(
                    TestCaseIR(
                        id=deterministic_tc_id(c_url, crud_intent),
                        title=crud_intent,
                        page_url=c_url,
                        description="CRUD flow: submit create form then verify listing page.",
                        steps=crud_steps,
                        expected_results=[
                            ExpectedResult(oracle="no_5xx"),
                            ExpectedResult(oracle="no_console_errors"),
                        ],
                        tags=["flow"],
                        priority="medium",
                        source="rule",
                    )
                )

        return TestSuiteIR(ir_version=IR_VERSION, cases=cases)


def ir_case_to_legacy_dict(case: TestCaseIR) -> dict[str, Any]:
    """Convert a TestCaseIR into the legacy dict structure expected by Phase 0 adapters."""
    actions: list[dict[str, Any]] = []
    for step in case.steps:
        if isinstance(step.target, TargetLocator):
            xpath_cand = next(
                (
                    c.value
                    for c in step.target.candidates
                    if c.value.startswith("//")
                ),
                None,
            ) or next(
                (
                    c.value
                    for c in step.target.candidates
                    if c.strategy in ("id_or_name", "rel_xpath", "xpath", "abs_xpath") and c.value
                ),
                None,
            )
            xpath = xpath_cand or step.target.primary
            target_obj = step.target.model_dump()
        else:
            xpath = str(step.target)
            target_obj = None
        act_type = step.action
        val = (step.data or xpath) if act_type == "navigate" else step.data
        actions.append(
            {
                "type": act_type,
                "xpath": xpath,
                "target": target_obj,
                "value": val,
                "label": step.intent or act_type,
            }
        )

    assertions: list[dict[str, Any]] = []
    for exp in case.expected_results:
        val = ""
        if exp.oracle == "inline_validation":
            val = str(exp.parameters.get("target", ""))
        elif exp.oracle in ("url_contains", "url_not_contains"):
            val = str(exp.parameters.get("substring", ""))
        elif exp.oracle in ("element_visible", "element_hidden"):
            val = str(exp.parameters.get("target", ""))
        elif exp.oracle == "no_xss_reflection":
            val = str(exp.parameters.get("payload", "<script>"))
        assertions.append(
            {
                "type": exp.oracle,
                "value": val,
                "parameters": exp.parameters,
                "description": exp.description or exp.oracle,
            }
        )

    return {
        "id": case.id,
        "name": case.title,
        "page_url": case.page_url,
        "description": case.description,
        "skip_reason": case.skip_reason,
        "tags": case.tags,
        "priority": case.priority,
        "actions": actions,
        "assertions": assertions,
        "ir": case.model_dump(),
    }
