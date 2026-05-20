/* LinkedIn Lead Pipeline — app.js */

const API = "";
let currentView = "table";
let currentRTab = "data";
let logEs = null;

// ── DOM refs ──────────────────────────────────────────────────────────────────
const statusBadge   = document.getElementById("statusBadge");
const exportBtn     = document.getElementById("exportBtn");
const emptyState    = document.getElementById("emptyState");
const loadingState  = document.getElementById("loadingState");
const loadingMsg    = document.getElementById("loadingMsg");
const tableView     = document.getElementById("tableView");
const jsonView      = document.getElementById("jsonView");
const jsonContent   = document.getElementById("jsonContent");
const tableHead     = document.getElementById("tableHead");
const tableBody     = document.getElementById("tableBody");
const resultsHeader = document.getElementById("resultsHeader");
const resultsCount  = document.getElementById("resultsCount");
const logBody       = document.getElementById("logBody");
const modelSelect   = document.getElementById("modelSelect");

// ── Init ──────────────────────────────────────────────────────────────────────
(async () => {
  try {
    const r = await fetch(`${API}/health`);
    const d = await r.json();
    if (r.ok && d.mcp && d.mcp.connected) {
      setStatus("ok", "Ready");
    } else if (r.ok && d.mcp && !d.mcp.connected) {
      const hint = d.mcp.error && d.mcp.error.includes("Connection") ? "MCP offline" : "MCP error";
      setStatus("warn", hint);
      appendLog("WARNING", `MCP server not reachable at ${d.mcp.url}. Start the linkedin-mcp-server first.`);
      if (d.mcp.error) appendLog("WARNING", `Reason: ${d.mcp.error}`);
    } else {
      setStatus("err", "API error");
    }
  } catch {
    setStatus("err", "Cannot reach API");
  }
  startLogStream();
  await refreshTokenWidget();
  await refreshFiles();
})();

function setStatus(state, text) {
  statusBadge.className = "status-badge " + state;
  statusBadge.textContent = text;
  // Update title with MCP hint for warn state
  statusBadge.title = state === "warn"
    ? "MCP server is not running. Start linkedin-mcp-server on port 8002."
    : "";
}

// ── Live log stream ───────────────────────────────────────────────────────────
function startLogStream() {
  if (logEs) logEs.close();
  logEs = new EventSource(`${API}/logs/stream`);
  logEs.addEventListener("log", e => {
    try { const { level, msg } = JSON.parse(e.data); appendLog(level, msg); } catch {}
  });
  logEs.onerror = () => setTimeout(startLogStream, 2000);
}

function appendLog(level, msg) {
  const line = document.createElement("div");
  line.className = `log-line ${level}`;
  const ts = new Date().toLocaleTimeString("en-GB", { hour12: false });
  line.textContent = `[${ts}] ${msg}`;
  logBody.appendChild(line);
  logBody.scrollTop = logBody.scrollHeight;
  while (logBody.children.length > 500) logBody.removeChild(logBody.firstChild);
}

document.getElementById("logClear").addEventListener("click", () => { logBody.innerHTML = ""; });

// ── Tabs (sidebar) ────────────────────────────────────────────────────────────
document.querySelectorAll(".tab").forEach(tab => {
  tab.addEventListener("click", () => {
    document.querySelectorAll(".tab").forEach(t => t.classList.remove("active"));
    document.querySelectorAll(".tab-panel").forEach(p => p.classList.remove("active"));
    tab.classList.add("active");
    document.getElementById("tab-" + tab.dataset.tab).classList.add("active");
  });
});

// ── Results tabs (data / files / tokens) ──────────────────────────────────────
document.querySelectorAll(".rtab").forEach(btn => {
  btn.addEventListener("click", () => {
    currentRTab = btn.dataset.rtab;
    document.querySelectorAll(".rtab").forEach(b => b.classList.remove("active"));
    document.querySelectorAll(".rtab-panel").forEach(p => p.classList.remove("active"));
    btn.classList.add("active");
    document.getElementById("rtab-" + currentRTab).classList.add("active");
    if (currentRTab === "files") refreshFiles();
    if (currentRTab === "tokens") refreshTokenPanel();
  });
});

// ── View toggle (table / JSON) ────────────────────────────────────────────────
document.getElementById("viewTable").addEventListener("click", () => switchView("table"));
document.getElementById("viewJson").addEventListener("click",  () => switchView("json"));

function switchView(v) {
  currentView = v;
  document.getElementById("viewTable").classList.toggle("active", v === "table");
  document.getElementById("viewJson").classList.toggle("active",  v === "json");
  tableView.style.display = v === "table" ? "flex" : "none";
  jsonView.style.display  = v === "json"  ? "flex" : "none";
}

// ── Export ────────────────────────────────────────────────────────────────────
exportBtn.addEventListener("click", () => { window.location.href = `${API}/export/csv`; });

// ── Model selector helper ─────────────────────────────────────────────────────
function selectedModel() {
  return modelSelect.value || null;
}

// ── Run buttons ───────────────────────────────────────────────────────────────
document.getElementById("runPeople").addEventListener("click", async () => {
  const raw = document.getElementById("usernamesInput").value.trim();
  if (!raw) return alert("Enter at least one username or URL");
  const usernames = raw.split("\n").map(s => s.trim()).filter(Boolean);
  const sections = [...document.querySelectorAll('input[name="section"]:checked')]
    .map(c => c.value).join(",") || "experience,education,contact_info";
  const parse = document.getElementById("parsePeople").checked;
  const save  = document.getElementById("savePeople").checked;
  const model = selectedModel();

  if (usernames.length === 1) {
    await run("Scraping profile…", "/scrape/person",
      { username: usernames[0], sections, parse, save, model });
  } else {
    await run(`Scraping ${usernames.length} profiles…`, "/scrape/people",
      { usernames, sections, parse, save, model });
  }
});

document.getElementById("runSearch").addEventListener("click", async () => {
  const keywords = document.getElementById("searchKeywords").value.trim();
  if (!keywords) return alert("Enter search keywords");
  await run("Searching and scraping…", "/scrape/search-people", {
    keywords,
    location:    document.getElementById("searchLocation").value.trim() || null,
    sections:    document.getElementById("searchSections").value.trim(),
    parse:       document.getElementById("parseSearch").checked,
    save:        document.getElementById("saveSearch").checked,
    max_results: parseInt(document.getElementById("searchMax").value) || 5,
    model:       selectedModel(),
  });
});

document.getElementById("runCompany").addEventListener("click", async () => {
  const raw = document.getElementById("companyInput").value.trim();
  if (!raw) return alert("Enter at least one company slug or URL");
  const companies = raw.split("\n").map(s => s.trim()).filter(Boolean);
  const extras = [];
  if (document.getElementById("companyPosts").checked) extras.push("posts");
  if (document.getElementById("companyJobs").checked)  extras.push("jobs");
  const parse = document.getElementById("parseCompany").checked;
  const save  = document.getElementById("saveCompany").checked;
  const model = selectedModel();

  if (companies.length === 1) {
    await run("Scraping company…", "/scrape/company", {
      company_name: companies[0],
      sections: extras.length ? extras.join(",") : null,
      parse, save, model,
    });
  } else {
    // Batch: run sequentially, collect results
    showLoading(`Scraping ${companies.length} companies…`);
    const allResults = [];
    for (let i = 0; i < companies.length; i++) {
      appendLog("INFO", `Company ${i + 1}/${companies.length}: ${companies[i]}`);
      try {
        const res = await fetch(`${API}/scrape/company`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            company_name: companies[i],
            sections: extras.length ? extras.join(",") : null,
            parse, save, model,
          }),
        });
        const data = await res.json();
        if (!res.ok) throw new Error(data.detail || res.statusText);
        allResults.push(data);
        if (data.token_usage) updateTokenWidget(data.token_usage);
      } catch (e) {
        appendLog("ERROR", `Failed ${companies[i]}: ${e.message}`);
        allResults.push({ company: companies[i], error: e.message });
      }
    }
    appendLog("INFO", `Done. ${allResults.length} companies scraped.`);
    showResults({ results: allResults });
    await refreshFiles();
    return;
  }
});

document.getElementById("runJobs").addEventListener("click", async () => {
  const keywords = document.getElementById("jobKeywords").value.trim();
  if (!keywords) return alert("Enter job keywords");
  await run("Searching jobs…", "/scrape/jobs", {
    keywords,
    location:    document.getElementById("jobLocation").value.trim() || null,
    work_type:   document.getElementById("jobWorkType").value   || null,
    date_posted: document.getElementById("jobDatePosted").value || null,
    easy_apply:  document.getElementById("jobEasyApply").checked,
    parse:       document.getElementById("parseJobs").checked,
    save:        document.getElementById("saveJobs").checked,
    model:       selectedModel(),
  });
});

// ── Core run ──────────────────────────────────────────────────────────────────
async function run(msg, endpoint, body) {
  showLoading(msg);
  appendLog("INFO", `Starting: ${msg}`);
  try {
    const res = await fetch(`${API}${endpoint}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || res.statusText);
    appendLog("INFO", `Done. ${countResults(data)} result(s) returned.`);
    if (data.token_usage) updateTokenWidget(data.token_usage);
    showResults(data);
    await refreshFiles();
  } catch (e) {
    hideLoading();
    appendLog("ERROR", "Request failed: " + e.message);
    alert("Error: " + e.message);
  }
}

function countResults(data) {
  if (Array.isArray(data)) return data.length;
  if (data.results)  return data.results.length;
  if (data.profiles) return data.profiles.length;
  if (data.jobs)     return data.jobs.length;
  return 1;
}

// ── Display ───────────────────────────────────────────────────────────────────
function showLoading(msg) {
  emptyState.style.display   = "none";
  tableView.style.display    = "none";
  jsonView.style.display     = "none";
  loadingMsg.textContent     = msg;
  loadingState.style.display = "flex";
}

function hideLoading() {
  loadingState.style.display = "none";
}

function showResults(data) {
  hideLoading();
  let records = [];
  if (Array.isArray(data))   records = data;
  else if (data.results)     records = data.results;
  else if (data.profiles)    records = data.profiles;
  else if (data.jobs)        records = data.jobs;
  else                       records = [data];

  exportBtn.disabled = records.length === 0;
  resultsCount.textContent = `${records.length} result${records.length !== 1 ? "s" : ""}`;

  renderTable(records);
  jsonContent.textContent = JSON.stringify(data, null, 2);

  // Switch to data tab and restore view
  switchRTab("data");
  switchView(currentView);
}

function switchRTab(name) {
  currentRTab = name;
  document.querySelectorAll(".rtab").forEach(b => b.classList.toggle("active", b.dataset.rtab === name));
  document.querySelectorAll(".rtab-panel").forEach(p => p.classList.toggle("active", p.id === "rtab-" + name));
}

// ── Table ─────────────────────────────────────────────────────────────────────
function renderTable(records) {
  if (!records.length) {
    tableHead.innerHTML = "";
    tableBody.innerHTML = '<tr><td colspan="99" style="text-align:center;color:var(--dim);padding:24px">No results</td></tr>';
    return;
  }
  const metaKeys = ["username", "company", "job_id", "url", "error"].filter(
    k => records.some(r => r[k] !== undefined && r[k] !== null && r[k] !== "")
  );
  const structuredKeys = new Set();
  records.forEach(r => Object.keys(r.structured || {}).forEach(k => structuredKeys.add(k)));
  const allKeys = [...metaKeys, ...structuredKeys];

  tableHead.innerHTML = "<tr>" + allKeys.map(k =>
    `<th>${k.replace(/_/g, " ")}</th>`
  ).join("") + "</tr>";

  tableBody.innerHTML = records.map(r => {
    const s = r.structured || {};
    return "<tr>" + allKeys.map(k => {
      const val = r[k] !== undefined ? r[k] : s[k];
      return `<td>${renderCell(k, val)}</td>`;
    }).join("") + "</tr>";
  }).join("");
}

function renderCell(key, val) {
  if (val === null || val === undefined || val === "")
    return '<span class="cell-null">—</span>';
  if (key === "url" || key === "linkedin_url")
    return `<a class="cell-link" href="${esc(val)}" target="_blank">${esc(String(val).replace("https://www.linkedin.com", ""))}</a>`;
  if (key === "error" && val)
    return `<span class="cell-error">${esc(String(val))}</span>`;
  if (Array.isArray(val)) {
    if (!val.length) return '<span class="cell-null">—</span>';
    if (typeof val[0] === "object") return `<span title="${esc(JSON.stringify(val))}">[${val.length} items]</span>`;
    return `<span title="${esc(val.join(', '))}">${esc(val.slice(0,3).join(", "))}${val.length > 3 ? "…" : ""}</span>`;
  }
  if (typeof val === "object")
    return `<span title="${esc(JSON.stringify(val))}">{…}</span>`;
  const s = String(val);
  return `<span title="${esc(s)}">${esc(s.length > 80 ? s.slice(0, 80) + "…" : s)}</span>`;
}

function esc(s) {
  return String(s).replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;").replace(/"/g,"&quot;");
}

// ── Token widget (header) ─────────────────────────────────────────────────────
async function refreshTokenWidget() {
  try {
    const r = await fetch(`${API}/tokens/usage`);
    if (!r.ok) return;
    const d = await r.json();
    updateTokenWidget({
      total_tokens:  d.total_tokens,
      input_tokens:  d.total_input_tokens,
      output_tokens: d.total_output_tokens,
      cost_usd:      d.total_cost_usd,
    });
  } catch {}
}

function updateTokenWidget(usage) {
  const total = usage.total_tokens || (usage.input_tokens + usage.output_tokens) || 0;
  const cost  = usage.cost_usd || 0;
  document.getElementById("tokenLabel").textContent = fmtTokens(total) + " tokens";
  document.getElementById("tokenCost").textContent  = "$" + cost.toFixed(4);
}

function fmtTokens(n) {
  if (n >= 1_000_000) return (n / 1_000_000).toFixed(2) + "M";
  if (n >= 1_000)     return (n / 1_000).toFixed(1) + "k";
  return String(n);
}

document.getElementById("tokenReset").addEventListener("click", async () => {
  await fetch(`${API}/tokens/reset`, { method: "POST" });
  updateTokenWidget({ total_tokens: 0, cost_usd: 0 });
  document.getElementById("tsInput").textContent  = "0";
  document.getElementById("tsOutput").textContent = "0";
  document.getElementById("tsTotal").textContent  = "0";
  document.getElementById("tsCost").textContent   = "$0.0000";
  document.getElementById("tokenBreakdown").innerHTML = "";
  document.getElementById("tokenCallList").innerHTML  = "";
});

// ── Token panel (full detail) ─────────────────────────────────────────────────
async function refreshTokenPanel() {
  try {
    const r = await fetch(`${API}/tokens/usage`);
    if (!r.ok) return;
    const d = await r.json();

    document.getElementById("tsInput").textContent  = d.total_input_tokens.toLocaleString();
    document.getElementById("tsOutput").textContent = d.total_output_tokens.toLocaleString();
    document.getElementById("tsTotal").textContent  = d.total_tokens.toLocaleString();
    document.getElementById("tsCost").textContent   = "$" + d.total_cost_usd.toFixed(6);

    // Per-model breakdown
    const bd = document.getElementById("tokenBreakdown");
    const models = Object.entries(d.by_model || {});
    if (models.length) {
      bd.innerHTML = "<div class='bd-title'>By model</div>" +
        models.map(([m, v]) =>
          `<div class="bd-row">
            <span class="bd-model">${esc(m)}</span>
            <span class="bd-stat">${v.calls} call${v.calls !== 1 ? "s" : ""}</span>
            <span class="bd-stat">${v.input_tokens.toLocaleString()} in</span>
            <span class="bd-stat">${v.output_tokens.toLocaleString()} out</span>
            <span class="bd-cost">$${v.cost_usd.toFixed(6)}</span>
          </div>`
        ).join("");
    } else {
      bd.innerHTML = "";
    }

    // Call history (last 50, newest first)
    const cl = document.getElementById("tokenCallList");
    const calls = (d.calls || []).slice().reverse().slice(0, 50);
    if (calls.length) {
      cl.innerHTML = calls.map(c =>
        `<div class="tc-row">
          <span class="tc-purpose">${esc(c.purpose)}</span>
          <span class="tc-model">${esc(c.model)}</span>
          <span class="tc-tokens">${c.input_tokens}↑ ${c.output_tokens}↓</span>
          <span class="tc-cost">$${c.cost_usd.toFixed(6)}</span>
        </div>`
      ).join("");
    } else {
      cl.innerHTML = '<div style="color:var(--dim);padding:12px">No calls yet.</div>';
    }

    updateTokenWidget({
      total_tokens: d.total_tokens,
      cost_usd: d.total_cost_usd,
    });
  } catch (e) {
    console.warn("Token panel refresh failed:", e);
  }
}

// ── Saved files panel ─────────────────────────────────────────────────────────
document.getElementById("refreshFiles").addEventListener("click", refreshFiles);

async function refreshFiles() {
  try {
    const r = await fetch(`${API}/output/list`);
    if (!r.ok) return;
    const d = await r.json();
    renderFilesTree(d);
  } catch {}
}

const CATEGORY_ICONS = {
  company_profile:   "🏢",
  jobs:              "💼",
  personal_profiles: "👤",
  posts:             "📝",
  comments:          "💬",
  likes:             "👍",
};

function renderFilesTree(data) {
  const tree = document.getElementById("filesTree");
  const searches = data.searches || [];

  if (!searches.length) {
    tree.innerHTML = '<div class="empty-state"><div class="empty-icon">📂</div><p>No saved files yet.</p></div>';
    return;
  }

  tree.innerHTML = searches.map(s => {
    const cats = Object.entries(s.categories || {});
    const catHtml = cats.map(([cat, files]) => {
      const icon = CATEGORY_ICONS[cat] || "📄";
      const fileLinks = files.map(f => {
        const relPath = `${s.name}/${cat}/${f}`;
        const ext = f.split(".").pop().toLowerCase();
        const extBadge = `<span class="file-ext ${ext}">${ext}</span>`;
        return `<div class="file-row">
          ${extBadge}
          <span class="file-name" title="${esc(f)}">${esc(f)}</span>
          <a class="file-dl" href="${API}/output/download?path=${encodeURIComponent(relPath)}" download="${esc(f)}" title="Download">⬇</a>
        </div>`;
      }).join("");
      return `<div class="cat-group">
        <div class="cat-header">${icon} ${esc(cat.replace(/_/g, " "))}</div>
        <div class="cat-files">${fileLinks}</div>
      </div>`;
    }).join("");

    return `<div class="search-group">
      <div class="search-name">🔍 ${esc(s.name)}</div>
      ${catHtml}
    </div>`;
  }).join("");
}
