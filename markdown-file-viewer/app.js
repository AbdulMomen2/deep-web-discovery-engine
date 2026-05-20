/**
 * OMNIVIEW PRO - CORE ENGINE
 * A high-performance, ultra-premium file rendering engine.
 */

// Application State
const state = {
    tabs: [], // Array of {id, name, type, content, active}
    recentFiles: [],
    settings: {
        theme: 'dark',
        autoDetect: true
    }
};

// Selectors
const DOM = {
    canvas: document.getElementById('canvas'),
    landing: document.getElementById('landing-state'),
    viewer: document.getElementById('viewer-state'),
    tabsBar: document.getElementById('tabs-bar'),
    recentList: document.getElementById('recent-files-list'),
    activeContainer: document.getElementById('active-content-container'),
    pasteModal: document.getElementById('paste-modal'),
    pasteInput: document.getElementById('paste-input'),
    dropZone: document.getElementById('drop-zone'),
    contextToolbar: document.getElementById('context-toolbar')
};

// --- CORE FUNCTIONALITY ---

/**
 * Handle File Uploads (Global)
 */
function handleGlobalUpload(event) {
    const files = event.target.files;
    Array.from(files).forEach(file => processFile(file));
    event.target.value = ''; // Reset input to allow re-uploading the same file
}

/**
 * Process File Object
 */
function processFile(file) {
    const reader = new FileReader();
    const name = file.name;
    const type = detectFileType(name);

    reader.onload = (e) => {
        const content = e.target.result;
        openTab(name, type, content);
        addToRecent(name, type);
    };

    reader.readAsText(file);
}

/**
 * Detect File Type based on extension
 */
function detectFileType(name) {
    const ext = name.split('.').pop().toLowerCase();
    if (['md', 'markdown'].includes(ext)) return 'markdown';
    if (['csv', 'tsv'].includes(ext)) return 'csv';
    if (['json'].includes(ext)) return 'json';
    return 'text';
}

// --- TAB MANAGEMENT ---

function openTab(name, type, content) {
    const id = Date.now() + Math.random();
    
    // Deactivate others
    state.tabs.forEach(t => t.active = false);
    
    const newTab = { id, name, type, content, active: true };
    state.tabs.push(newTab);
    
    renderTabs();
    renderActiveFile();
}

function switchTab(id) {
    state.tabs.forEach(t => t.active = (t.id === id));
    renderTabs();
    renderActiveFile();
}

function closeTab(id, event) {
    if (event) event.stopPropagation();
    state.tabs = state.tabs.filter(t => t.id !== id);
    if (state.tabs.length > 0 && !state.tabs.find(t => t.active)) {
        state.tabs[state.tabs.length - 1].active = true;
    }
    renderTabs();
    renderActiveFile();
}

function renderTabs() {
    DOM.tabsBar.innerHTML = '';
    state.tabs.forEach(tab => {
        const tabEl = document.createElement('div');
        tabEl.className = `tab ${tab.active ? 'active' : ''}`;
        tabEl.onclick = () => switchTab(tab.id);
        
        const iconMap = {
            markdown: 'file-text',
            csv: 'table',
            json: 'braces',
            text: 'file'
        };
        
        tabEl.innerHTML = `
            <i data-lucide="${iconMap[tab.type] || 'file'}" style="width:16px"></i>
            <span>${tab.name}</span>
            <div class="tab-close" onclick="closeTab(${tab.id}, event)">×</div>
        `;
        DOM.tabsBar.appendChild(tabEl);
    });
    lucide.createIcons();
}

// --- RENDERING ENGINE ---

function renderActiveFile() {
    const activeTab = state.tabs.find(t => t.active);
    
    if (!activeTab) {
        DOM.landing.style.display = 'flex';
        DOM.viewer.style.display = 'none';
        DOM.contextToolbar.innerHTML = '';
        return;
    }

    DOM.landing.style.display = 'none';
    DOM.viewer.style.display = 'block';
    DOM.activeContainer.innerHTML = '<div class="loader">Teleporting data...</div>';

    setTimeout(() => {
        try {
            switch(activeTab.type) {
                case 'markdown': renderMarkdown(activeTab.content); break;
                case 'csv': renderCSV(activeTab.content); break;
                case 'json': renderJSON(activeTab.content); break;
                default: renderPlainText(activeTab.content);
            }
            renderContextToolbar(activeTab);
        } catch (error) {
            console.error("Rendering error:", error);
            DOM.activeContainer.innerHTML = `
                <div style="text-align:center; padding:3rem; color:var(--accent);">
                    <i data-lucide="alert-triangle" style="width:48px; height:48px; margin-bottom:1rem;"></i>
                    <h3>Failed to teleport data</h3>
                    <p style="color:var(--text-muted); margin-top:0.5rem;">${error.message}</p>
                    <button class="btn-glass" style="margin-top:2rem;" onclick="showDashboard()">Back to Dashboard</button>
                </div>
            `;
            lucide.createIcons();
        }
    }, 100);
}

/**
 * Premium Markdown Renderer
 */
function renderMarkdown(content) {
    // Custom Marked Renderer for advanced features
    const renderer = new marked.Renderer();
    
    // Customize Code Blocks
    renderer.code = function(code, lang) {
        const highlighted = lang ? hljs.highlight(code, { language: lang }).value : hljs.highlightAuto(code).value;
        return `
            <div class="code-block-wrapper">
                <div class="code-header">
                    <span>${lang || 'plaintext'}</span>
                    <button class="btn-copy" onclick="copyToClipboard(\`${code.replace(/`/g, '\\`')}\`)">
                        <i data-lucide="copy" style="width:14px"></i> Copy
                    </button>
                </div>
                <pre><code class="hljs ${lang}">${highlighted}</code></pre>
            </div>
        `;
    };

    marked.setOptions({ renderer, gfm: true, breaks: true });
    
    const dirtyHtml = marked.parse(content);
    const cleanHtml = DOMPurify.sanitize(dirtyHtml);
    
    DOM.activeContainer.innerHTML = `<div class="markdown-pro">${cleanHtml}</div>`;
    
    // Post-render: Initialize Lucide icons in code headers
    lucide.createIcons();
    
    // Post-render: Mermaid diagrams (if any)
    const diagrams = document.querySelectorAll('.mermaid');
    if (diagrams.length > 0) mermaid.init(undefined, diagrams);
}

/**
 * Pro CSV Grid Renderer
 */
function renderCSV(content) {
    Papa.parse(content, {
        header: true,
        dynamicTyping: true,
        skipEmptyLines: true,
        complete: function(results) {
            const data = results.data;
            if (data.length === 0) {
                DOM.activeContainer.innerHTML = '<p>No data found.</p>';
                return;
            }

            const headers = Object.keys(data[0]);
            
            let html = `
                <div class="grid-container">
                    <div class="grid-toolbar">
                        <div class="search-box" style="width: 250px;">
                            <i data-lucide="filter" style="width: 14px"></i>
                            <input type="text" placeholder="Quick filter..." oninput="filterGrid(this.value)">
                        </div>
                        <div style="margin-left: auto; display: flex; gap: 0.5rem;">
                            <button class="btn-glass" onclick="exportData('csv')"><i data-lucide="download"></i> Export</button>
                            <button class="btn-glass" onclick="showStats()"><i data-lucide="bar-chart-2"></i> Stats</button>
                        </div>
                    </div>
                    <div class="grid-table-wrapper">
                        <table class="pro-grid" id="main-data-grid">
                            <thead>
                                <tr>
                                    ${headers.map(h => `<th onclick="sortGrid('${h}')">${h} <i data-lucide="chevrons-up-down" style="width:12px; opacity:0.3"></i></th>`).join('')}
                                </tr>
                            </thead>
                            <tbody id="grid-body">
                                ${data.map(row => `
                                    <tr>
                                        ${headers.map(h => `<td>${formatCellValue(row[h])}</td>`).join('')}
                                    </tr>
                                `).join('')}
                            </tbody>
                        </table>
                    </div>
                </div>
            `;
            DOM.activeContainer.innerHTML = html;
            state.activeData = data; // Store for sorting/stats
            lucide.createIcons();
        }
    });
}

/**
 * Grid Sorting Logic
 */
let sortDirection = 1;
function sortGrid(column) {
    const activeTab = state.tabs.find(t => t.active);
    if (!activeTab || !state.activeData) return;

    sortDirection *= -1;
    state.activeData.sort((a, b) => {
        const valA = a[column];
        const valB = b[column];
        if (valA < valB) return -1 * sortDirection;
        if (valA > valB) return 1 * sortDirection;
        return 0;
    });

    const headers = Object.keys(state.activeData[0]);
    const tbody = document.getElementById('grid-body');
    tbody.innerHTML = state.activeData.map(row => `
        <tr>
            ${headers.map(h => `<td>${formatCellValue(row[h])}</td>`).join('')}
        </tr>
    `).join('');
}

function showStats() {
    if (!state.activeData) return;
    const data = state.activeData;
    const headers = Object.keys(data[0]);
    let statsHtml = '<div style="padding:2rem; background:var(--bg-sidebar); border-radius:var(--radius-lg); border:1px solid var(--border-bright);">';
    statsHtml += '<h3 style="margin-bottom:1.5rem; font-family:Outfit;">Data Summary</h3>';
    
    headers.forEach(h => {
        const values = data.map(r => r[h]).filter(v => typeof v === 'number');
        if (values.length > 0) {
            const sum = values.reduce((a, b) => a + b, 0);
            const avg = (sum / values.length).toFixed(2);
            statsHtml += `<p style="margin-bottom:0.5rem;"><strong style="color:var(--primary-light)">${h}</strong>: Avg: ${avg}, Total: ${sum}</p>`;
        }
    });
    
    statsHtml += '<button class="btn-glass" style="margin-top:1.5rem;" onclick="renderActiveFile()">Close Stats</button></div>';
    DOM.activeContainer.innerHTML = statsHtml;
}

function formatCellValue(val) {
    if (val === null || val === undefined) return '<span style="color:var(--text-dark)">null</span>';
    if (typeof val === 'number') return `<span style="color:var(--secondary)">${val}</span>`;
    if (typeof val === 'boolean') return `<span style="color:var(--accent)">${val}</span>`;
    return val;
}

/**
 * JSON Renderer (Prettified)
 */
function renderJSON(content) {
    try {
        const obj = JSON.parse(content);
        const formatted = JSON.stringify(obj, null, 4);
        renderMarkdown('```json\n' + formatted + '\n```');
    } catch (e) {
        renderPlainText(content);
    }
}

function renderPlainText(content) {
    DOM.activeContainer.innerHTML = `<pre style="color: var(--text-muted); line-height: 1.6;">${content}</pre>`;
}

// --- UTILITIES ---

function addToRecent(name, type, content = null) {
    // Only store content if it's small enough (e.g., < 1MB) to avoid localStorage limits
    const persistentContent = (content && content.length < 1000000) ? content : null;
    
    const existing = state.recentFiles.find(f => f.name === name);
    if (existing) {
        state.recentFiles = state.recentFiles.filter(f => f.name !== name);
    }
    
    state.recentFiles = [{ name, type, content: persistentContent, id: Date.now() }, ...state.recentFiles].slice(0, 8);
    renderRecent();
    saveState();
}

function saveState() {
    try {
        localStorage.setItem('omniview_recent', JSON.stringify(state.recentFiles));
    } catch (e) {
        console.warn("Failed to save state to localStorage:", e);
    }
}

function renderRecent() {
    DOM.recentList.innerHTML = '';
    state.recentFiles.forEach(file => {
        const el = document.createElement('div');
        el.className = 'nav-item';
        el.onclick = () => {
            // Check if tab is already open
            const existingTab = state.tabs.find(t => t.name === file.name);
            if (existingTab) {
                switchTab(existingTab.id);
            } else if (file.content) {
                // Re-open from persisted content
                openTab(file.name, file.type, file.content);
            } else {
                alert(`File "${file.name}" content is not available. Please re-open from your computer.`);
            }
        };
        el.innerHTML = `
            <i data-lucide="clock" style="width:14px"></i>
            <span>${file.name}</span>
        `;
        DOM.recentList.appendChild(el);
    });
    lucide.createIcons();
}

function renderContextToolbar(tab) {
    let html = '';
    if (tab.type === 'markdown') {
        html = `
            <button class="btn-glow" onclick="window.print()">
                <i data-lucide="printer"></i> Print PDF
            </button>
        `;
    } else if (tab.type === 'csv') {
        html = `
            <button class="btn-glow" onclick="alert('Analysis Engine coming soon!')">
                <i data-lucide="zap"></i> Run AI Analysis
            </button>
        `;
    }
    DOM.contextToolbar.innerHTML = html;
    lucide.createIcons();
}

// --- EVENT LISTENERS ---

// Drag & Drop
DOM.dropZone.addEventListener('dragover', (e) => {
    e.preventDefault();
    DOM.dropZone.classList.add('drag-over');
});

DOM.dropZone.addEventListener('dragleave', () => {
    DOM.dropZone.classList.remove('drag-over');
});

DOM.dropZone.addEventListener('drop', (e) => {
    e.preventDefault();
    DOM.dropZone.classList.remove('drag-over');
    const files = e.dataTransfer.files;
    Array.from(files).forEach(file => processFile(file));
});

// Paste Logic
function openPasteModal() { DOM.pasteModal.style.display = 'flex'; DOM.pasteInput.focus(); }
function closePasteModal() { DOM.pasteModal.style.display = 'none'; }

function handlePasteAction() {
    const content = DOM.pasteInput.value.trim();
    if (!content) return;
    
    let type = 'markdown';
    if (content.includes(',') && content.split('\n')[0].includes(',')) type = 'csv';
    
    const tabName = `Pasted-${Date.now().toString().slice(-4)}`;
    openTab(tabName, type, content);
    addToRecent(tabName, type, content);
    closePasteModal();
    DOM.pasteInput.value = '';
}

function copyToClipboard(text) {
    navigator.clipboard.writeText(text).then(() => {
        alert('Copied to clipboard!');
    });
}

function filterGrid(query) {
    const rows = document.querySelectorAll('#main-data-grid tbody tr');
    const q = query.toLowerCase();
    rows.forEach(row => {
        const text = row.textContent.toLowerCase();
        row.style.display = text.includes(q) ? '' : 'none';
    });
}

// Initialize Global State
function showDashboard() {
    state.tabs.forEach(t => t.active = false);
    renderTabs();
    renderActiveFile();
}

window.onload = () => {
    const saved = localStorage.getItem('omniview_recent');
    if (saved) {
        try {
            state.recentFiles = JSON.parse(saved);
            renderRecent();
        } catch (e) {
            console.error("Error loading saved state:", e);
        }
    }
};
