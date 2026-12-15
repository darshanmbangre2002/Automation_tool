from __future__ import annotations

from autotestai.design import RulesEngineV2


def _sample_page_map() -> dict:
    return {
        "http://127.0.0.1:8000/create": {
            "page_name": "Create Order",
            "url": "http://127.0.0.1:8000/create",
            "elements": [
                {
                    "tagName": "input",
                    "type": "email",
                    "id": "email",
                    "name": "email",
                    "labelText": "Customer Email",
                    "primary": '[data-testid="email"]',
                    "strategy": "test_id",
                    "xpath": '//*[@id="email"]',
                    "locators": [{"strategy": "test_id", "value": '[data-testid="email"]', "rank": 1}],
                    "required": True,
                    "maxLength": 50,
                },
                {
                    "tagName": "input",
                    "type": "number",
                    "id": "qty",
                    "name": "quantity",
                    "labelText": "Quantity",
                    "primary": '//*[@id="qty"]',
                    "strategy": "id_or_name",
                    "xpath": '//*[@id="qty"]',
                    "locators": [{"strategy": "id_or_name", "value": '//*[@id="qty"]', "rank": 4}],
                    "required": True,
                },
                {
                    "tagName": "input",
                    "type": "tel",
                    "id": "phone",
                    "name": "phone",
                    "labelText": "Phone",
                    "primary": '//*[@id="phone"]',
                    "strategy": "id_or_name",
                    "xpath": '//*[@id="phone"]',
                    "locators": [],
                    "required": False,
                },
                {
                    "tagName": "input",
                    "type": "date",
                    "id": "ship_date",
                    "name": "ship_date",
                    "labelText": "Ship Date",
                    "primary": '//*[@id="ship_date"]',
                    "strategy": "id_or_name",
                    "xpath": '//*[@id="ship_date"]',
                    "locators": [],
                    "required": False,
                },
                {
                    "tagName": "input",
                    "type": "text",
                    "id": "notes",
                    "name": "notes",
                    "labelText": "Notes",
                    "primary": '//*[@id="notes"]',
                    "strategy": "id_or_name",
                    "xpath": '//*[@id="notes"]',
                    "locators": [],
                    "required": False,
                },
                {
                    "tagName": "button",
                    "type": "button",
                    "id": "save_order",
                    "name": "save_order",
                    "labelText": "Create Order",
                    "primary": 'role=button[name="Create Order"]',
                    "strategy": "role_name",
                    "xpath": '//*[@id="save_order"]',
                    "locators": [],
                },
                {
                    "tagName": "button",
                    "type": "button",
                    "id": "delete_order",
                    "name": "delete_order",
                    "labelText": "Delete Order",
                    "primary": '//*[@id="delete_order"]',
                    "strategy": "id_or_name",
                    "xpath": '//*[@id="delete_order"]',
                    "locators": [],
                },
            ],
        },
        "http://127.0.0.1:8000/orders": {
            "page_name": "Orders List",
            "url": "http://127.0.0.1:8000/orders",
            "elements": [],
        },
    }


def test_rules_engine_v2_is_deterministic_and_covers_all_tags_and_classes() -> None:
    """Same page_map yields identical case IDs and covers validation, boundary, security, flow."""
    page_map = _sample_page_map()
    suite_a = RulesEngineV2(safe_mode=True).generate_suite(page_map)
    suite_b = RulesEngineV2(safe_mode=True).generate_suite(page_map)

    assert [c.id for c in suite_a.cases] == [c.id for c in suite_b.cases]

    all_tags = {tag for c in suite_a.cases for tag in c.tags}
    assert {"validation", "boundary", "security", "flow"}.issubset(all_tags)

    titles = {c.title for c in suite_a.cases}
    assert any("empty_required" in t for t in titles)
    assert any("whitespace_only" in t for t in titles)
    assert any("invalid_email" in t for t in titles)
    assert any("invalid_phone" in t for t in titles)
    assert any("numeric_negative" in t for t in titles)
    assert any("date_boundary" in t for t in titles)
    assert any("max_length" in t for t in titles)
    assert any("min_length" in t for t in titles)
    assert any("special_chars" in t for t in titles)
    assert any("unicode_input" in t for t in titles)
    assert any("duplicate_submit" in t for t in titles)
    assert any("crud_create_and_verify_flow" in t for t in titles)

    # Every active test case has oracle expectations
    for case in suite_a.cases:
        if case.status != "skipped":
            assert len(case.expected_results) >= 1


def test_rules_engine_v2_skips_security_on_non_allowlisted_host() -> None:
    """Never emit SQLi/XSS cases for hosts outside the allowlist."""
    external_map = {
        "https://prod.not-allowlisted.example/form": {
            "page_name": "Prod Form",
            "url": "https://prod.not-allowlisted.example/form",
            "elements": [
                {
                    "tagName": "input",
                    "type": "text",
                    "id": "q",
                    "name": "q",
                    "labelText": "Query",
                    "primary": '//*[@id="q"]',
                    "xpath": '//*[@id="q"]',
                    "locators": [],
                }
            ],
        }
    }
    suite = RulesEngineV2(allowlist=["localhost"]).generate_suite(external_map)
    assert all("security" not in c.tags for c in suite.cases)
