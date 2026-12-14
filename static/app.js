// Client application script for AutoTestAI

document.addEventListener('DOMContentLoaded', () => {
    // DOM Elements
    const runBtn = document.getElementById('run-btn');
    const targetUrlInput = document.getElementById('target-url');
    const crawlDepthInput = document.getElementById('crawl-depth');
    const maxPagesInput = document.getElementById('max-pages');
    
    const enableLoginCheck = document.getElementById('enable-login');
    const loginDrawer = document.getElementById('login-drawer');
    const loginUrlInput = document.getElementById('login-url');
    const usernameInput = document.getElementById('login-username');
    const passwordInput = document.getElementById('login-password');
    
    const aiProviderSelect = document.getElementById('ai-provider');
    const apiKeyGroup = document.getElementById('api-key-group');
    const apiKeyInput = document.getElementById('api-key');
    const apiKeyLabel = document.getElementById('api-key-label');

    const appStatusDot = document.getElementById('app-status-dot');
    const appStatusText = document.getElementById('app-status-text');
    const consoleLog = document.getElementById('console-log');

    // Progress elements
    const progCrawl = document.getElementById('prog-crawl');
    const progElements = document.getElementById('prog-elements');
    const progAI = document.getElementById('prog-ai');
    const progCodegen = document.getElementById('prog-codegen');
    const progTest = document.getElementById('prog-test');
    
    // Tab Elements
    const tabButtons = document.querySelectorAll('.tab-btn');
    const tabContents = document.querySelectorAll('.tab-content');
    
    // Data containers
    const treeContainer = document.getElementById('tree-container');
    const testcasesTbody = document.getElementById('testcases-tbody');
    const codePreview = document.getElementById('code-preview');
    const runsTbody = document.getElementById('runs-tbody');
    const downloadExcelLink = document.getElementById('download-excel-link');
    const downloadPdfLink = document.getElementById('download-pdf-link');

    let pollInterval = null;

    // 1. Toggle Login Drawer
    enableLoginCheck.addEventListener('change', () => {
        if (enableLoginCheck.checked) {
            loginDrawer.classList.remove('d-none');
            // Preset login URL to target URL if empty
            if (!loginUrlInput.value) {
                loginUrlInput.value = targetUrlInput.value;
            }
        } else {
            loginDrawer.classList.add('d-none');
        }
    });

    // 2. Toggle API Key visibility based on AI engine selection
    aiProviderSelect.addEventListener('change', () => {
        const val = aiProviderSelect.value;
        if (val === 'rules') {
            apiKeyGroup.classList.add('d-none');
        } else {
            apiKeyGroup.classList.remove('d-none');
            apiKeyLabel.textContent = val === 'gemini' ? 'Gemini API Key' : 'OpenAI API Key';
            apiKeyInput.placeholder = val === 'gemini' ? 'AIzaSy...' : 'sk-...';
        }
    });

    // 3. Tab Navigation Switcher
    tabButtons.forEach(btn => {
        btn.addEventListener('click', () => {
            tabButtons.forEach(b => b.classList.remove('active'));
            tabContents.forEach(c => c.classList.remove('active'));

            btn.classList.add('active');
            const targetTab = document.getElementById(btn.dataset.tab);
            targetTab.classList.add('active');
        });
    });

    // 4. Run Execution Trigger
    runBtn.addEventListener('click', async () => {
        const targetUrl = targetUrlInput.value.trim();
        if (!targetUrl) {
            alert('Please enter a target application URL.');
            return;
        }

        // Gather payloads
        const payload = {
            url: targetUrl,
            crawl_depth: parseInt(crawlDepthInput.value) || 1,
            max_pages: parseInt(maxPagesInput.value) || 3,
            ai_provider: aiProviderSelect.value,
            api_key: apiKeyInput.value.trim() || null,
            login_info: null
        };

        if (enableLoginCheck.checked) {
            payload.login_info = {
                url: loginUrlInput.value.trim() || targetUrl,
                username: usernameInput.value.trim(),
                password: passwordInput.value.trim()
            };
        }

        // Reset UI Components
        resetProgressSteps();
        consoleLog.innerHTML = 'Starting scan process on remote target...';
        runBtn.disabled = true;
        appStatusDot.className = 'status-dot active';
        appStatusText.textContent = 'Running Scan';

        try {
            const res = await fetch('/api/run', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(payload)
            });
            const data = await res.json();
            
            if (data.status === 'ok') {
                logConsole('Background analysis engine started successfully.');
                // Start status polling
                startStatusPolling();
            } else {
                logConsole(`Error: ${data.message}`);
                resetRunButton();
            }
        } catch (err) {
            logConsole(`Execution request failed: ${err.message}`);
            resetRunButton();
        }
    });

    // Polling function
    function startStatusPolling() {
        if (pollInterval) clearInterval(pollInterval);
        
        pollInterval = setInterval(async () => {
            try {
                const res = await fetch('/api/status');
                const state = await res.json();

                // Append logs
                if (state.logs && state.logs.length > 0) {
                    consoleLog.innerHTML = state.logs.join('\n');
                    consoleLog.scrollTop = consoleLog.scrollHeight;
                }

                // Update steps
                updateProgressUI(state.current_step);

                // Update site element map if available
                if (state.page_map && Object.keys(state.page_map).length > 0) {
                    renderDOMTree(state.page_map);
                }

                // Update testcases if available
                if (state.testcases && state.testcases.length > 0) {
                    renderTestCases(state.testcases);
                }

                // Update code preview if available
                if (state.code) {
                    codePreview.textContent = state.code;
                }

                // If running completes
                if (state.status === 'completed') {
                    clearInterval(pollInterval);
                    logConsole('Process execution finished successfully.');
                    
                    // Render execution outputs
                    renderExecutionRuns(state.results);
                    
                    // Enable Download Links
                    downloadExcelLink.style.pointerEvents = 'auto';
                    downloadExcelLink.style.opacity = '1';
                    downloadPdfLink.style.pointerEvents = 'auto';
                    downloadPdfLink.style.opacity = '1';

                    // Update UI status
                    appStatusDot.className = 'status-dot';
                    appStatusText.textContent = 'Completed';
                    runBtn.disabled = false;
                    
                    // Mark all progress steps as complete
                    markAllProgressComplete();
                } else if (state.status === 'error') {
                    clearInterval(pollInterval);
                    logConsole(`Scan terminated due to engine error: ${state.error_message}`);
                    resetRunButton();
                }
            } catch (err) {
                console.error('Polling status error:', err);
            }
        }, 1000);
    }

    // Helper functions
    function logConsole(message) {
        const timestamp = new Date().toLocaleTimeString();
        consoleLog.innerHTML += `\n[${timestamp}] ${message}`;
        consoleLog.scrollTop = consoleLog.scrollHeight;
    }

    function resetRunButton() {
        appStatusDot.className = 'status-dot';
        appStatusText.textContent = 'Error / Stopped';
        runBtn.disabled = false;
    }

    function resetProgressSteps() {
        const items = [progCrawl, progElements, progAI, progCodegen, progTest];
        items.forEach(el => {
            el.className = 'progress-item';
        });
        
        // Reset downloads
        downloadExcelLink.style.pointerEvents = 'none';
        downloadExcelLink.style.opacity = '0.5';
        downloadPdfLink.style.pointerEvents = 'none';
        downloadPdfLink.style.opacity = '0.5';
        
        // Clear previews
        treeContainer.innerHTML = '<p style="color: var(--text-secondary); text-align: center; margin-top: 150px;">Run analysis to populate elements map.</p>';
        testcasesTbody.innerHTML = '<tr><td colspan="4" style="text-align: center; color: var(--text-secondary);">No test cases generated yet.</td></tr>';
        codePreview.textContent = '# Run the execution to review generated Python Playwright scripts.';
        runsTbody.innerHTML = '<tr><td colspan="5" style="text-align: center; color: var(--text-secondary);">Test execution outcomes will display here.</td></tr>';
    }

    function updateProgressUI(currentStep) {
        // Steps map
        const steps = ['crawl', 'elements', 'ai', 'codegen', 'test'];
        const items = [progCrawl, progElements, progAI, progCodegen, progTest];

        const activeIdx = steps.indexOf(currentStep);
        if (activeIdx === -1) return;

        for (let i = 0; i < items.length; i++) {
            if (i < activeIdx) {
                items[i].className = 'progress-item completed';
            } else if (i === activeIdx) {
                items[i].className = 'progress-item active';
            } else {
                items[i].className = 'progress-item';
            }
        }
    }

    function markAllProgressComplete() {
        const items = [progCrawl, progElements, progAI, progCodegen, progTest];
        items.forEach(el => {
            el.className = 'progress-item completed';
        });
    }

    // Dynamic Tree Renderer
    function renderDOMTree(pageMap) {
        treeContainer.innerHTML = '';
        const rootUl = document.createElement('ul');
        rootUl.className = 'site-tree';

        for (const [url, pageData] of Object.entries(pageMap)) {
            const pageLi = document.createElement('li');
            pageLi.className = 'tree-node';
            
            const titleSpan = document.createElement('span');
            titleSpan.className = 'node-title';
            titleSpan.textContent = `${pageData.page_name} (${pageData.elements.length} elements)`;
            pageLi.appendChild(titleSpan);

            const elUl = document.createElement('ul');
            elUl.className = 'element-list';

            pageData.elements.forEach(el => {
                const elLi = document.createElement('li');
                elLi.className = 'element-item';
                
                const typeBadge = document.createElement('span');
                typeBadge.className = 'element-type-badge';
                typeBadge.textContent = el.type || el.tagName;
                
                elLi.appendChild(typeBadge);
                elLi.appendChild(document.createTextNode(`${el.labelText || el.id || el.name} [xpath: ${el.xpath}]`));
                elUl.appendChild(elLi);
            });

            pageLi.appendChild(elUl);
            rootUl.appendChild(pageLi);
        }

        treeContainer.appendChild(rootUl);
    }

    // Test Cases Table Renderer
    function renderTestCases(testCases) {
        testcasesTbody.innerHTML = '';
        
        testCases.forEach(tc => {
            const tr = document.createElement('tr');
            
            const tdId = document.createElement('td');
            tdId.textContent = tc.id;
            tdId.style.fontWeight = '600';
            tr.appendChild(tdId);
            
            const tdName = document.createElement('td');
            tdName.textContent = tc.name;
            tr.appendChild(tdName);
            
            const tdDesc = document.createElement('td');
            tdDesc.textContent = tc.description;
            tr.appendChild(tdDesc);
            
            const tdActions = document.createElement('td');
            const actStrs = tc.actions.map(a => `${a.type.toUpperCase()}(${a.label || a.value})`);
            tdActions.textContent = actStrs.join(' → ');
            tdActions.style.fontSize = '0.8rem';
            tdActions.style.maxWidth = '250px';
            tdActions.style.overflow = 'hidden';
            tdActions.style.textOverflow = 'ellipsis';
            tr.appendChild(tdActions);
            
            testcasesTbody.appendChild(tr);
        });
    }

    // Test execution runs table renderer
    function renderExecutionRuns(results) {
        runsTbody.innerHTML = '';
        
        if (!results || results.length === 0) {
            runsTbody.innerHTML = '<tr><td colspan="5" style="text-align: center; color: var(--text-secondary);">No results captured.</td></tr>';
            return;
        }

        results.forEach(res => {
            const tr = document.createElement('tr');
            
            const tdId = document.createElement('td');
            tdId.textContent = res.id;
            tdId.style.fontWeight = '600';
            tr.appendChild(tdId);
            
            const tdName = document.createElement('td');
            tdName.textContent = res.name;
            tr.appendChild(tdName);
            
            // Status Badge
            const tdStatus = document.createElement('td');
            const badge = document.createElement('span');
            badge.className = `badge badge-${res.status === 'Pass' ? 'success' : 'failure'}`;
            badge.textContent = res.status.toUpperCase();
            tdStatus.appendChild(badge);
            tr.appendChild(tdStatus);
            
            const tdDur = document.createElement('td');
            tdDur.textContent = res.duration;
            tr.appendChild(tdDur);

            // Screenshot / Error details
            const tdDetail = document.createElement('td');
            if (res.status === 'Fail') {
                if (res.screenshot) {
                    const link = document.createElement('a');
                    link.className = 'screenshot-link';
                    // Endpoint will serve the static images
                    link.href = `/output/${res.screenshot}`;
                    link.target = '_blank';
                    link.textContent = 'View Error Screenshot';
                    tdDetail.appendChild(link);
                } else {
                    tdDetail.textContent = res.error ? res.error.substring(0, 50) + '...' : 'Assertion Failed';
                }
            } else {
                tdDetail.textContent = '-';
            }
            tr.appendChild(tdDetail);
            
            runsTbody.appendChild(tr);
        });
    }
});
