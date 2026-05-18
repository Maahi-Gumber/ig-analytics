const POLL_MS = 4000;
const DISPLAY_ROWS = 10;
const HANDLE_RE = /^[a-z0-9._]{1,30}$/;

const PROFILE_ERROR_HINT =
  "was not found, is private, or has no public posts";

const $ = (sel) => document.querySelector(sel);
const $$ = (sel) => document.querySelectorAll(sel);

const handleInput = $("#handle-input");
const maxPostsRange = $("#max-posts-range");
const maxPostsValue = $("#max-posts-value");
const searchBtn = $("#search-btn");
const statusEl = $("#status-message");
const postsBody = $("#posts-body");
const tableTitle = $("#table-title");
const tableMeta = $("#table-meta");

const datasetSelect = $("#dataset-select");
const dateSelect = $("#date-select");
const cleanBtn = $("#clean-btn");
const transformStatus = $("#transform-status");
const transformPostsBody = $("#transform-posts-body");
const transformTableTitle = $("#transform-table-title");
const transformTableMeta = $("#transform-table-meta");

let datasetsCache = [];

function setStatus(text, kind = "") {
  statusEl.textContent = text;
  statusEl.className = `status-message${kind ? ` ${kind}` : ""}`;
}

function setTransformStatus(text, kind = "") {
  transformStatus.textContent = text;
  transformStatus.className = `status-message${kind ? ` ${kind}` : ""}`;
}

function formatNum(n) {
  if (n == null) return "—";
  return Number(n).toLocaleString();
}

function formatDate(iso) {
  if (!iso) return "—";
  return new Date(iso).toLocaleDateString(undefined, {
    year: "numeric",
    month: "short",
    day: "numeric",
  });
}

function truncate(str, len = 120) {
  if (!str) return "—";
  return str.length <= len ? str : `${str.slice(0, len)}…`;
}

function normalizeHandle(raw) {
  return raw.trim().replace(/^@/, "").toLowerCase();
}

function getMaxPosts() {
  const n = parseInt(maxPostsRange.value, 10);
  return Number.isFinite(n) ? Math.min(500, Math.max(1, n)) : 50;
}

function updateRangeVisual() {
  const min = parseInt(maxPostsRange.min, 10);
  const max = parseInt(maxPostsRange.max, 10);
  const val = getMaxPosts();
  const pct = ((val - min) / (max - min)) * 100;
  maxPostsRange.style.setProperty("--range-pct", `${pct}%`);
  maxPostsValue.textContent = String(val);
}

async function api(path, options = {}) {
  const res = await fetch(path, {
    headers: { Accept: "application/json", ...options.headers },
    ...options,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    const msg = data.detail || data.error || res.statusText;
    throw new Error(typeof msg === "string" ? msg : JSON.stringify(msg));
  }
  return data;
}

function escapeHtml(s) {
  const d = document.createElement("div");
  d.textContent = s;
  return d.innerHTML;
}

function postsTableHtml(posts, emptyMessage) {
  if (!posts.length) {
    return `
      <tr class="empty-row">
        <td colspan="7">${escapeHtml(emptyMessage)}</td>
      </tr>
    `;
  }
  return posts
    .map((p) => {
      const type = (p.content_type || "post").toLowerCase();
      const badgeClass = ["reel", "video"].includes(type) ? type : "";
      return `
        <tr>
          <td><span class="type-badge ${badgeClass}">${escapeHtml(type)}</span></td>
          <td class="caption-cell">${escapeHtml(truncate(p.caption))}</td>
          <td class="num">${formatNum(p.likes_count)}</td>
          <td class="num">${formatNum(p.comments_count)}</td>
          <td class="num">${formatNum(p.views_count)}</td>
          <td>${formatDate(p.posted_at)}</td>
          <td>
            ${
              p.permalink
                ? `<a class="link-btn" href="${escapeHtml(p.permalink)}" target="_blank" rel="noopener">Open</a>`
                : "—"
            }
          </td>
        </tr>
      `;
    })
    .join("");
}

function renderPosts(posts, handle, scrapedCount) {
  tableTitle.textContent = handle ? `Posts · @${handle}` : "Latest posts";
  tableMeta.textContent = posts.length
    ? `Top ${posts.length} of ${scrapedCount} scraped`
    : scrapedCount
      ? `0 of ${scrapedCount} shown`
      : "0 rows";
  postsBody.innerHTML = postsTableHtml(
    posts,
    "No posts found for this scrape.",
  );
}

function renderTransformPreview(posts, dataset) {
  if (!dataset) {
    transformTableTitle.textContent = "Dataset preview";
    transformTableMeta.textContent = "";
    transformPostsBody.innerHTML = postsTableHtml(
      [],
      "Select a dataset to preview posts.",
    );
    return;
  }
  transformTableTitle.textContent = `@${dataset.handle}`;
  transformTableMeta.textContent = `${dataset.posts_count} posts · ${dataset.table_name}`;
  transformPostsBody.innerHTML = postsTableHtml(posts, "No posts in this dataset.");
}

async function pollRun(runId) {
  while (true) {
    const run = await api(`/runs/${runId}`);
    if (run.status === "complete") {
      if (run.posts_count === 0) {
        const h = run.params?.handle || "this account";
        throw new Error(`@${h} ${PROFILE_ERROR_HINT}.`);
      }
      return run;
    }
    if (run.status === "failed") {
      throw new Error(run.error_message || "Scrape failed");
    }
    setStatus(`Scraping @${run.params?.handle || "…"}… (${run.status})`, "loading");
    await new Promise((r) => setTimeout(r, POLL_MS));
  }
}

async function fetchTopPosts(runId, limit) {
  const page = await api(
    `/runs/${runId}/posts?page=1&page_size=${Math.min(limit, DISPLAY_ROWS)}`,
  );
  return page.items;
}

async function onSearch() {
  const handle = normalizeHandle(handleInput.value);
  const maxPosts = getMaxPosts();

  if (!handle) {
    setStatus("Enter an Instagram username.", "error");
    return;
  }

  if (!HANDLE_RE.test(handle)) {
    setStatus(
      "Invalid username. Use 1–30 characters: letters, numbers, periods, and underscores only.",
      "error",
    );
    return;
  }

  searchBtn.disabled = true;
  setStatus(`Starting scrape for @${handle} (${maxPosts} posts)…`, "loading");

  try {
    const run = await api("/runs", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        platform: "instagram",
        handle,
        max_posts: maxPosts,
      }),
    });

    setStatus(
      `Scraping @${handle} — ${maxPosts} posts (run #${run.id})…`,
      "loading",
    );
    const finished = await pollRun(run.id);
    const posts = await fetchTopPosts(run.id, maxPosts);

    if (!posts.length) {
      throw new Error(`@${handle} ${PROFILE_ERROR_HINT}.`);
    }

    renderPosts(posts, handle, finished.posts_count);
    setStatus(
      `Done — ${finished.posts_count} posts saved to table posts_${handle.replace(/[^a-z0-9]/g, "_")}.`,
      "success",
    );
    await loadDatasets();
  } catch (err) {
    setStatus(err.message || "Something went wrong.", "error");
  } finally {
    searchBtn.disabled = false;
  }
}

function switchTab(tabId) {
  $$(".page-tab").forEach((btn) => {
    const active = btn.dataset.tab === tabId;
    btn.classList.toggle("active", active);
    btn.setAttribute("aria-selected", active ? "true" : "false");
  });
  $$(".tab-panel").forEach((panel) => {
    const active = panel.id === `panel-${tabId}`;
    panel.classList.toggle("active", active);
    panel.hidden = !active;
  });
  if (tabId === "transform") {
    loadDatasets();
  }
}

function getSelectedDataset() {
  const handle = datasetSelect.value;
  return datasetsCache.find((d) => d.handle === handle) || null;
}

async function loadDatasets() {
  datasetSelect.disabled = true;
  dateSelect.disabled = true;
  cleanBtn.disabled = true;
  try {
    datasetsCache = await api("/datasets");
    datasetSelect.innerHTML = "";
    if (!datasetsCache.length) {
      datasetSelect.innerHTML =
        '<option value="">No datasets yet — scrape a profile first</option>';
      renderTransformPreview([], null);
      return;
    }
    datasetSelect.innerHTML = '<option value="">Choose a dataset…</option>';
    for (const d of datasetsCache) {
      const opt = document.createElement("option");
      opt.value = d.handle;
      opt.textContent = `@${d.handle} (${d.posts_count} posts · ${d.table_name})`;
      datasetSelect.appendChild(opt);
    }
    datasetSelect.disabled = false;
  } catch (err) {
    datasetSelect.innerHTML = `<option value="">Failed to load datasets</option>`;
    setTransformStatus(err.message, "error");
  }
}

async function onDatasetChange() {
  const dataset = getSelectedDataset();
  dateSelect.innerHTML = '<option value="">Loading dates…</option>';
  dateSelect.disabled = true;
  cleanBtn.disabled = true;

  if (!dataset) {
    dateSelect.innerHTML = '<option value="">Select a dataset first</option>';
    renderTransformPreview([], null);
    return;
  }

  try {
    const dates = await api(`/datasets/${encodeURIComponent(dataset.handle)}/dates`);
    dateSelect.innerHTML = "";
    if (!dates.length) {
      dateSelect.innerHTML = '<option value="">No dated posts in dataset</option>';
      renderTransformPreview([], dataset);
      return;
    }
    dateSelect.innerHTML = '<option value="">Choose a date…</option>';
    for (const d of dates) {
      const opt = document.createElement("option");
      opt.value = d;
      opt.textContent = d;
      dateSelect.appendChild(opt);
    }
    dateSelect.disabled = false;

    if (dataset.latest_run_id) {
      const page = await api(
        `/runs/${dataset.latest_run_id}/posts?page=1&page_size=${DISPLAY_ROWS}`,
      );
      renderTransformPreview(page.items, dataset);
    }
  } catch (err) {
    setTransformStatus(err.message, "error");
  }
}

function onDateChange() {
  cleanBtn.disabled = !dateSelect.value || !datasetSelect.value;
}

async function onCleanNulls() {
  const dataset = getSelectedDataset();
  const date = dateSelect.value;
  if (!dataset || !date) return;

  cleanBtn.disabled = true;
  setTransformStatus(`Removing null rows for ${date}…`, "loading");

  try {
    const result = await api(
      `/datasets/${encodeURIComponent(dataset.handle)}/clean-nulls`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ date }),
      },
    );
    setTransformStatus(
      `Removed ${result.rows_removed} row(s) with nulls. ${result.rows_remaining} row(s) remain for ${date}.`,
      "success",
    );
    await loadDatasets();
    datasetSelect.value = dataset.handle;
    await onDatasetChange();
    dateSelect.value = date;
  } catch (err) {
    setTransformStatus(err.message || "Clean failed.", "error");
  } finally {
    cleanBtn.disabled = !dateSelect.value;
  }
}

$$(".page-tab").forEach((btn) => {
  btn.addEventListener("click", () => switchTab(btn.dataset.tab));
});

maxPostsRange.addEventListener("input", updateRangeVisual);
searchBtn.addEventListener("click", onSearch);
handleInput.addEventListener("keydown", (e) => {
  if (e.key === "Enter") onSearch();
});

datasetSelect.addEventListener("change", onDatasetChange);
dateSelect.addEventListener("change", onDateChange);
cleanBtn.addEventListener("click", onCleanNulls);

updateRangeVisual();
