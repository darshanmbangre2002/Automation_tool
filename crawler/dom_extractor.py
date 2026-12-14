import logging
from playwright.async_api import Page
from crawler.xpath_generator import XPATH_GENERATION_JS

logger = logging.getLogger("DOMExtractor")

class DOMExtractor:
    def __init__(self, page: Page):
        self.page = page

    async def extract_page_data(self):
        """
        Runs browser evaluation to extract metadata of all form inputs,
        buttons, dropdowns, and textareas, along with their unique XPaths.
        """
        try:
            extraction_js = f"""
            () => {{
                {XPATH_GENERATION_JS}

                const elements = [];
                const selectors = ['input', 'select', 'textarea', 'button', '[role="button"]'];
                const elementsToExtract = document.querySelectorAll(selectors.join(','));
                
                elementsToExtract.forEach((el) => {{
                    // Skip hidden elements, but allow styled checkbox/radios that might report 0 width/height
                    const style = window.getComputedStyle(el);
                    const isHidden = style.display === 'none' || style.visibility === 'hidden';
                    const hasNoSize = el.offsetWidth === 0 && el.offsetHeight === 0;
                    
                    const isCheckboxOrRadio = el.tagName.toLowerCase() === 'input' && 
                                              (el.type === 'checkbox' || el.type === 'radio');
                    
                    if (isHidden || (hasNoSize && !isCheckboxOrRadio)) {{
                        return;
                    }}
                    
                    const tagName = el.tagName.toLowerCase();
                    let type = el.getAttribute('type') || '';
                    if (tagName === 'select') type = 'select';
                    if (tagName === 'textarea') type = 'textarea';
                    if (tagName === 'button' || el.getAttribute('role') === 'button') type = 'button';
                    
                    // Handle buttons represented by inputs
                    if (tagName === 'input' && (type === 'submit' || type === 'button' || type === 'reset')) {{
                        type = 'button';
                    }}

                    // Resolve label text
                    let labelText = el.getAttribute('aria-label') || el.getAttribute('placeholder') || el.getAttribute('title') || '';
                    
                    if (!labelText && el.id) {{
                        const labelEl = document.querySelector(`label[for="${{el.id}}"]`);
                        if (labelEl) labelText = labelEl.textContent.trim();
                    }}
                    
                    if (!labelText) {{
                        const parentLabel = el.closest('label');
                        if (parentLabel) labelText = parentLabel.textContent.trim();
                    }}

                    // Strip extra whitespaces
                    labelText = labelText.replace(/\\s+/g, ' ').trim();
                    if (!labelText && type === 'button') {{
                        labelText = el.textContent.trim() || el.value || '';
                    }}

                    // Extract options for select elements
                    let options = [];
                    if (tagName === 'select') {{
                        options = Array.from(el.options).map(opt => ({{
                            text: opt.textContent.trim(),
                            value: opt.value
                        }}));
                    }}

                    const xpath = getElementXPath(el);
                    if (xpath) {{
                        elements.push({{
                            tagName: tagName,
                            type: type,
                            id: el.id || '',
                            name: el.name || '',
                            labelText: labelText || el.name || el.id || type || 'element',
                            xpath: xpath,
                            value: el.value || '',
                            options: options,
                            required: el.hasAttribute('required'),
                            placeholder: el.getAttribute('placeholder') || ''
                        }});
                    }}
                }});

                return {{
                    title: document.title,
                    url: window.location.href,
                    elements: elements
                }};
            }}
            """
            
            data = await self.page.evaluate(extraction_js)
            return data
        except Exception as e:
            logger.error(f"Error during DOM extraction: {e}")
            return {"title": "Error", "url": self.page.url, "elements": []}
