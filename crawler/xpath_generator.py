# JavaScript helper to generate robust, clean, and unique XPaths for any DOM element.
# This script runs inside the browser context for maximum accuracy.

XPATH_GENERATION_JS = """
function getElementXPath(element) {
    if (!element) return null;
    
    // 1. Try ID
    if (element.id) {
        return `//*[@id="${element.id}"]`;
    }
    
    // 2. Try unique name attribute
    if (element.name) {
        const sameName = document.querySelectorAll(`[name="${element.name}"]`);
        if (sameName.length === 1) {
            return `//*[@name="${element.name}"]`;
        }
    }
    
    // 3. Try unique data-testid or data-qa
    const testIdAttrs = ['data-testid', 'data-qa', 'data-cy'];
    for (const attr of testIdAttrs) {
        const val = element.getAttribute(attr);
        if (val) {
            const matches = document.querySelectorAll(`[${attr}="${val}"]`);
            if (matches.length === 1) {
                return `//*[@${attr}="${val}"]`;
            }
        }
    }

    // 4. Try unique placeholder for inputs
    if (element.tagName.toLowerCase() === 'input' || element.tagName.toLowerCase() === 'textarea') {
        const placeholder = element.getAttribute('placeholder');
        if (placeholder) {
            const matches = document.querySelectorAll(`input[placeholder="${placeholder}"], textarea[placeholder="${placeholder}"]`);
            if (matches.length === 1) {
                return `//${element.tagName.toLowerCase()}[@placeholder="${placeholder}"]`;
            }
        }
    }

    // 5. Try button text content
    if (element.tagName.toLowerCase() === 'button' && element.textContent && element.textContent.trim()) {
        const txt = element.textContent.trim().replace(/"/g, '\\"');
        const matches = Array.from(document.querySelectorAll('button')).filter(el => el.textContent.trim() === txt);
        if (matches.length === 1) {
            return `//button[text()="${txt}"]`;
        }
    }

    // 6. Fallback: Structural path
    let paths = [];
    for (; element && element.nodeType === Node.ELEMENT_NODE; element = element.parentNode) {
        let index = 0;
        let hasSiblings = false;
        
        for (let sibling = element.previousSibling; sibling; sibling = sibling.previousSibling) {
            if (sibling.nodeType === Node.DOCUMENT_TYPE_NODE) continue;
            if (sibling.nodeName === element.nodeName) {
                index++;
            }
        }
        
        for (let sibling = element.nextSibling; sibling; sibling = sibling.nextSibling) {
            if (sibling.nodeName === element.nodeName) {
                hasSiblings = true;
                break;
            }
        }
        
        const tagName = element.nodeName.toLowerCase();
        const pathIndex = (index > 0 || hasSiblings) ? `[${index + 1}]` : '';
        paths.unshift(tagName + pathIndex);
    }
    
    return paths.length ? '/' + paths.join('/') : null;
}
"""

def get_xpath_js_wrapper(element_selector_js):
    """
    Returns a JS snippet that resolves XPath using the getElementXPath function.
    """
    return f"""
    () => {{
        {XPATH_GENERATION_JS}
        const el = {element_selector_js};
        return getElementXPath(el);
    }}
    """
