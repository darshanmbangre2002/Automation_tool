// Client application script for AutoTestAI (REST /api/v1 + SSE live progress)

document.addEventListener('DOMContentLoaded', () => {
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

    const progCrawl = document.getElementById('prog-crawl');
    const progElements = document.getElementById('prog-elements');
    const progAI = document.getElementById('prog-ai');
    const progCodegen = document.getElementById('prog-codegen');
    const progTest = document.getElementById('prog-test');

    const tabButtons = document.querySelectorAll('.tab-btn');
    const tabContents = document.querySelectorAll('.tab-content');

    const treeContainer = document.getElementById('tree-container');
    const testcasesTbody = document.getElementById('testcases-tbody');
    const codePreview = document.getElementById('code-preview');
    const runsTbody = document.getElementById('runs-tbody');
    const downloadExcelLink = document.getElementById('download-excel-link');
    const downloadPdfLink = document.getElementById('download-pdf-link');

    let eventSource = null;

    enableLoginCheck.addEventListener('change', () => {
        if (enableLoginCheck.checked) {
            loginDrawer.classList.remove('d-none');
            if (!loginUrlInput.value) {
                loginUrlInput.value = targetUrlInput.value;
            }
        } else {
            loginDrawer.classList.add('d-none');
        }
    });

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

    tabButtons.forEach(btn => {
        btn.addEventListener('click', () => {
            tabButtons.forEach(b => b.classList.remove('active'));
            tabContents.forEach(c => c.classList.remove('active'));
            btn.classList.add('active');
            document.getElementById(btn.dataset.tab).classList.add('active');
        });
    });

    async function ensureProjectAndEnvironment(targetUrl) {
        const projName = 'Web UI Project';
        const listRes = await fetch('/api/v1/projects?limit=100');
        const listData = await listRes.json();
        let project = (listData.items || []).find(p => p.name === projName);
        if (!project) {
            const createRes = await fetch('/api/v1/projects', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    name: projName,
                    description: 'Runs triggered from the AutoTestAI web UI',
                    base_url: targetUrl,
                }),
            });
            project = await createRes.json();
        }

        let environmentId = null;
        if (enableLoginCheck.checked) {
            const envName = `ui-login-${Date.now()}`;
            const envRes = await fetch(`/api/v1/projects/${project.id}/environments`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    name: envName,
                    base_url: targetUrl,
                    credential: {
                        label: 'ui-credential',
                        login_url: loginUrlInput.value.trim() || targetUrl,
                        username: usernameInput.value.trim(),
                        password: passwordInput.value.trim(),
                    },
                }),
            });
            if (envRes.ok) {
                const envData = await envRes.json();
                environmentId = envData.id;
            }
        }
        return { projectId: project.id, environmentId };
    }

    runBtn.addEventListener('click', async () => {
        const targetUrl = targetUrlInput.value.trim();
        if (!targetUrl) {
            alert('Please enter a target application URL.');
            return;
        }

        resetProgressSteps();
        consoleLog.textContent = 'Submitting run to /api/v1/runs...';
        runBtn.disabled = true;
        appStatusDot.className = 'status-dot active';
        appStatusText.textContent = 'Queued';

        try {
            const { projectId, environmentId } = await ensureProjectAndEnvironment(targetUrl);
            const payload = {
                project_id: projectId,
                environment_id: environmentId,
                target_url: targetUrl,
                crawl_depth: parseInt(crawlDepthInput.value, 10) || 1,
                max_pages: parseInt(maxPagesInput.value, 10) || 3,
                ai_provider: aiProviderSelect.value,
                safe_mode: true,
            };

            const res = await fetch('/api/v1/runs', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(payload),
            });
            const data = await res.json();
            if (!res.ok) {
                const msg = data.error ? data.error.message : 'Failed to create run';
                logConsole(`Error: ${msg}`);
                resetRunButton();
                return;
            }

            logConsole(`Run ${data.id} queued (job ${data.job_id}). Make sure 'autotestai worker' is running.`);
            subscribeToRunEvents(data.id);
        } catch (err) {
            logConsole(`Execution request failed: ${err.message}`);
            resetRunButton();
        }
    });

    function subscribeToRunEvents(runId) {
        if (eventSource) {
            eventSource.close();
        }
        eventSource = new EventSource(`/api/v1/runs/${runId}/events`);

        const handleSnapshot = async (event) => {
            const state = JSON.parse(event.data);
            appStatusText.textContent = state.status.toUpperCase();
            updateProgressFromStages(state.stages || []);
            logConsole(`Run ${state.run_id}: status=${state.status} stage=${state.current_stage}`);

            if (state.pages_count > 0) {
                await refreshPages(runId);
            }
            if (state.test_cases_count > 0) {
                await refreshTestCases(runId);
            }
            await refreshCodePreview(state.artifacts || []);

            if (state.status === 'completed') {
                eventSource.close();
                eventSource = null;
                await refreshResults(runId);
                enableReportDownloads(state.artifacts || []);
                appStatusDot.className = 'status-dot';
                appStatusText.textContent = 'Completed';
                runBtn.disabled = false;
                markAllProgressComplete();
                logConsole(`Run ${runId} completed.`);
            } else if (state.status === 'failed' || state.status === 'cancelled') {
                eventSource.close();
                eventSource = null;
                await refreshResults(runId);
                logConsole(`Run ${runId} ended with ${state.status}: ${state.error_message || ''}`);
                resetRunButton();
            }
        };

        eventSource.addEventListener('progress', handleSnapshot);
        eventSource.addEventListener('done', handleSnapshot);
        eventSource.onerror = () => {
            logConsole('SSE stream disconnected.');
            if (eventSource) {
                eventSource.close();
                eventSource = null;
            }
            resetRunButton();
        };
    }

    async function refreshPages(runId) {
        const res = await fetch(`/api/v1/runs/${runId}/pages?limit=100`);
        if (!res.ok) return;
        const data = await res.json();
        renderDOMTree(data.items || []);
    }

    async function refreshTestCases(runId) {
        const res = await fetch(`/api/v1/test-cases?run_id=${runId}&limit=100`);
        if (!res.ok) return;
        const data = await res.json();
        renderTestCases(data.items || []);
    }

    async function refreshCodePreview(artifacts) {
        const codeArt = artifacts.find(
            a => a.kind === 'code' && a.storage_key.endsWith('test_generated_suite.py')
        );
        if (!codeArt) return;
        const res = await fetch(`/api/v1/artifacts/${codeArt.id}/download`);
        if (res.ok) {
            codePreview.textContent = await res.text();
        }
    }

    async function refreshResults(runId) {
        const res = await fetch(`/api/v1/runs/${runId}/results?limit=200`);
        if (!res.ok) return;
        const data = await res.json();
        renderExecutionRuns(data.items || []);
    }

    function enableReportDownloads(artifacts) {
        const xlsx = artifacts.find(a => a.storage_key.endsWith('.xlsx'));
        const pdf = artifacts.find(a => a.storage_key.endsWith('.pdf'));
        if (xlsx) {
            downloadExcelLink.href = `/api/v1/artifacts/${xlsx.id}/download`;
            downloadExcelLink.style.pointerEvents = 'auto';
            downloadExcelLink.style.opacity = '1';
        }
        if (pdf) {
            downloadPdfLink.href = `/api/v1/artifacts/${pdf.id}/download`;
            downloadPdfLink.style.pointerEvents = 'auto';
            downloadPdfLink.style.opacity = '1';
        }
    }

    function logConsole(message) {
        const timestamp = new Date().toLocaleTimeString();
        consoleLog.textContent += `\n[${timestamp}] ${message}`;
        consoleLog.scrollTop = consoleLog.scrollHeight;
    }

    function resetRunButton() {
        appStatusDot.className = 'status-dot';
        appStatusText.textContent = 'Error / Stopped';
        runBtn.disabled = false;
    }

    function resetProgressSteps() {
        [progCrawl, progElements, progAI, progCodegen, progTest].forEach(el => {
            el.className = 'progress-item';
        });
        downloadExcelLink.style.pointerEvents = 'none';
        downloadExcelLink.style.opacity = '0.5';
        downloadPdfLink.style.pointerEvents = 'none';
        downloadPdfLink.style.opacity = '0.5';
        treeContainer.innerHTML = '<p style="color: var(--text-secondary); text-align: center; margin-top: 150px;">Run analysis to populate elements map.</p>';
        testcasesTbody.innerHTML = '<tr><td colspan="4" style="text-align: center; color: var(--text-secondary);">No test cases generated yet.</td></tr>';
        codePreview.textContent = '# Run the execution to review generated Python Playwright scripts.';
        runsTbody.innerHTML = '<tr><td colspan="5" style="text-align: center; color: var(--text-secondary);">Test execution outcomes will display here.</td></tr>';
    }

    function updateProgressFromStages(stages) {
        const map = {
            crawl: progCrawl,
            extract: progElements,
            design: progAI,
            compile: progCodegen,
            execute: progTest,
        };
        stages.forEach(st => {
            const el = map[st.stage_name];
            if (!el) return;
            if (st.status === 'completed') {
                el.className = 'progress-item completed';
            } else if (st.status === 'running') {
                el.className = 'progress-item active';
            } else {
                el.className = 'progress-item';
            }
        });
    }

    function markAllProgressComplete() {
        [progCrawl, progElements, progAI, progCodegen, progTest].forEach(el => {
            el.className = 'progress-item completed';
        });
    }

    function renderDOMTree(pages) {
        treeContainer.innerHTML = '';
        const rootUl = document.createElement('ul');
        rootUl.className = 'site-tree';

        pages.forEach(pageData => {
            const pageLi = document.createElement('li');
            pageLi.className = 'tree-node';

            const titleSpan = document.createElement('span');
            titleSpan.className = 'node-title';
            titleSpan.textContent = `${pageData.title || pageData.url} (${pageData.elements.length} elements)`;
            pageLi.appendChild(titleSpan);

            const elUl = document.createElement('ul');
            elUl.className = 'element-list';

            pageData.elements.forEach(el => {
                const elLi = document.createElement('li');
                elLi.className = 'element-item';

                const typeBadge = document.createElement('span');
                typeBadge.className = 'element-type-badge';
                typeBadge.textContent = el.element_type || el.tag_name;

                elLi.appendChild(typeBadge);
                elLi.appendChild(document.createTextNode(`${el.label_text} [xpath: ${el.primary_xpath}]`));
                elUl.appendChild(elLi);
            });

            pageLi.appendChild(elUl);
            rootUl.appendChild(pageLi);
        });

        treeContainer.appendChild(rootUl);
    }

    function renderTestCases(testCases) {
        testcasesTbody.innerHTML = '';
        testCases.forEach(tc => {
            const tr = document.createElement('tr');
            const tdId = document.createElement('td');
            tdId.textContent = tc.tc_code;
            tdId.style.fontWeight = '600';
            tr.appendChild(tdId);

            const tdName = document.createElement('td');
            tdName.textContent = tc.name;
            tr.appendChild(tdName);

            const tdDesc = document.createElement('td');
            tdDesc.textContent = tc.description;
            tr.appendChild(tdDesc);

            const tdActions = document.createElement('td');
            const actions = (tc.ir_json && tc.ir_json.actions) || [];
            tdActions.textContent = actions.map(a => `${a.type.toUpperCase()}(${a.label || a.value})`).join(' -> ');
            tdActions.style.fontSize = '0.8rem';
            tdActions.style.maxWidth = '250px';
            tdActions.style.overflow = 'hidden';
            tdActions.style.textOverflow = 'ellipsis';
            tr.appendChild(tdActions);

            testcasesTbody.appendChild(tr);
        });
    }

    function renderExecutionRuns(results) {
        runsTbody.innerHTML = '';
        if (!results || results.length === 0) {
            runsTbody.innerHTML = '<tr><td colspan="5" style="text-align: center; color: var(--text-secondary);">No results captured.</td></tr>';
            return;
        }

        results.forEach(res => {
            const tr = document.createElement('tr');
            const tdId = document.createElement('td');
            tdId.textContent = res.tc_code;
            tdId.style.fontWeight = '600';
            tr.appendChild(tdId);

            const tdName = document.createElement('td');
            tdName.textContent = res.name;
            tr.appendChild(tdName);

            const tdStatus = document.createElement('td');
            const badge = document.createElement('span');
            badge.className = `badge badge-${res.status === 'Pass' ? 'success' : 'failure'}`;
            badge.textContent = res.status.toUpperCase();
            tdStatus.appendChild(badge);
            tr.appendChild(tdStatus);

            const tdDur = document.createElement('td');
            tdDur.textContent = `${Number(res.duration_seconds || 0).toFixed(2)}s`;
            tr.appendChild(tdDur);

            const tdDetail = document.createElement('td');
            const ss = res.evidence_json && res.evidence_json.screenshot;
            if (res.status === 'Fail' && ss) {
                const link = document.createElement('a');
                link.className = 'screenshot-link';
                link.href = `/output/${ss}`;
                link.target = '_blank';
                link.textContent = 'View Error Screenshot';
                tdDetail.appendChild(link);
            } else if (res.error_message) {
                tdDetail.textContent = res.error_message.substring(0, 80);
            } else if (res.skip_reason) {
                tdDetail.textContent = res.skip_reason;
            } else {
                tdDetail.textContent = '-';
            }
            tr.appendChild(tdDetail);

            runsTbody.appendChild(tr);
        });
    }
});
