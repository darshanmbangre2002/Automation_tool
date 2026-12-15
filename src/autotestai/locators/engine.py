from __future__ import annotations

import logging
import re
from typing import Any

from playwright.async_api import Error as PlaywrightAsyncError
from playwright.async_api import Frame, Locator, Page

from autotestai.ir.schema import ElementFingerprint, LocatorCandidate, TargetLocator

logger = logging.getLogger("autotestai.locators")

UNSTABLE_ID_RE = re.compile(
    r"([0-9a-f]{8}-[0-9a-f]{4}-|^[a-zA-Z_-]*\d{5,}$|:[a-z0-9]{2,}:)", re.IGNORECASE
)

STRATEGY_RANKS: dict[str, int] = {
    "test_id": 1,
    "role_name": 2,
    "label": 3,
    "id_or_name": 4,
    "placeholder": 5,
    "text": 6,
    "css": 7,
    "rel_xpath": 8,
    "abs_xpath": 9,
}

_EXTRACTION_JS = r"""
() => {
    const collectNodes = (root, inShadow = false) => {
        const out = [];
        const selector = [
            'input', 'select', 'textarea', 'button', 'a[href]',
            '[role="button"]', '[role="link"]', '[role="textbox"]',
            '[role="checkbox"]', '[role="radio"]', '[role="combobox"]', '[role="tab"]'
        ].join(',');
        const matches = root.querySelectorAll(selector);
        matches.forEach(el => out.push({ el, inShadow }));
        const all = root.querySelectorAll('*');
        all.forEach(host => {
            if (host.shadowRoot) {
                out.push(...collectNodes(host.shadowRoot, true));
            }
        });
        return out;
    };

    const getAbsXPath = (element) => {
        if (!element) return '';
        const paths = [];
        for (let cur = element; cur && cur.nodeType === Node.ELEMENT_NODE; cur = cur.parentNode) {
            let index = 0;
            let hasSiblings = false;
            for (let sib = cur.previousSibling; sib; sib = sib.previousSibling) {
                if (sib.nodeType === Node.DOCUMENT_TYPE_NODE) continue;
                if (sib.nodeName === cur.nodeName) index++;
            }
            for (let sib = cur.nextSibling; sib; sib = sib.nextSibling) {
                if (sib.nodeName === cur.nodeName) { hasSiblings = true; break; }
            }
            const tag = cur.nodeName.toLowerCase();
            const part = (index > 0 || hasSiblings) ? `${tag}[${index + 1}]` : tag;
            paths.unshift(part);
        }
        return paths.length ? '/' + paths.join('/') : '';
    };

    const inferRole = (el, tagName, inputType) => {
        const explicit = (el.getAttribute('role') || '').trim().toLowerCase();
        if (explicit) return explicit;
        if (tagName === 'button') return 'button';
        if (tagName === 'a' && el.hasAttribute('href')) return 'link';
        if (tagName === 'select') return 'combobox';
        if (tagName === 'textarea') return 'textbox';
        if (tagName === 'input') {
            if (inputType === 'submit' || inputType === 'button' || inputType === 'reset') return 'button';
            if (inputType === 'checkbox') return 'checkbox';
            if (inputType === 'radio') return 'radio';
            if (inputType === 'search') return 'searchbox';
            if (inputType === 'number') return 'spinbutton';
            return 'textbox';
        }
        return '';
    };

    const getLabelText = (el) => {
        let lbl = el.getAttribute('aria-label') || '';
        const labelledBy = el.getAttribute('aria-labelledby');
        if (!lbl && labelledBy) {
            const parts = labelledBy.split(/\s+/).map(id => {
                const ref = document.getElementById(id);
                return ref ? ref.textContent.trim() : '';
            }).filter(Boolean);
            lbl = parts.join(' ');
        }
        if (!lbl && el.id) {
            const root = el.getRootNode();
            const labelEl = (root.querySelector ? root : document).querySelector(`label[for="${CSS.escape(el.id)}"]`);
            if (labelEl) lbl = labelEl.textContent.trim();
        }
        if (!lbl) {
            const parentLabel = el.closest('label');
            if (parentLabel) lbl = parentLabel.textContent.trim();
        }
        return lbl.replace(/\s+/g, ' ').trim();
    };

    const getNeighborText = (el) => {
        const parts = [];
        if (el.previousElementSibling) {
            parts.push(el.previousElementSibling.textContent.trim());
        }
        const parent = el.parentElement;
        if (parent) {
            const cloneText = (parent.textContent || '').replace(/\s+/g, ' ').trim();
            if (cloneText) parts.push(cloneText);
        }
        return parts.join(' | ').slice(0, 160);
    };

    const buildCss = (el, tagName) => {
        if (el.id) return `#${CSS.escape(el.id)}`;
        const name = el.getAttribute('name');
        if (name) return `${tagName}[name="${name.replace(/"/g, '\\"')}"]`;
        const clsList = typeof el.className === 'string'
            ? el.className.trim().split(/\s+/).filter(c => c && !/\d{4,}/.test(c)).slice(0, 2)
            : [];
        if (clsList.length) {
            return `${tagName}.${clsList.map(c => CSS.escape(c)).join('.')}`;
        }
        return tagName;
    };

    const rawItems = collectNodes(document, false);
    const elements = [];
    const seen = new Set();

    for (const { el, inShadow } of rawItems) {
        if (seen.has(el)) continue;
        seen.add(el);

        const style = window.getComputedStyle(el);
        const isHidden = style.display === 'none' || style.visibility === 'hidden';
        const hasNoSize = el.offsetWidth === 0 && el.offsetHeight === 0;
        const tagName = el.tagName.toLowerCase();
        const rawType = (el.getAttribute('type') || '').toLowerCase();
        const isCheckboxOrRadio = tagName === 'input' && (rawType === 'checkbox' || rawType === 'radio');
        if (isHidden || (hasNoSize && !isCheckboxOrRadio)) continue;
        if (tagName === 'input' && rawType === 'hidden') continue;

        let type = rawType || (tagName === 'input' ? 'text' : tagName);
        if (tagName === 'select') type = 'select';
        if (tagName === 'textarea') type = 'textarea';
        if (tagName === 'a') type = 'link';
        if (tagName === 'button' || el.getAttribute('role') === 'button') type = 'button';
        if (tagName === 'input' && ['submit', 'button', 'reset'].includes(rawType)) type = 'button';

        const labelText = getLabelText(el);
        const placeholder = (el.getAttribute('placeholder') || '').trim();
        const titleAttr = (el.getAttribute('title') || '').trim();
        const visibleText = (el.innerText || el.textContent || '').replace(/\s+/g, ' ').trim();
        const role = inferRole(el, tagName, rawType);

        let accessibleName = labelText;
        if (!accessibleName && (type === 'button' || type === 'link')) {
            accessibleName = visibleText || (el.value || '').trim() || titleAttr;
        }
        if (!accessibleName) {
            accessibleName = placeholder || titleAttr;
        }

        let testIdAttr = '';
        let testIdVal = '';
        for (const attr of ['data-testid', 'data-qa', 'data-cy', 'data-test']) {
            const val = el.getAttribute(attr);
            if (val && val.trim()) {
                testIdAttr = attr;
                testIdVal = val.trim();
                break;
            }
        }

        let options = [];
        if (tagName === 'select') {
            options = Array.from(el.options).map(opt => ({
                text: opt.textContent.trim(),
                value: opt.value
            }));
        }

        const absXpath = inShadow ? '' : getAbsXPath(el);
        const cssSelector = buildCss(el, tagName);
        const attrsSummary = Array.from(el.attributes || [])
            .map(a => `${a.name}=${a.value}`)
            .join(' ');

        elements.push({
            tagName,
            type,
            id: el.id || '',
            name: el.getAttribute('name') || '',
            role,
            accessibleName,
            labelText: labelText || placeholder || visibleText || el.getAttribute('name') || el.id || type,
            visibleText,
            placeholder,
            testIdAttr,
            testIdVal,
            cssSelector,
            absXpath,
            value: el.value || '',
            options,
            required: el.hasAttribute('required') || el.getAttribute('aria-required') === 'true',
            maxLength: el.maxLength > 0 ? el.maxLength : null,
            ariaLabel: el.getAttribute('aria-label') || '',
            className: typeof el.className === 'string' ? el.className : '',
            attributesText: attrsSummary,
            neighborText: getNeighborText(el),
            inShadowDom: inShadow
        });
    }

    return {
        title: document.title,
        url: window.location.href,
        elements
    };
}
"""


def _escape_attr(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"')


def is_stable_identifier(ident: str) -> bool:
    """Heuristic check for whether an id/name looks stable across builds."""
    if not ident.strip():
        return False
    return UNSTABLE_ID_RE.search(ident) is None


def build_candidates_for_raw_element(raw: dict[str, Any]) -> list[LocatorCandidate]:
    """Build ranked locator candidates from raw extracted DOM metadata."""
    candidates: list[LocatorCandidate] = []
    seen_values: set[str] = set()

    def _add(strategy: str, value: str, *, is_fragile: bool = False) -> None:
        cleaned = value.strip()
        if not cleaned or cleaned in seen_values:
            return
        seen_values.add(cleaned)
        candidates.append(
            LocatorCandidate(
                strategy=strategy,
                value=cleaned,
                rank=STRATEGY_RANKS[strategy],
                is_fragile=is_fragile,
                unique_count=1,
            )
        )

    tag = str(raw.get("tagName", "div"))
    test_attr = str(raw.get("testIdAttr", "")).strip()
    test_val = str(raw.get("testIdVal", "")).strip()
    if test_attr and test_val:
        _add("test_id", f'[{test_attr}="{_escape_attr(test_val)}"]')

    role = str(raw.get("role", "")).strip()
    acc_name = str(raw.get("accessibleName", "")).strip()
    if role and acc_name and len(acc_name) <= 100:
        _add("role_name", f'role={role}[name="{_escape_attr(acc_name)}"]')

    label_text = str(raw.get("labelText", "")).strip()
    if label_text and raw.get("type") not in ("button", "link") and len(label_text) <= 100:
        # Prefer attribute/label selector when explicit label exists
        if raw.get("ariaLabel"):
            _add("label", f'[aria-label="{_escape_attr(str(raw["ariaLabel"]))}"]')
        elif raw.get("id") or label_text:
            _add("label", f'label={label_text}')

    el_id = str(raw.get("id", "")).strip()
    el_name = str(raw.get("name", "")).strip()
    if el_id:
        _add(
            "id_or_name",
            f'//*[@id="{_escape_attr(el_id)}"]',
            is_fragile=not is_stable_identifier(el_id),
        )
    elif el_name:
        _add(
            "id_or_name",
            f'//{tag}[@name="{_escape_attr(el_name)}"]',
            is_fragile=not is_stable_identifier(el_name),
        )

    placeholder = str(raw.get("placeholder", "")).strip()
    if placeholder:
        _add("placeholder", f'//{tag}[@placeholder="{_escape_attr(placeholder)}"]')

    visible_text = str(raw.get("visibleText", "")).strip()
    if visible_text and raw.get("type") in ("button", "link") and len(visible_text) <= 80:
        _add("text", f'//{tag}[normalize-space(.)="{_escape_attr(visible_text)}"]')

    css_sel = str(raw.get("cssSelector", "")).strip()
    if css_sel:
        _add("css", css_sel)

    if el_name and el_id:
        _add("rel_xpath", f'//{tag}[@name="{_escape_attr(el_name)}"]')
    elif test_attr and test_val:
        _add("rel_xpath", f'//{tag}[@{test_attr}="{_escape_attr(test_val)}"]')

    abs_xpath = str(raw.get("absXpath", "")).strip()
    if abs_xpath:
        formatted_abs = (
            abs_xpath if abs_xpath.startswith("xpath=") else f"xpath={abs_xpath}"
        )
        _add("abs_xpath", formatted_abs, is_fragile=True)

    candidates.sort(key=lambda c: c.rank)
    return candidates


def playwright_locator_for_candidate(
    page: Page | Frame, candidate: LocatorCandidate
) -> Locator:
    """Convert a LocatorCandidate into a Playwright Locator object."""
    val = candidate.value
    if candidate.strategy == "label" and val.startswith("label="):
        return page.get_by_label(val[len("label=") :], exact=True)
    if val.startswith("/") and not val.startswith("//"):
        return page.locator(f"xpath={val}")
    return page.locator(val)


async def score_candidate_uniqueness(
    page: Page | Frame,
    candidates: list[LocatorCandidate],
) -> list[LocatorCandidate]:
    """Measure locator.count() at crawl time and prefer unique (count == 1) candidates."""
    scored: list[LocatorCandidate] = []
    for cand in candidates:
        try:
            count = await playwright_locator_for_candidate(page, cand).count()
        except PlaywrightAsyncError:
            count = 0
        scored.append(cand.model_copy(update={"unique_count": int(count)}))

    # Order unique candidates first by rank, then non-unique fallback candidates
    scored.sort(
        key=lambda c: (
            0 if c.unique_count == 1 else (1 if c.unique_count > 1 else 2),
            c.is_fragile,
            c.rank,
        )
    )
    return scored


async def extract_elements_from_target(
    target: Page | Frame,
    *,
    check_uniqueness: bool = True,
) -> dict[str, Any]:
    """Extract elements, ranked locator candidates, and fingerprints from a Page or Frame."""
    data = await target.evaluate(_EXTRACTION_JS)
    raw_elements: list[dict[str, Any]] = data.get("elements", [])
    enriched: list[dict[str, Any]] = []

    for raw in raw_elements:
        candidates = build_candidates_for_raw_element(raw)
        if check_uniqueness:
            candidates = await score_candidate_uniqueness(target, candidates)
        if not candidates:
            continue

        best = candidates[0]
        fingerprint = ElementFingerprint(
            tag=str(raw.get("tagName", "")),
            role=str(raw.get("role", "")),
            label=str(raw.get("labelText", "")),
            neighbor_text=str(raw.get("neighborText", "")),
        )
        target_locator = TargetLocator(
            primary=best.value,
            strategy=best.strategy,
            candidates=candidates,
            fingerprint=fingerprint,
        )

        # Preserve Phase 0/2 keys alongside full T2 locator & fingerprint metadata
        xpath_fallback = next(
            (
                c.value
                for c in candidates
                if c.value.startswith("/") or c.value.startswith("xpath=")
            ),
            best.value,
        )
        enriched.append(
            {
                "tagName": raw["tagName"],
                "type": raw["type"],
                "id": raw["id"],
                "name": raw["name"],
                "role": raw["role"],
                "labelText": raw["labelText"],
                "xpath": xpath_fallback,
                "primary": target_locator.primary,
                "strategy": target_locator.strategy,
                "locators": [c.model_dump() for c in candidates],
                "fingerprint": fingerprint.model_dump(),
                "value": raw.get("value", ""),
                "options": raw.get("options", []),
                "required": bool(raw.get("required", False)),
                "maxLength": raw.get("maxLength"),
                "placeholder": raw.get("placeholder", ""),
                "ariaLabel": raw.get("ariaLabel", ""),
                "className": raw.get("className", ""),
                "attributesText": raw.get("attributesText", ""),
                "inShadowDom": bool(raw.get("inShadowDom", False)),
            }
        )

    return {
        "title": data.get("title", ""),
        "url": data.get("url", ""),
        "elements": enriched,
    }
