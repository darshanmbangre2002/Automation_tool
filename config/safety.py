from __future__ import annotations

import re
from typing import Any

DESTRUCTIVE_PATTERN = re.compile(
    r"(?<![a-z])("
    r"delete|remove|logout|log[\s_-]?out|sign[\s_-]?out|"
    r"purchase|confirm[\s_-]?order|"
    r"pay(?=[A-Z0-9_\s-]|$)"
    r")(?![a-z])",
    re.IGNORECASE,
)


def find_destructive_match(*texts: str) -> str | None:
    """Return the matched destructive keyword if any input text/attribute is unsafe."""
    for text in texts:
        if not text:
            continue
        match = DESTRUCTIVE_PATTERN.search(text)
        if match:
            return match.group(1).lower()
    return None


def element_destructive_reason(element: dict[str, Any]) -> str | None:
    """Inspect an extracted DOM element's text and attributes for destructive controls."""
    matched = find_destructive_match(
        str(element.get("labelText", "")),
        str(element.get("id", "")),
        str(element.get("name", "")),
        str(element.get("value", "")),
        str(element.get("placeholder", "")),
        str(element.get("xpath", "")),
        str(element.get("ariaLabel", "")),
        str(element.get("className", "")),
        str(element.get("attributesText", "")),
    )
    if not matched:
        return None
    label = element.get("labelText") or element.get("id") or element.get("name") or "control"
    return f"Safe mode skipped destructive control '{label}' (matched '{matched}')"
