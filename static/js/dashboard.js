// ── Constants ────────────────────────────────────────────────────────────────

// Chart-id → pre-generated explanation text (populated when Run Analysis completes)
const _anExplanations = {};

const POLL_MS      = 4000;
const DISPLAY_ROWS = 5;
const MAX_SCRAPE   = 1000;
const HANDLE_RE    = /^[a-z0-9._]{1,30}$/;
const PROFILE_ERROR_HINT = "was not found, is private, or has no public posts";
// Prefix used in the dataset <select> to tag transformed-table options.
const T_PREFIX = "__t__";

const PAGE_COPY = {
  scraper:   { title: "Instagram Scraper",    subtitle: "Search a profile to scrape posts via Apify" },
  transform: { title: "Transform & Clean",    subtitle: "Inspect, clean, and save a transformed version of any dataset" },
  visualise: { title: "Visualise",            subtitle: "Histograms, boxplots, and descriptive stats for transformed tables" },
  analytics:   { title: "Analytics",    subtitle: "Content performance, posting strategy, and trend views" },
  forecasting: { title: "Forecasting",  subtitle: "Time-series models, LLM-guided recommendations, and PDF reports" },
};

const COLUMNS = {
  posted_at:      { label: "Posted at",  actions: ["keep","fill_zero","delete_rows","interpolate"] },
  content_type:   { label: "Type",        actions: ["keep","fill_zero","delete_rows"] },
  caption:        { label: "Caption",     actions: ["keep","fill_zero","delete_rows"] },
  likes_count:    { label: "Likes",       actions: ["keep","fill_zero","delete_rows","fill_average"] },
  comments_count: { label: "Comments",    actions: ["keep","fill_zero","delete_rows","fill_average"] },
  views_count:    { label: "Views",       actions: ["keep","fill_zero","delete_rows","fill_average"] },
  saves_count:    { label: "Saves",       actions: ["keep","fill_zero","delete_rows","fill_average"] },
  permalink:      { label: "Link",        actions: ["keep","fill_zero","delete_rows"] },
};

const ACTION_LABELS = {
  keep: "Keep as null", fill_zero: "Fill with 0 / empty",
  delete_rows: "Delete rows with null", fill_average: "Fill with column average",
  interpolate: "Interpolate (date)",
};

// ── State ────────────────────────────────────────────────────────────────────

let datasetsCache        = [];  // posts_* tables
let transformedCache     = [];  // transformed_* tables
let activeTab            = "scraper";
let lastNullCounts       = null;
let lastActiveColumns    = null;
let _previewHandle       = "";
let _chartInstances      = {};  // Chart.js instances keyed by canvas id

// ── DOM refs ─────────────────────────────────────────────────────────────────

const el = {};

function $(s) { return document.querySelector(s); }

function initElements() {
  // Scraper
  el.handleInput   = $("#handle-input");
  el.maxPostsRange = $("#max-posts-range");
  el.maxPostsValue = $("#max-posts-value");
  el.searchBtn     = $("#search-btn");
  el.statusEl      = $("#status-message");
  el.postsBody     = $("#posts-body");
  el.tableTitle    = $("#table-title");
  el.tableMeta     = $("#table-meta");
  // Transform controls
  el.datasetSelect    = $("#dataset-select");
  el.countNullsBtn    = $("#count-nulls-btn");
  el.deleteDatasetBtn = $("#delete-dataset-btn");
  el.transformStatus  = $("#transform-status");
  // Transform sections
  el.dupesSection    = $("#dupes-section");
  el.dupesSummary    = $("#dupes-summary");
  el.dedupeBtn       = $("#dedupe-btn");
  el.dedupeStatus    = $("#dedupe-status");
  el.nullActionsSection  = $("#null-actions-section");
  el.nullActionsGrid     = $("#null-actions-grid");
  el.applyActionsBtn     = $("#apply-actions-btn");
  el.applyActionsStatus  = $("#apply-actions-status");
  el.colSelectSection = $("#col-select-section");
  el.colCheckboxes    = $("#col-checkboxes");
  el.saveColsBtn      = $("#save-cols-btn");
  el.saveColsStatus   = $("#save-cols-status");
  el.previewSection      = $("#preview-section");
  el.previewThead        = $("#preview-thead");
  el.transformPostsBody  = $("#transform-posts-body");
  el.transformTableTitle = $("#transform-table-title");
  el.transformTableMeta  = $("#transform-table-meta");
  el.rawOnlyTools        = $("#raw-only-tools");
  el.enforceFloorsBtn    = $("#enforce-floors-btn");
  el.enforceFloorsStatus = $("#enforce-floors-status");
  el.saveTransformedSection = $("#save-transformed-section");
  el.transformedNameInput   = $("#transformed-name-input");
  el.overwriteCheckbox      = $("#overwrite-checkbox");
  el.saveTransformedBtn     = $("#save-transformed-btn");
  el.saveTransformedStatus  = $("#save-transformed-status");
  // Visualise
  el.visTableSelect = $("#vis-table-select");
  el.logScaleChk    = $("#log-scale-checkbox");
  el.visStatus      = $("#vis-status");
  el.visStatsSection = $("#vis-stats-section");
  el.visStatsBody    = $("#vis-stats-body");
  el.visHistSection  = $("#vis-hist-section");
  el.visHistGrid     = $("#vis-hist-grid");
  el.visHistDesc     = $("#vis-hist-desc");
  // Analytics
  el.anTableSelect = $("#an-table-select");
  el.anMetricSelect = $("#an-metric-select");
  el.anDateFrom    = $("#an-date-from");
  el.anDateTo      = $("#an-date-to");
  el.anRunBtn      = $("#an-run-btn");
  el.anStatus      = $("#an-status");
  el.anCpSection   = $("#an-cp-section");
  el.anPsSection   = $("#an-ps-section");
  el.anTaSection   = $("#an-ta-section");
  el.anEventDate   = $("#an-event-date");
  el.anEventBtn    = $("#an-event-btn");
  el.anBaContainer = $("#an-ba-container");
  // Shared
  el.pageTitle     = $("#page-title");
  el.pageSubtitle  = $("#page-subtitle");
  el.panelScraper  = $("#panel-scraper");
  el.panelTransform = $("#panel-transform");
  el.panelVisualise = $("#panel-visualise");
  el.panelAnalytics    = $("#panel-analytics");
  el.panelForecasting  = $("#panel-forecasting");
  // Forecasting
  el.fcTableSelect  = $("#fc-table-select");
  el.fcMetricSelect = $("#fc-metric-select");
  el.fcHorizon      = $("#fc-horizon-input");
  el.fcPrepareBtn   = $("#fc-prepare-btn");
  el.fcStatus       = $("#fc-status");
  el.fcTsSection    = $("#fc-ts-section");
  el.fcTsKpis       = $("#fc-ts-kpis");
  el.fcTsWarning    = $("#fc-ts-warning");
  el.fcTsChart      = $("#fc-ts-chart");
  el.fcRecSection   = $("#fc-rec-section");
  el.fcModelCards   = $("#fc-model-cards");
  el.fcRunBtn       = $("#fc-run-btn");
  el.fcRunStatus    = $("#fc-run-status");
  el.fcResultsSection  = $("#fc-results-section");
  el.fcModelResults    = $("#fc-model-results");
  el.fcCmpWrap         = $("#fc-comparison-wrap");
  el.fcSummaryText     = $("#fc-summary-text");
  el.fcDownloadBtn     = $("#fc-download-btn");
  el.fcPdfNote         = $("#fc-pdf-note");
  el.nav = $(".nav");
}

// ── Helpers ──────────────────────────────────────────────────────────────────

function setStatus(t, k = "") { if (el.statusEl) { el.statusEl.textContent = t; el.statusEl.className = `status-message${k ? " "+k : ""}`; } }
function setTransformStatus(t, k = "") { if (el.transformStatus) { el.transformStatus.textContent = t; el.transformStatus.className = `status-message${k ? " "+k : ""}`; } }
function setMiniStatus(e, t, k = "") { if (e) { e.textContent = t; e.className = `status-message${k ? " "+k : ""}`; } }
function setVisStatus(t, k = "") { if (el.visStatus) { el.visStatus.textContent = t; el.visStatus.className = `status-message${k ? " "+k : ""}`; } }

function fmt(n, d = 0) {
  if (n == null) return "—";
  const v = Number(n);
  return Number.isFinite(v) ? v.toLocaleString(undefined, { minimumFractionDigits: d, maximumFractionDigits: d }) : "—";
}
function formatDate(iso) {
  if (!iso) return "—";
  return new Date(iso).toLocaleDateString(undefined, { year:"numeric", month:"short", day:"numeric" });
}
function truncate(s, len = 100) { if (!s) return "—"; return s.length <= len ? s : s.slice(0, len) + "…"; }
function escapeHtml(s) { const d = document.createElement("div"); d.textContent = String(s ?? ""); return d.innerHTML; }
function normalizeHandle(r) { return r.trim().replace(/^@/, "").toLowerCase(); }
function getMaxPosts() { const n = parseInt(el.maxPostsRange?.value ?? "50", 10); return Number.isFinite(n) ? Math.min(MAX_SCRAPE, Math.max(1, n)) : 50; }

function updateRangeVisual() {
  if (!el.maxPostsRange || !el.maxPostsValue) return;
  const min = parseInt(el.maxPostsRange.min, 10), max = parseInt(el.maxPostsRange.max, 10), val = getMaxPosts();
  el.maxPostsRange.style.setProperty("--range-pct", `${((val - min) / (max - min)) * 100}%`);
  el.maxPostsValue.textContent = String(val);
}

async function api(path, options = {}) {
  const res = await fetch(path, { headers: { Accept: "application/json", ...options.headers }, ...options });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) { const msg = data.detail || data.error || res.statusText; throw new Error(typeof msg === "string" ? msg : JSON.stringify(msg)); }
  return data;
}

// ── Tab switching ─────────────────────────────────────────────────────────────

const PANELS = { scraper: "panelScraper", transform: "panelTransform", visualise: "panelVisualise", analytics: "panelAnalytics", forecasting: "panelForecasting" };

function switchTab(tabId) {
  if (!tabId) return;
  activeTab = tabId;
  const copy = PAGE_COPY[tabId] || PAGE_COPY.scraper;
  document.querySelectorAll(".nav-item").forEach((btn) => {
    const match = btn.getAttribute("data-tab") === tabId;
    btn.classList.toggle("active", match);
    btn.setAttribute("aria-selected", match ? "true" : "false");
  });
  Object.entries(PANELS).forEach(([id, key]) => {
    const panel = el[key];
    if (!panel) return;
    const active = id === tabId;
    panel.classList.toggle("active", active);
    panel.toggleAttribute("hidden", !active);
  });
  if (el.pageTitle) el.pageTitle.textContent = copy.title;
  if (el.pageSubtitle) el.pageSubtitle.textContent = copy.subtitle;
  if (tabId === "transform") loadDatasets();
  if (tabId === "visualise") loadTransformedTables();
  if (tabId === "analytics")   loadAnalyticsTables();
  if (tabId === "forecasting") loadForecastTables();
}

// ── Scraper rendering ─────────────────────────────────────────────────────────

function scraperRowHtml(p) {
  const type = (p.content_type || "post").toLowerCase();
  const bc = ["reel","video"].includes(type) ? type : "";
  return `<tr>
    <td><span class="type-badge ${bc}">${escapeHtml(type)}</span></td>
    <td class="caption-cell">${escapeHtml(truncate(p.caption))}</td>
    <td class="num">${fmt(p.likes_count)}</td>
    <td class="num">${fmt(p.comments_count)}</td>
    <td class="num">${fmt(p.views_count)}</td>
    <td>${formatDate(p.posted_at)}</td>
    <td>${p.permalink ? `<a class="link-btn" href="${escapeHtml(p.permalink)}" target="_blank" rel="noopener">Open</a>` : "—"}</td>
  </tr>`;
}

function renderPosts(posts, handle, scrapedCount) {
  if (!el.tableTitle || !el.postsBody) return;
  el.tableTitle.textContent = handle ? `Posts · @${handle}` : "Latest posts";
  if (el.tableMeta) el.tableMeta.textContent = posts.length ? `Top ${posts.length} of ${scrapedCount}` : "0 rows";
  el.postsBody.innerHTML = posts.length ? posts.map(scraperRowHtml).join("") : '<tr class="empty-row"><td colspan="7">No posts found.</td></tr>';
}

// ── Transform – dataset picker ────────────────────────────────────────────────

function getSelectedDataset() {
  const val = el.datasetSelect?.value;
  if (!val || val.startsWith(T_PREFIX)) return null;
  return datasetsCache.find((d) => d.handle === val) || null;
}
function getSelectedTransformed() {
  const val = el.datasetSelect?.value;
  if (!val || !val.startsWith(T_PREFIX)) return null;
  const name = val.slice(T_PREFIX.length);
  return transformedCache.find((t) => t.name === name) || null;
}

function resetTransformSections() {
  [el.dupesSection, el.nullActionsSection, el.colSelectSection,
   el.previewSection, el.rawOnlyTools].forEach((s) => { if (s) s.hidden = true; });
  lastNullCounts = null;
  lastActiveColumns = null;
}

async function loadDatasets() {
  if (!el.datasetSelect) return;
  el.datasetSelect.disabled = true;
  if (el.countNullsBtn) el.countNullsBtn.disabled = true;
  if (el.deleteDatasetBtn) el.deleteDatasetBtn.disabled = true;
  setTransformStatus("Loading…", "loading");

  try {
    [datasetsCache, transformedCache] = await Promise.all([
      api("/datasets"),
      api("/transformed-tables"),
    ]);
    el.datasetSelect.innerHTML = "";

    if (!datasetsCache.length && !transformedCache.length) {
      el.datasetSelect.innerHTML = '<option value="">No datasets yet</option>';
      setTransformStatus("Scrape a profile to create a dataset.", "");
      return;
    }

    el.datasetSelect.innerHTML = '<option value="">Choose a dataset…</option>';

    if (datasetsCache.length) {
      const grp = document.createElement("optgroup");
      grp.label = "Raw datasets (posts_*)";
      for (const d of datasetsCache) {
        const opt = document.createElement("option");
        opt.value = d.handle;
        opt.textContent = `@${d.handle} (${d.posts_count} posts)`;
        grp.appendChild(opt);
      }
      el.datasetSelect.appendChild(grp);
    }

    if (transformedCache.length) {
      const grp = document.createElement("optgroup");
      grp.label = "Transformed tables (transformed_*)";
      for (const t of transformedCache) {
        const opt = document.createElement("option");
        opt.value = T_PREFIX + t.name;
        opt.textContent = `${t.table_name} (${t.row_count} rows)`;
        grp.appendChild(opt);
      }
      el.datasetSelect.appendChild(grp);
    }

    el.datasetSelect.disabled = false;
    setTransformStatus("", "");
  } catch (err) {
    el.datasetSelect.innerHTML = '<option value="">Failed to load</option>';
    setTransformStatus(err.message, "error");
  }
}

async function onDatasetChange() {
  resetTransformSections();
  const dataset     = getSelectedDataset();
  const transformed = getSelectedTransformed();
  const anything    = dataset || transformed;

  if (el.countNullsBtn)    el.countNullsBtn.disabled    = !dataset;
  if (el.deleteDatasetBtn) el.deleteDatasetBtn.disabled  = !anything;
  if (!anything) return;

  setTransformStatus(`Loading…`, "loading");

  if (dataset) {
    // Raw dataset: show all cleaning tools.
    try {
      const [previewData, configData, dupesData] = await Promise.all([
        api(`/datasets/${encodeURIComponent(dataset.handle)}/preview?page_size=${DISPLAY_ROWS}`),
        api(`/datasets/${encodeURIComponent(dataset.handle)}/config`),
        api(`/datasets/${encodeURIComponent(dataset.handle)}/duplicates`),
      ]);
      lastActiveColumns = configData.selected_columns;
      renderDupesSummary(dupesData);
      renderPreview(previewData);
      renderColSelector(lastActiveColumns);
      if (el.rawOnlyTools) el.rawOnlyTools.hidden = false;
      setTransformStatus(`${dataset.posts_count} posts · ${dataset.table_name}`, "success");
    } catch (err) { setTransformStatus(err.message, "error"); }
  } else {
    // Transformed table: read-only preview only.
    try {
      const previewData = await api(`/transformed-tables/${encodeURIComponent(transformed.name)}/preview?page_size=${DISPLAY_ROWS}`);
      renderTransformedPreview(previewData, transformed);
      setTransformStatus(`${transformed.table_name} · ${transformed.row_count} rows`, "success");
    } catch (err) { setTransformStatus(err.message, "error"); }
  }
}

// ── Transform – null actions ──────────────────────────────────────────────────

function renderNullActionsGrid(r) {
  if (!el.nullActionsGrid) return;
  const { columns = {}, total_rows = 0 } = r;
  el.nullActionsGrid.innerHTML = Object.entries(columns).map(([col, count]) => {
    const meta = COLUMNS[col] || { label: col, actions: ["keep"] };
    const pct = total_rows > 0 ? Math.round((count / total_rows) * 100) : 0;
    const opts = meta.actions.map((a) => `<option value="${a}">${escapeHtml(ACTION_LABELS[a])}</option>`).join("");
    return `<div class="null-action-card${count > 0 ? " has-nulls" : ""}">
      <div class="null-action-header">
        <span class="null-action-col">${escapeHtml(meta.label)}</span>
        <span class="null-count-badge${count > 0 ? " nonzero" : ""}">${count} null${count !== 1 ? "s" : ""}</span>
      </div>
      <div class="null-action-pct">${pct}% of ${total_rows} rows</div>
      <select class="col-action-select" data-col="${col}">${opts}</select>
    </div>`;
  }).join("");
  el.nullActionsSection.hidden = false;
}

function renderColSelector(active) {
  if (!el.colCheckboxes) return;
  el.colCheckboxes.innerHTML = Object.entries(COLUMNS).map(([col, meta]) => `
    <label class="col-checkbox-item">
      <input type="checkbox" value="${col}" ${active.includes(col) ? "checked" : ""} />
      <span class="col-checkbox-label">${escapeHtml(meta.label)}</span>
    </label>`).join("");
  el.colSelectSection.hidden = false;
}

function renderDupesSummary(r) {
  if (!el.dupesSummary) return;
  if (r.duplicate_rows === 0) {
    el.dupesSummary.innerHTML = '<p class="dupes-ok">✓ No duplicate rows found.</p>';
    if (el.dedupeBtn) el.dedupeBtn.disabled = true;
  } else {
    el.dupesSummary.innerHTML = `<p class="dupes-warn"><strong>${r.duplicate_rows.toLocaleString()}</strong> extra row(s) across <strong>${r.duplicated_post_ids.toLocaleString()}</strong> post ID(s) that appear more than once.</p>`;
    if (el.dedupeBtn) el.dedupeBtn.disabled = false;
  }
  el.dupesSection.hidden = false;
}

// ── Transform – preview table (raw) ──────────────────────────────────────────

let _previewIsRaw = true;

function renderPreview(previewData) {
  _previewIsRaw = true;
  _previewHandle = previewData.handle || "";
  const { items = [], active_columns = [], total = 0 } = previewData;
  const NUMERIC = new Set(["likes_count","comments_count","views_count","saves_count","weighted_engagement"]);

  if (el.transformTableTitle)
    el.transformTableTitle.textContent = _previewHandle ? `@${_previewHandle} — top ${items.length}` : "Preview";
  if (el.transformTableMeta)
    el.transformTableMeta.textContent = `${total} total row(s) · ${active_columns.length} col(s)`;

  if (el.previewThead) {
    const ths = active_columns.map((c) => {
      const label = c === "weighted_engagement" ? "Wtd Engagement ✦" : (COLUMNS[c]?.label || c);
      const del = c !== "weighted_engagement"
        ? `<button class="btn-delete-col" data-col="${c}" title="Remove column">✕</button>` : "";
      return `<th${NUMERIC.has(c) ? ' class="num"' : ""}><span class="th-inner">${escapeHtml(label)}${del}</span></th>`;
    }).join("");
    el.previewThead.innerHTML = `<tr>${ths}</tr>`;
  }

  if (!el.transformPostsBody) return;
  el.transformPostsBody.innerHTML = items.length
    ? items.map((p) => `<tr>${active_columns.map((c) => {
        let v;
        if (c === "posted_at") v = formatDate(p[c]);
        else if (NUMERIC.has(c)) v = fmt(p[c]);
        else if (c === "permalink") v = p[c] ? `<a class="link-btn" href="${escapeHtml(p[c])}" target="_blank" rel="noopener">Open</a>` : "—";
        else if (c === "content_type") { const t = (p[c]||"post").toLowerCase(); v = `<span class="type-badge ${["reel","video"].includes(t)?t:""}">${escapeHtml(t)}</span>`; }
        else v = p[c] != null ? escapeHtml(String(p[c])) : "—";
        const we = c === "weighted_engagement";
        return `<td${NUMERIC.has(c) ? ' class="num"' : ""}${we ? ' style="font-weight:700;color:var(--blue)"' : ""}>${v}</td>`;
      }).join("")}</tr>`).join("")
    : `<tr class="empty-row"><td colspan="${active_columns.length || 9}">No posts.</td></tr>`;

  el.previewSection.hidden = false;
}

function renderTransformedPreview(data, tableInfo) {
  _previewIsRaw = false;
  const { rows = [], columns = [] } = data;

  if (el.transformTableTitle)
    el.transformTableTitle.textContent = tableInfo.table_name;
  if (el.transformTableMeta)
    el.transformTableMeta.textContent = `${tableInfo.row_count} rows · ${columns.length} col(s) · read-only`;

  if (el.previewThead)
    el.previewThead.innerHTML = `<tr>${columns.map((c) => `<th>${escapeHtml(c)}</th>`).join("")}</tr>`;

  if (!el.transformPostsBody) return;
  el.transformPostsBody.innerHTML = rows.length
    ? rows.map((r) => `<tr>${columns.map((c) => `<td>${r[c] != null ? escapeHtml(String(r[c])) : "—"}</td>`).join("")}</tr>`).join("")
    : `<tr class="empty-row"><td colspan="${columns.length || 4}">No rows.</td></tr>`;

  el.previewSection.hidden = false;
}

async function refreshPreview() {
  const dataset = getSelectedDataset();
  if (!dataset) return;
  try {
    const p = await api(`/datasets/${encodeURIComponent(dataset.handle)}/preview?page_size=${DISPLAY_ROWS}`);
    renderPreview(p);
  } catch (_) {}
}

// ── Transform – actions ───────────────────────────────────────────────────────

async function onCountNulls() {
  const dataset = getSelectedDataset();
  if (!dataset) return;
  if (el.countNullsBtn) el.countNullsBtn.disabled = true;
  setTransformStatus(`Counting nulls…`, "loading");
  try {
    lastNullCounts = await api(`/datasets/${encodeURIComponent(dataset.handle)}/null-counts`);
    renderNullActionsGrid(lastNullCounts);
    const total = Object.values(lastNullCounts.columns).reduce((a, b) => a + b, 0);
    setTransformStatus(`${total.toLocaleString()} null cell(s) across ${lastNullCounts.total_rows} row(s).`, total > 0 ? "" : "success");
  } catch (err) { setTransformStatus(err.message, "error"); }
  finally { if (el.countNullsBtn) el.countNullsBtn.disabled = false; }
}

async function onApplyActions() {
  const dataset = getSelectedDataset();
  if (!dataset || !el.nullActionsGrid) return;
  const actions = Array.from(el.nullActionsGrid.querySelectorAll(".col-action-select"))
    .filter((s) => s.value && s.value !== "keep")
    .map((s) => ({ column: s.dataset.col, action: s.value }));
  if (!actions.length) { setMiniStatus(el.applyActionsStatus, "No non-keep actions selected.", ""); return; }
  if (el.applyActionsBtn) el.applyActionsBtn.disabled = true;
  setMiniStatus(el.applyActionsStatus, `Applying ${actions.length} action(s)…`, "loading");
  let total = 0; const errs = [];
  for (const { column, action } of actions) {
    try {
      const r = await api(`/datasets/${encodeURIComponent(dataset.handle)}/apply-null-action`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ column, action }),
      });
      total += r.rows_affected;
    } catch (e) { errs.push(`${column}: ${e.message}`); }
  }
  setMiniStatus(el.applyActionsStatus, errs.length ? `Errors: ${errs.join("; ")}` : `Done — ${total} row(s) affected.`, errs.length ? "error" : "success");
  await onCountNulls(); await refreshPreview();
  if (el.applyActionsBtn) el.applyActionsBtn.disabled = false;
}

async function onSaveColumns() {
  const dataset = getSelectedDataset();
  if (!dataset || !el.colCheckboxes) return;
  const checked = Array.from(el.colCheckboxes.querySelectorAll("input[type=checkbox]:checked")).map((cb) => cb.value);
  if (!checked.length) { setMiniStatus(el.saveColsStatus, "Select at least one column.", "error"); return; }
  if (el.saveColsBtn) el.saveColsBtn.disabled = true;
  setMiniStatus(el.saveColsStatus, "Saving…", "loading");
  try {
    await api(`/datasets/${encodeURIComponent(dataset.handle)}/config`, {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ selected_columns: checked }),
    });
    lastActiveColumns = checked;
    setMiniStatus(el.saveColsStatus, `Saved — ${checked.length} column(s) active.`, "success");
    await refreshPreview();
  } catch (err) { setMiniStatus(el.saveColsStatus, err.message, "error"); }
  finally { if (el.saveColsBtn) el.saveColsBtn.disabled = false; }
}

async function onDeleteColumn(col) {
  const dataset = getSelectedDataset();
  if (!dataset || !col) return;
  const current = lastActiveColumns || Object.keys(COLUMNS);
  const updated = current.filter((c) => c !== col);
  if (!updated.length) { setTransformStatus("Cannot remove the last column.", "error"); return; }
  try {
    await api(`/datasets/${encodeURIComponent(dataset.handle)}/config`, {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ selected_columns: updated }),
    });
    lastActiveColumns = updated;
    if (el.colCheckboxes)
      el.colCheckboxes.querySelectorAll("input[type=checkbox]").forEach((cb) => { cb.checked = updated.includes(cb.value); });
    setMiniStatus(el.saveColsStatus, `Column "${COLUMNS[col]?.label || col}" removed.`, "success");
    await refreshPreview();
  } catch (err) { setTransformStatus(err.message, "error"); }
}

async function onDedupe() {
  const dataset = getSelectedDataset();
  if (!dataset) return;
  if (!window.confirm(`Remove duplicate rows from @${dataset.handle}?\nThe earliest copy of each post is kept.`)) return;
  if (el.dedupeBtn) el.dedupeBtn.disabled = true;
  setMiniStatus(el.dedupeStatus, "Removing duplicates…", "loading");
  try {
    const res = await api(`/datasets/${encodeURIComponent(dataset.handle)}/dedupe`, { method: "POST" });
    setMiniStatus(el.dedupeStatus, `Removed ${res.rows_deleted} duplicate row(s).`, "success");
    renderDupesSummary(await api(`/datasets/${encodeURIComponent(dataset.handle)}/duplicates`));
    await refreshPreview(); await loadDatasets();
    if (el.datasetSelect) el.datasetSelect.value = dataset.handle;
  } catch (err) { setMiniStatus(el.dedupeStatus, err.message, "error"); if (el.dedupeBtn) el.dedupeBtn.disabled = false; }
}

async function onEnforceFloors() {
  const dataset = getSelectedDataset();
  if (!dataset) return;
  if (el.enforceFloorsBtn) el.enforceFloorsBtn.disabled = true;
  setMiniStatus(el.enforceFloorsStatus, "Applying…", "loading");
  try {
    const res = await api(`/datasets/${encodeURIComponent(dataset.handle)}/enforce-floors`, { method: "POST" });
    const parts = Object.entries(res.rows_updated).map(([c, n]) => `${c.replace("_count","")}:${n}`);
    setMiniStatus(el.enforceFloorsStatus, parts.length ? `Updated — ${parts.join(", ")}.` : "Nothing below floor.", "success");
    const [s, p] = await Promise.all([
      api(`/datasets/${encodeURIComponent(dataset.handle)}/preview?page_size=${DISPLAY_ROWS}`),
    ]);
    renderPreview(s);
  } catch (err) { setMiniStatus(el.enforceFloorsStatus, err.message, "error"); }
  finally { if (el.enforceFloorsBtn) el.enforceFloorsBtn.disabled = false; }
}

async function onSaveTransformed() {
  const dataset = getSelectedDataset();
  if (!dataset || !el.transformedNameInput) return;
  const name = el.transformedNameInput.value.trim();
  if (!name) { setMiniStatus(el.saveTransformedStatus, "Enter a table name suffix.", "error"); return; }
  if (el.saveTransformedBtn) el.saveTransformedBtn.disabled = true;
  setMiniStatus(el.saveTransformedStatus, "Creating table…", "loading");
  try {
    const res = await api(`/datasets/${encodeURIComponent(dataset.handle)}/save-transformed`, {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name, overwrite: el.overwriteCheckbox?.checked ?? false }),
    });
    setMiniStatus(el.saveTransformedStatus,
      `✓ "${res.dest_table}" created — ${res.row_count.toLocaleString()} row(s), ${res.columns.length} col(s).`, "success");
  } catch (err) { setMiniStatus(el.saveTransformedStatus, err.message, "error"); }
  finally { if (el.saveTransformedBtn) el.saveTransformedBtn.disabled = false; }
}

async function onDeleteDataset() {
  const dataset     = getSelectedDataset();
  const transformed = getSelectedTransformed();
  if (!dataset && !transformed) return;

  if (dataset) {
    if (!window.confirm(`Delete dataset "@${dataset.handle}"?\n\nDrops ${dataset.table_name}, all runs, and column config. Cannot be undone.`)) return;
    if (el.deleteDatasetBtn) el.deleteDatasetBtn.disabled = true;
    setTransformStatus(`Deleting @${dataset.handle}…`, "loading");
    try {
      const r = await api(`/datasets/${encodeURIComponent(dataset.handle)}`, { method: "DELETE" });
      setTransformStatus(`Deleted @${r.handle} — "${r.table_name}" dropped, ${r.runs_deleted} run(s) removed.`, "success");
    } catch (err) { setTransformStatus(err.message, "error"); if (el.deleteDatasetBtn) el.deleteDatasetBtn.disabled = false; return; }
  } else {
    if (!window.confirm(`Permanently drop table "${transformed.table_name}"? Cannot be undone.`)) return;
    if (el.deleteDatasetBtn) el.deleteDatasetBtn.disabled = true;
    setTransformStatus(`Dropping ${transformed.table_name}…`, "loading");
    try {
      await api(`/transformed-tables/${encodeURIComponent(transformed.name)}`, { method: "DELETE" });
      setTransformStatus(`Dropped "${transformed.table_name}".`, "success");
    } catch (err) { setTransformStatus(err.message, "error"); if (el.deleteDatasetBtn) el.deleteDatasetBtn.disabled = false; return; }
  }
  resetTransformSections();
  await loadDatasets();
}

// ── Visualise tab ─────────────────────────────────────────────────────────────

async function loadTransformedTables() {
  if (!el.visTableSelect) return;
  el.visTableSelect.disabled = true;
  setVisStatus("Loading tables…", "loading");
  try {
    transformedCache = await api("/transformed-tables");
    el.visTableSelect.innerHTML = "";
    if (!transformedCache.length) {
      el.visTableSelect.innerHTML = '<option value="">No transformed tables yet — save one in Transform & Clean</option>';
      setVisStatus("", "");
      return;
    }
    el.visTableSelect.innerHTML = '<option value="">Choose a table…</option>';
    for (const t of transformedCache) {
      const opt = document.createElement("option");
      opt.value = t.name;
      opt.textContent = `${t.table_name}  (${t.row_count} rows)`;
      el.visTableSelect.appendChild(opt);
    }
    el.visTableSelect.disabled = false;
    setVisStatus("", "");
  } catch (err) {
    el.visTableSelect.innerHTML = '<option value="">Failed to load</option>';
    setVisStatus(err.message, "error");
  }
}

async function onVisTableChange() {
  const name = el.visTableSelect?.value;
  [el.visStatsSection, el.visHistSection].forEach((s) => { if (s) s.hidden = true; });
  if (!name) return;

  setVisStatus(`Loading ${name}…`, "loading");
  try {
    const chartData = await api(`/transformed-tables/${encodeURIComponent(name)}/chart-data`);
    const useLog = el.logScaleChk?.checked ?? false;
    renderDescribeTable(chartData, useLog);
    renderHistograms(chartData, useLog);
    setVisStatus(`${chartData.row_count} row(s) loaded.`, "success");
  } catch (err) { setVisStatus(err.message, "error"); }
}

function onLogScaleChange() {
  if (el.visTableSelect?.value) onVisTableChange();
}

// ── Stats describe table ──────────────────────────────────────────────────────

function computeStats(vals) {
  if (!vals.length) return { count: 0, mean: null, std: null, min: null, p25: null, p50: null, p75: null, max: null };
  const s = [...vals].sort((a, b) => a - b);
  const n = s.length;
  const mean = s.reduce((a, b) => a + b, 0) / n;
  const variance = n > 1 ? s.reduce((a, b) => a + (b - mean) ** 2, 0) / (n - 1) : 0;
  return {
    count: n,
    mean,
    std: Math.sqrt(variance),
    min: s[0],
    p25: pct(s, 25),
    p50: pct(s, 50),
    p75: pct(s, 75),
    max: s[n - 1],
  };
}

function pct(sorted, p) {
  const idx = (p / 100) * (sorted.length - 1);
  const lo = Math.floor(idx), hi = Math.ceil(idx);
  return sorted[lo] + (sorted[hi] - sorted[lo]) * (idx - lo);
}

function applyLog(vals) { return vals.map((v) => Math.log1p(Math.max(v, 0))); }

function renderDescribeTable(chartData, useLog) {
  if (!el.visStatsBody) return;
  const colLabel = (c) => c.replace(/_/g, " ").replace(/\b\w/g, (l) => l.toUpperCase());
  el.visStatsBody.innerHTML = chartData.numeric_columns.map((col) => {
    const raw = chartData.data[col] || [];
    const vals = useLog ? applyLog(raw) : raw;
    const s = computeStats(vals);
    return `<tr>
      <td><strong>${escapeHtml(colLabel(col))}${useLog ? " <small>(log1p)</small>" : ""}</strong></td>
      <td class="num">${fmt(s.count)}</td>
      <td class="num">${fmt(s.mean, 2)}</td>
      <td class="num">${fmt(s.std, 2)}</td>
      <td class="num">${fmt(s.min, 2)}</td>
      <td class="num">${fmt(s.p25, 2)}</td>
      <td class="num">${fmt(s.p50, 2)}</td>
      <td class="num">${fmt(s.p75, 2)}</td>
      <td class="num">${fmt(s.max, 2)}</td>
    </tr>`;
  }).join("");
  el.visStatsSection.hidden = false;
}

// ── Histogram charts ──────────────────────────────────────────────────────────

/** Abbreviate large numbers for axis labels: 12500 → "12.5k", 2300000 → "2.3M" */
function fmtTick(v) {
  const n = Number(v);
  if (!Number.isFinite(n)) return String(v);
  const abs = Math.abs(n);
  if (abs >= 1_000_000) return (n / 1_000_000).toFixed(abs >= 10_000_000 ? 0 : 1).replace(/\.0$/, "") + "M";
  if (abs >= 1_000)     return (n / 1_000).toFixed(abs >= 10_000 ? 0 : 1).replace(/\.0$/, "") + "k";
  return Number.isInteger(n) ? String(n) : n.toFixed(2);
}

/** Pick a human-friendly step size (1, 2, 5, 10 × 10^n) for ~targetBins bins. */
function niceStep(range, targetBins = 12) {
  if (range <= 0) return 1;
  const raw = range / targetBins;
  const mag = Math.pow(10, Math.floor(Math.log10(raw)));
  const norm = raw / mag;
  const nice = norm <= 1 ? 1 : norm <= 2 ? 2 : norm <= 5 ? 5 : 10;
  return nice * mag;
}

/** Compute histogram bins aligned to round numbers. Returns {edges, counts}. */
function histogramBins(vals) {
  if (!vals.length) return { edges: [], counts: [] };
  const mn = Math.min(...vals), mx = Math.max(...vals);
  if (mn === mx) return { edges: [mn, mn + 1], counts: [vals.length] };

  const step = niceStep(mx - mn);
  const start = Math.floor(mn / step) * step;

  const edges = [];
  for (let e = start; e <= mx + step; e = Math.round((e + step) * 1e10) / 1e10) {
    edges.push(e);
    if (edges.length > 40) break; // guard
  }

  const counts = new Array(edges.length - 1).fill(0);
  for (const v of vals) {
    const idx = Math.min(Math.floor((v - start) / step), counts.length - 1);
    if (idx >= 0) counts[idx]++;
  }
  return { edges, counts };
}

function renderHistograms(chartData, useLog) {
  if (!el.visHistGrid) return;
  el.visHistGrid.innerHTML = "";

  if (el.visHistDesc) el.visHistDesc.textContent = useLog
    ? "Histograms of log1p(metric) — log scale reduces skew for large-range metrics."
    : "Distribution of each metric. Bins aligned to round numbers.";

  for (const col of chartData.numeric_columns) {
    const raw = chartData.data[col] || [];
    const vals = useLog ? applyLog(raw) : raw;
    const colLabel = col.replace(/_/g, " ").replace(/\b\w/g, (l) => l.toUpperCase());
    const suffix = useLog ? " (log1p)" : "";

    const wrap = document.createElement("div");
    wrap.className = "chart-card";
    wrap.innerHTML = `<h3 class="chart-card-title">${escapeHtml(colLabel + suffix)}</h3><canvas id="hist-${col}"></canvas>`;
    el.visHistGrid.appendChild(wrap);

    const { edges, counts } = histogramBins(vals);
    // Labels: show the left edge of each bin, formatted nicely.
    const labels = edges.slice(0, counts.length).map(fmtTick);

    const id = `hist-${col}`;
    if (_chartInstances[id]) _chartInstances[id].destroy();
    const ctx = document.getElementById(id).getContext("2d");
    _chartInstances[id] = new Chart(ctx, {
      type: "bar",
      data: {
        labels,
        datasets: [{
          label: colLabel,
          data: counts,
          backgroundColor: "rgba(30,91,184,0.55)",
          borderColor: "rgba(30,91,184,0.85)",
          borderWidth: 1,
          borderRadius: 2,
          categoryPercentage: 1.0,
          barPercentage: 0.95,
        }],
      },
      options: {
        responsive: true,
        maintainAspectRatio: true,
        animation: { duration: 250 },
        plugins: { legend: { display: false }, tooltip: {
          callbacks: {
            title: (items) => {
              const i = items[0].dataIndex;
              const lo = edges[i], hi = edges[i + 1];
              return `${fmtTick(lo)} – ${fmtTick(hi)}`;
            },
            label: (item) => `Count: ${item.raw.toLocaleString()}`,
          },
        }},
        scales: {
          x: {
            ticks: {
              maxTicksLimit: 8,
              maxRotation: 30,
              minRotation: 0,
              autoSkip: true,
              font: { size: 10 },
            },
            title: {
              display: true,
              text: colLabel + (useLog ? " (log1p)" : ""),
              font: { size: 11 },
              color: "#5c7291",
            },
            grid: { display: false },
          },
          y: {
            beginAtZero: true,
            ticks: { font: { size: 10 }, callback: (v) => fmtTick(v) },
            title: { display: true, text: "Count", font: { size: 11 }, color: "#5c7291" },
            grid: { color: "rgba(0,0,0,0.05)" },
          },
        },
      },
    });
  }
  el.visHistSection.hidden = false;
}

// ── Analytics tab ─────────────────────────────────────────────────────────────

function setAnStatus(t, k = "") {
  if (el.anStatus) { el.anStatus.textContent = t; el.anStatus.className = `status-message${k ? " " + k : ""}`; }
}

async function loadAnalyticsTables() {
  if (!el.anTableSelect) return;
  el.anTableSelect.disabled = true;
  if (el.anRunBtn) el.anRunBtn.disabled = true;
  setAnStatus("Loading tables…", "loading");
  try {
    const tables = await api("/transformed-tables");
    el.anTableSelect.innerHTML = "";
    if (!tables.length) {
      el.anTableSelect.innerHTML = '<option value="">No transformed tables yet — save one in Transform &amp; Clean</option>';
      setAnStatus("", "");
      return;
    }
    el.anTableSelect.innerHTML = '<option value="">Choose a table…</option>';
    for (const t of tables) {
      const opt = document.createElement("option");
      opt.value = t.name;
      opt.textContent = `${t.table_name}  (${t.row_count} rows)`;
      el.anTableSelect.appendChild(opt);
    }
    el.anTableSelect.disabled = false;
    setAnStatus("", "");
  } catch (err) {
    el.anTableSelect.innerHTML = '<option value="">Failed to load</option>';
    setAnStatus(err.message, "error");
  }
}

function onAnTableChange() {
  const name = el.anTableSelect?.value;
  if (el.anRunBtn) el.anRunBtn.disabled = !name;
}

function getAnalyticsFilters() {
  const selectedTypes = Array.from(document.querySelectorAll(".an-type-check"))
    .filter((cb) => cb.checked)
    .map((cb) => cb.value);
  return {
    metric: el.anMetricSelect?.value || "weighted_engagement",
    date_from: el.anDateFrom?.value || null,
    date_to: el.anDateTo?.value || null,
    content_types: selectedTypes.length ? selectedTypes : null,
  };
}

// ── Plotly helper ─────────────────────────────────────────────────────────────

function renderPlotly(divId, figJson) {
  const div = document.getElementById(divId);
  if (!div) return;
  if (!figJson || figJson === "{}" || figJson === "null") {
    div.innerHTML = '<p class="chart-empty">No data available.</p>';
    return;
  }
  try {
    const fig = JSON.parse(figJson);
    if (!fig.data || !fig.data.length) {
      div.innerHTML = '<p class="chart-empty">No data to display.</p>';
      return;
    }
    if (typeof Plotly !== "undefined") {
      Plotly.react(div, fig.data, fig.layout || {}, { responsive: true, displayModeBar: false });
    } else {
      div.innerHTML = '<p class="chart-empty">Plotly.js not loaded.</p>';
    }
  } catch (e) {
    div.innerHTML = `<p class="chart-empty">Chart error: ${escapeHtml(e.message)}</p>`;
  }
}

function renderAnTable(theadId, tbodyId, tableData) {
  const thead = document.getElementById(theadId);
  const tbody = document.getElementById(tbodyId);
  if (!thead || !tbody || !tableData || !tableData.headers) return;
  thead.innerHTML = `<tr>${tableData.headers.map((h) => `<th>${escapeHtml(String(h))}</th>`).join("")}</tr>`;
  tbody.innerHTML = tableData.rows && tableData.rows.length
    ? tableData.rows.map((row) =>
        `<tr>${row.map((v) => `<td>${v != null ? escapeHtml(String(v)) : "—"}</td>`).join("")}</tr>`
      ).join("")
    : `<tr class="empty-row"><td colspan="${tableData.headers.length}">No data.</td></tr>`;
}

function renderAnKpis(containerId, kpis) {
  const container = document.getElementById(containerId);
  if (!container) return;
  container.innerHTML = Object.entries(kpis)
    .filter(([, v]) => v != null)
    .map(([k, v]) => {
      const label = k.replace(/_/g, " ").replace(/\b\w/g, (l) => l.toUpperCase());
      const val = Number.isFinite(Number(v))
        ? fmt(Number(v), Number.isInteger(Number(v)) ? 0 : 2)
        : escapeHtml(String(v));
      return `<div class="an-kpi-card"><span class="an-kpi-value">${val}</span><span class="an-kpi-label">${escapeHtml(label)}</span></div>`;
    }).join("");
}

// ── Analytics chart tooltip ───────────────────────────────────────────────────

// One shared floating tooltip element — created once, reused on every hover.
const _anTooltipEl = (() => {
  const d = document.createElement("div");
  d.id = "an-chart-tooltip";
  document.body.appendChild(d);
  return d;
})();

function showAnTooltip(text, rect) {
  _anTooltipEl.textContent = text;
  // Position to the right of the card, or fall back to below it.
  const tooltipW = 320;
  const gap      = 12;
  let left = rect.right + gap;
  if (left + tooltipW > window.innerWidth - 8) {
    left = Math.max(8, rect.left + (rect.width - tooltipW) / 2);
  }
  let top = rect.top + window.scrollY;
  // Clamp so it stays inside the viewport vertically
  const maxTop = window.scrollY + window.innerHeight - 200;
  if (top > maxTop) top = maxTop;
  _anTooltipEl.style.left = `${Math.round(left)}px`;
  _anTooltipEl.style.top  = `${Math.round(rect.top)}px`;
  _anTooltipEl.classList.add("visible");
}

function hideAnTooltip() {
  _anTooltipEl.classList.remove("visible");
}

function onAnChartHover(e) {
  const card = e.target.closest(".chart-card");
  if (!card) return;
  const plotlyDiv = card.querySelector("[id^='an-']");
  if (!plotlyDiv) return;
  const text = _anExplanations[plotlyDiv.id];
  if (!text) return;
  showAnTooltip(text, card.getBoundingClientRect());
}

function onAnChartHoverOut(e) {
  // Only hide when the pointer truly leaves the card (not just a child element).
  const card = e.target.closest(".chart-card");
  if (!card) return;
  if (!card.contains(e.relatedTarget)) hideAnTooltip();
}

// ── Run analysis ──────────────────────────────────────────────────────────────

async function runAnalysis() {
  const name = el.anTableSelect?.value;
  if (!name) return;
  if (el.anRunBtn) el.anRunBtn.disabled = true;
  [el.anCpSection, el.anPsSection, el.anTaSection].forEach((s) => { if (s) s.hidden = true; });
  setAnStatus("Running analysis…", "loading");

  const filters = getAnalyticsFilters();

  try {
    const [cpData, psData, taData] = await Promise.all([
      api(`/analytics/${encodeURIComponent(name)}/content-performance`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify(filters),
      }),
      api(`/analytics/${encodeURIComponent(name)}/posting-strategy`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify(filters),
      }),
      api(`/analytics/${encodeURIComponent(name)}/trend-analytics`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify(filters),
      }),
    ]);
    renderContentPerformance(cpData);
    renderPostingStrategy(psData);
    renderTrendAnalytics(taData);
    setAnStatus(`Analysis complete — ${(cpData.kpis.total_posts || 0).toLocaleString()} posts analysed.`, "success");
  } catch (err) {
    setAnStatus(err.message, "error");
  } finally {
    if (el.anRunBtn) el.anRunBtn.disabled = false;
  }
}

function renderContentPerformance(data) {
  renderAnKpis("an-cp-kpis", {
    "Total Posts": data.kpis.total_posts,
    "75th-Pct Threshold": data.kpis.threshold_75th,
  });
  renderAnTable("an-top10-thead", "an-top10-body", data.tables.top10);
  renderAnTable("an-bottom10-thead", "an-bottom10-body", data.tables.bottom10);
  renderAnTable("an-format-thead", "an-format-body", data.tables.format_stats);
  renderPlotly("an-format-chart", data.charts.format_comparison);
  renderPlotly("an-hitrate-chart", data.charts.hit_rate);
  // Store explanations keyed by Plotly div id
  if (data.explanations) {
    if (data.explanations.format_comparison) _anExplanations["an-format-chart"]  = data.explanations.format_comparison;
    if (data.explanations.hit_rate)          _anExplanations["an-hitrate-chart"] = data.explanations.hit_rate;
  }
  if (el.anCpSection) el.anCpSection.hidden = false;
}

function renderPostingStrategy(data) {
  renderAnKpis("an-ps-kpis", {
    "Total Posts": data.kpis.total_posts,
    "Weeks Covered": data.kpis.weeks_covered,
    "Consistency Index (σ posts/week)": data.kpis.consistency_index,
  });
  renderPlotly("an-cadence-chart", data.charts.cadence);
  renderPlotly("an-heatmap-chart", data.charts.heatmap);
  renderPlotly("an-day-chart", data.charts.by_day);
  renderPlotly("an-hour-chart", data.charts.by_hour);
  if (data.explanations) {
    if (data.explanations.cadence)  _anExplanations["an-cadence-chart"]  = data.explanations.cadence;
    if (data.explanations.heatmap)  _anExplanations["an-heatmap-chart"]  = data.explanations.heatmap;
    if (data.explanations.by_day)   _anExplanations["an-day-chart"]      = data.explanations.by_day;
    if (data.explanations.by_hour)  _anExplanations["an-hour-chart"]     = data.explanations.by_hour;
  }
  if (el.anPsSection) el.anPsSection.hidden = false;
}

function renderTrendAnalytics(data) {
  renderAnKpis("an-ta-kpis", {
    "Total Posts": data.kpis.total_posts,
    "Granularity": data.granularity,
    ...(data.kpis.before_posts != null ? { "Before Event Posts": data.kpis.before_posts } : {}),
    ...(data.kpis.after_posts  != null ? { "After Event Posts":  data.kpis.after_posts  } : {}),
  });
  renderPlotly("an-trend-chart", data.charts.engagement_trend);
  renderPlotly("an-posts-trend-chart", data.charts.posts_trend);
  if (data.explanations) {
    if (data.explanations.engagement_trend) _anExplanations["an-trend-chart"]       = data.explanations.engagement_trend;
    if (data.explanations.posts_trend)      _anExplanations["an-posts-trend-chart"] = data.explanations.posts_trend;
  }
  if (el.anTaSection) el.anTaSection.hidden = false;
}

async function onAnEventCompare() {
  const name = el.anTableSelect?.value;
  const eventDate = el.anEventDate?.value;
  if (!name) { setAnStatus("Select a table first.", "error"); return; }
  if (!eventDate) { setAnStatus("Pick an event date.", "error"); return; }
  if (el.anEventBtn) el.anEventBtn.disabled = true;
  setAnStatus("Comparing before/after…", "loading");
  try {
    const filters = { ...getAnalyticsFilters(), event_date: eventDate };
    const data = await api(`/analytics/${encodeURIComponent(name)}/trend-analytics`, {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify(filters),
    });
    renderAnTable("an-ba-thead", "an-ba-body", data.tables.before_after);
    renderPlotly("an-ba-chart", data.charts.before_after);
    if (el.anBaContainer) el.anBaContainer.hidden = false;
    setAnStatus("Before/after comparison updated.", "success");
  } catch (err) {
    setAnStatus(err.message, "error");
  } finally {
    if (el.anEventBtn) el.anEventBtn.disabled = false;
  }
}

// ── Forecasting tab ───────────────────────────────────────────────────────────

function setFcStatus(t, k = "") {
  if (el.fcStatus) { el.fcStatus.textContent = t; el.fcStatus.className = `status-message${k ? " " + k : ""}`; }
}
function setFcRunStatus(t, k = "") {
  if (el.fcRunStatus) { el.fcRunStatus.textContent = t; el.fcRunStatus.className = `status-message${k ? " " + k : ""}`; }
}

async function loadForecastTables() {
  if (!el.fcTableSelect) return;
  el.fcTableSelect.disabled = true;
  if (el.fcPrepareBtn) el.fcPrepareBtn.disabled = true;
  setFcStatus("Loading tables…", "loading");
  try {
    const tables = await api("/transformed-tables");
    el.fcTableSelect.innerHTML = "";
    if (!tables.length) {
      el.fcTableSelect.innerHTML = '<option value="">No transformed tables — save one first</option>';
      setFcStatus("", "");
      return;
    }
    el.fcTableSelect.innerHTML = '<option value="">Choose a table…</option>';
    for (const t of tables) {
      const opt = document.createElement("option");
      opt.value = t.name;
      opt.textContent = `${t.table_name}  (${t.row_count} rows)`;
      el.fcTableSelect.appendChild(opt);
    }
    el.fcTableSelect.disabled = false;
    setFcStatus("", "");
  } catch (err) {
    el.fcTableSelect.innerHTML = '<option value="">Failed to load</option>';
    setFcStatus(err.message, "error");
  }
}

function onFcTableChange() {
  if (el.fcPrepareBtn) el.fcPrepareBtn.disabled = !el.fcTableSelect?.value;
}

function _fcFreq() {
  return document.querySelector('input[name="fc-freq"]:checked')?.value || "W";
}

let _fcLastSummary = null;   // keep for PDF re-request

async function onFcPrepare() {
  const name = el.fcTableSelect?.value;
  if (!name) return;
  if (el.fcPrepareBtn) el.fcPrepareBtn.disabled = true;
  [el.fcTsSection, el.fcRecSection, el.fcResultsSection].forEach((s) => { if (s) s.hidden = true; });
  setFcStatus("Preparing series & fetching recommendations…", "loading");

  const body = { metric: el.fcMetricSelect?.value || "weighted_engagement", freq: _fcFreq() };

  try {
    const [prepData, recData] = await Promise.all([
      api(`/forecasting/${encodeURIComponent(name)}/prepare`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      }),
      api(`/forecasting/${encodeURIComponent(name)}/recommend`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      }),
    ]);

    _fcLastSummary = prepData.ts_summary;

    // Render time-series preview
    renderAnKpis("fc-ts-kpis", {
      "Data Points": prepData.ts_summary.length,
      "From":        prepData.ts_summary.start,
      "To":          prepData.ts_summary.end,
      "Mean":        prepData.ts_summary.mean,
      "Std Dev":     prepData.ts_summary.std,
      "Missing":     `${prepData.ts_summary.missing_pct}%`,
    });
    if (prepData.ts_summary.warning) {
      if (el.fcTsWarning) { el.fcTsWarning.textContent = "⚠ " + prepData.ts_summary.warning; el.fcTsWarning.hidden = false; }
    } else {
      if (el.fcTsWarning) el.fcTsWarning.hidden = true;
    }
    renderPlotly("fc-ts-chart", prepData.chart);
    if (el.fcTsSection) el.fcTsSection.hidden = false;

    // Render model recommendation cards
    renderFcModelCards(recData.recommendations);

    const resolvedFreq  = prepData.resolved_freq || prepData.ts_summary.freq || _fcFreq();
    const freqLabel     = resolvedFreq === "D" ? "daily" : "weekly";
    const nRaw          = prepData.ts_summary.n_raw ?? "?";
    const nPoints       = prepData.ts_summary.length;
    setFcStatus(
      `Series ready · ${nRaw} posts → ${nPoints} ${freqLabel} time-series points.`,
      "success",
    );
  } catch (err) {
    setFcStatus(err.message, "error");
  } finally {
    if (el.fcPrepareBtn) el.fcPrepareBtn.disabled = false;
  }
}

function renderFcModelCards(recs) {
  if (!el.fcModelCards) return;
  el.fcModelCards.innerHTML = recs.map((r, i) => `
    <div class="fc-model-card">
      <label class="fc-model-label">
        <input type="checkbox" class="fc-model-check" value="${escapeHtml(r.id)}" ${i === 0 ? "checked" : ""} />
        <span class="fc-model-name">${escapeHtml(r.name)}</span>
      </label>
      <p class="fc-model-reason">${escapeHtml(r.short_reason)}</p>
      <p class="fc-model-notes">${escapeHtml(r.notes)}</p>
    </div>`).join("");
  if (el.fcRecSection) el.fcRecSection.hidden = false;
}

async function onFcRun() {
  const name = el.fcTableSelect?.value;
  if (!name) return;
  const model_ids = Array.from(document.querySelectorAll(".fc-model-check:checked")).map((cb) => cb.value);
  if (!model_ids.length) { setFcRunStatus("Select at least one model.", "error"); return; }

  if (el.fcRunBtn) el.fcRunBtn.disabled = true;
  if (el.fcResultsSection) el.fcResultsSection.hidden = true;
  setFcRunStatus("Running forecast(s)… this may take a moment.", "loading");

  const horizon = parseInt(el.fcHorizon?.value || "8", 10);
  const body = {
    metric:    el.fcMetricSelect?.value || "weighted_engagement",
    freq:      _fcFreq(),
    model_ids,
    horizon:   Number.isFinite(horizon) ? Math.max(2, Math.min(52, horizon)) : 8,
  };

  try {
    const data = await api(`/forecasting/${encodeURIComponent(name)}/run`, {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });

    renderFcResults(data);
    const errMsg = data.errors?.length
      ? `  (${data.errors.length} model(s) failed: ${data.errors.map((e) => e.model_id).join(", ")})`
      : "";
    setFcRunStatus(`Done — ${data.results.length} forecast(s) generated.${errMsg}`, "success");
  } catch (err) {
    setFcRunStatus(err.message, "error");
  } finally {
    if (el.fcRunBtn) el.fcRunBtn.disabled = false;
  }
}

function renderFcResults(data) {
  const { results = [], summary_text = "", report_id, errors = [] } = data;
  if (!el.fcModelResults) return;
  el.fcModelResults.innerHTML = "";

  for (const res of results) {
    const chartDivId = `fc-chart-${res.model_id}`;
    const card = document.createElement("div");
    card.className = "fc-result-card tool-section";
    card.innerHTML = `
      <h3 class="fc-result-title">${escapeHtml(res.model_name)}</h3>
      <div class="an-kpi-row">
        <div class="an-kpi-card"><span class="an-kpi-value">${res.metrics.mae ?? "—"}</span><span class="an-kpi-label">MAE</span></div>
        <div class="an-kpi-card"><span class="an-kpi-value">${res.metrics.rmse ?? "—"}</span><span class="an-kpi-label">RMSE</span></div>
        <div class="an-kpi-card"><span class="an-kpi-value">${res.metrics.mape != null ? res.metrics.mape + "%" : "—"}</span><span class="an-kpi-label">MAPE</span></div>
      </div>
      <div id="${chartDivId}" class="an-plotly-div an-plotly-tall" style="margin-top:.5rem"></div>`;
    el.fcModelResults.appendChild(card);
    renderPlotly(chartDivId, res.chart);
  }

  // Comparison table (if multiple)
  if (results.length > 1 && el.fcCmpWrap) {
    renderAnTable("fc-cmp-thead", "fc-cmp-body", {
      headers: ["Model", "MAE", "RMSE", "MAPE"],
      rows: results.map((r) => [
        r.model_name,
        r.metrics.mae ?? "—",
        r.metrics.rmse ?? "—",
        r.metrics.mape != null ? r.metrics.mape + "%" : "—",
      ]),
    });
    el.fcCmpWrap.hidden = false;
  } else if (el.fcCmpWrap) {
    el.fcCmpWrap.hidden = true;
  }

  // LLM summary
  if (el.fcSummaryText) {
    el.fcSummaryText.innerHTML = summary_text
      .split("\n\n")
      .map((p) => `<p>${escapeHtml(p.replace(/\*\*/g, ""))}</p>`)
      .join("");
  }

  // PDF download
  if (el.fcDownloadBtn) {
    if (report_id) {
      el.fcDownloadBtn.disabled = false;
      el.fcDownloadBtn.onclick = () => {
        window.open(`/forecasting/report/${encodeURIComponent(report_id)}`, "_blank");
      };
      if (el.fcPdfNote) el.fcPdfNote.textContent = "PDF report ready.";
    } else {
      el.fcDownloadBtn.disabled = true;
      if (el.fcPdfNote) el.fcPdfNote.textContent = "PDF unavailable — install reportlab.";
    }
  }

  if (el.fcResultsSection) el.fcResultsSection.hidden = false;
}

// ── Scraper actions ───────────────────────────────────────────────────────────

async function pollRun(runId) {
  while (true) {
    const run = await api(`/runs/${runId}`);
    if (run.status === "complete") {
      if (run.posts_count === 0) throw new Error(`@${run.params?.handle || "?"} ${PROFILE_ERROR_HINT}.`);
      return run;
    }
    if (run.status === "failed") throw new Error(run.error_message || "Scrape failed");
    setStatus(`Scraping @${run.params?.handle || "…"}… (${run.status})`, "loading");
    await new Promise((r) => setTimeout(r, POLL_MS));
  }
}

async function onSearch() {
  if (!el.handleInput || !el.searchBtn) return;
  const handle = normalizeHandle(el.handleInput.value);
  const maxPosts = getMaxPosts();
  if (!handle) { setStatus("Enter an Instagram username.", "error"); return; }
  if (!HANDLE_RE.test(handle)) { setStatus("Invalid username.", "error"); return; }
  el.searchBtn.disabled = true;
  setStatus(`Starting scrape for @${handle} (${maxPosts} posts)…`, "loading");
  try {
    const run = await api("/runs", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ platform: "instagram", handle, max_posts: maxPosts }) });
    setStatus(`Scraping @${handle} — ${maxPosts} posts (run #${run.id})…`, "loading");
    const finished = await pollRun(run.id);
    const page = await api(`/runs/${run.id}/posts?page=1&page_size=10`);
    if (!page.items.length) throw new Error(`@${handle} ${PROFILE_ERROR_HINT}.`);
    renderPosts(page.items, handle, finished.posts_count);
    setStatus(`Done — ${finished.posts_count} posts saved for @${handle}.`, "success");
  } catch (err) { setStatus(err.message || "Something went wrong.", "error"); }
  finally { el.searchBtn.disabled = false; }
}

// ── Event wiring ──────────────────────────────────────────────────────────────

function bindEvents() {
  el.nav?.addEventListener("click", (e) => {
    const btn = e.target.closest(".nav-item");
    if (btn && el.nav.contains(btn)) { e.preventDefault(); const id = btn.getAttribute("data-tab"); if (id) switchTab(id); }
  });
  el.maxPostsRange?.addEventListener("input", updateRangeVisual);
  el.searchBtn?.addEventListener("click", onSearch);
  el.handleInput?.addEventListener("keydown", (e) => { if (e.key === "Enter") onSearch(); });
  el.datasetSelect?.addEventListener("change", onDatasetChange);
  el.countNullsBtn?.addEventListener("click", onCountNulls);
  el.deleteDatasetBtn?.addEventListener("click", onDeleteDataset);
  el.dedupeBtn?.addEventListener("click", onDedupe);
  el.applyActionsBtn?.addEventListener("click", onApplyActions);
  el.saveColsBtn?.addEventListener("click", onSaveColumns);
  el.enforceFloorsBtn?.addEventListener("click", onEnforceFloors);
  el.saveTransformedBtn?.addEventListener("click", onSaveTransformed);
  el.previewThead?.addEventListener("click", (e) => {
    const btn = e.target.closest(".btn-delete-col");
    if (btn && _previewIsRaw) onDeleteColumn(btn.dataset.col);
  });
  // Visualise tab
  el.visTableSelect?.addEventListener("change", onVisTableChange);
  el.logScaleChk?.addEventListener("change", onLogScaleChange);
  // Analytics tab
  el.anTableSelect?.addEventListener("change", onAnTableChange);
  el.anRunBtn?.addEventListener("click", runAnalysis);
  el.anEventBtn?.addEventListener("click", onAnEventCompare);
  // Analytics hover tooltips — event delegation on the whole analytics panel
  el.panelAnalytics?.addEventListener("mouseover", onAnChartHover);
  el.panelAnalytics?.addEventListener("mouseout",  onAnChartHoverOut);
  // Forecasting tab
  el.fcTableSelect?.addEventListener("change", onFcTableChange);
  el.fcPrepareBtn?.addEventListener("click", onFcPrepare);
  el.fcRunBtn?.addEventListener("click", onFcRun);
}

// ── Boot ──────────────────────────────────────────────────────────────────────

function init() {
  initElements();
  bindEvents();
  updateRangeVisual();
  switchTab("scraper");
}

if (document.readyState === "loading") {
  document.addEventListener("DOMContentLoaded", init);
} else {
  init();
}
