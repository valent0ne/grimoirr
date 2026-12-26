let currentFilter = "all";
let profilesCache = [];
let seriesAbortController = null;
const DEFAULT_PROFILE_IDS = new Set(["comics-collected-default", "manga-tankobon-default"]);

async function api(path, opts = {}) {
  const { signal, headers, ...rest } = opts;
  const resp = await fetch(path, {
    headers: { "Content-Type": "application/json", ...headers },
    signal,
    ...rest,
  });
  if (!resp.ok) {
    let message = `HTTP ${resp.status}`;
    try {
      const body = await resp.json();
      if (body && typeof body.detail === "string") {
        message = body.detail;
      } else if (body && Array.isArray(body.detail) && body.detail[0]?.msg) {
        message = body.detail[0].msg;
      }
    } catch {
      // keep fallback HTTP status message
    }
    throw new Error(message);
  }
  return resp.status === 204 ? null : resp.json();
}

function escapeHtml(text) {
  return String(text ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function formatBytes(bytes) {
  const value = Number(bytes) || 0;
  if (value >= 1e9) return `${(value / 1e9).toFixed(2)} GB`;
  if (value >= 1e6) return `${(value / 1e6).toFixed(1)} MB`;
  if (value >= 1e3) return `${(value / 1e3).toFixed(1)} KB`;
  return `${value} B`;
}

function formatDate(iso) {
  if (!iso) return "—";
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? String(iso) : d.toLocaleString();
}

function showToast(message, type = "info") {
  const container = document.getElementById("toast-container");
  const el = document.createElement("div");
  el.className = `toast toast-${type}`;
  el.textContent = message;
  container.appendChild(el);
  setTimeout(() => {
    el.remove();
  }, 4500);
}

function syncProfileOptionsForType() {
  const selectedType = document.getElementById("series-type").value;
  const sel = document.getElementById("series-profile");
  const filtered = profilesCache.filter((p) => p.media_type === selectedType);
  sel.innerHTML = filtered
    .map((p) => `<option value="${escapeHtml(p.id)}">${escapeHtml(p.name)}</option>`)
    .join("");
}

async function loadHealth() {
  const badge = document.getElementById("health-badge");
  try {
    const data = await api("/api/v1/health");
    badge.textContent = `v${data.version}`;
    badge.classList.remove("health-offline");
    badge.classList.add("health-online");
  } catch {
    badge.textContent = "Offline";
    badge.classList.remove("health-online");
    badge.classList.add("health-offline");
  }
}

async function loadSchedulerStatus() {
  const badge = document.getElementById("scheduler-badge");
  try {
    const data = await api("/api/v1/scheduler/status");
    const running = data.jobs.filter((j) => j.running).map((j) => j.name);
    if (!data.enabled) {
      badge.textContent = "Manual mode";
      badge.className = "badge";
    } else if (running.length) {
      badge.textContent = `Running: ${running.join(", ")}`;
      badge.className = "badge health-online";
    } else {
      badge.textContent = "Auto ON";
      badge.className = "badge health-online";
    }
  } catch {
    badge.textContent = "Unavailable";
    badge.className = "badge health-offline";
  }
}

function renderProfiles() {
  const container = document.getElementById("profiles-list");
  container.innerHTML = profilesCache
    .map((p) => {
      const isDefault = DEFAULT_PROFILE_IDS.has(p.id);
      return `
      <div class="card" data-profile-id="${escapeHtml(p.id)}">
        <h3>${escapeHtml(p.name)}</h3>
        <p class="muted">${escapeHtml(p.id)} · ${escapeHtml(p.media_type)}</p>
        <p>Singles: <strong>${p.allow_singles ? "Allowed" : "Rejected"}</strong></p>
        <p>Upgrade mode: <strong>${escapeHtml(p.upgrade_mode)}</strong></p>
        <p>Min seeders: <strong>${p.min_seeders}</strong> · Usenet: <strong>+${p.usenet_bonus}</strong> · Digital: <strong>+${p.digital_bonus}</strong></p>
        <div class="card-actions">
          <button type="button" class="btn small" data-profile-action="edit" data-id="${escapeHtml(p.id)}">Edit</button>
          ${isDefault ? "" : `<button type="button" class="btn small danger" data-profile-action="delete" data-id="${escapeHtml(p.id)}">Delete</button>`}
        </div>
        <form class="card-drawer hidden" data-profile-form="${escapeHtml(p.id)}">
          <div class="form-grid">
            <label>Name <input name="name" required value="${escapeHtml(p.name)}" /></label>
            <label>Upgrade Mode
              <select name="upgrade_mode">
                <option value="auto"${p.upgrade_mode === "auto" ? " selected" : ""}>auto</option>
                <option value="notify"${p.upgrade_mode === "notify" ? " selected" : ""}>notify</option>
                <option value="off"${p.upgrade_mode === "off" ? " selected" : ""}>off</option>
              </select>
            </label>
            <label>Min Seeders <input name="min_seeders" type="number" min="0" value="${p.min_seeders}" /></label>
            <label>Usenet Bonus <input name="usenet_bonus" type="number" value="${p.usenet_bonus}" /></label>
            <label>Digital Bonus <input name="digital_bonus" type="number" value="${p.digital_bonus}" /></label>
            <label class="checkbox-row"><input name="allow_singles" type="checkbox"${p.allow_singles ? " checked" : ""} /> Allow Singles</label>
          </div>
          <div class="form-actions">
            <button type="submit" class="btn small primary">Save</button>
            <button type="button" class="btn small" data-profile-action="cancel-edit" data-id="${escapeHtml(p.id)}">Cancel</button>
          </div>
        </form>
      </div>`;
    })
    .join("");
}

async function loadProfiles() {
  profilesCache = await api("/api/v1/profiles");
  syncProfileOptionsForType();
  const scoreSel = document.getElementById("score-profile");
  scoreSel.innerHTML = profilesCache
    .map((p) => `<option value="${escapeHtml(p.id)}">${escapeHtml(p.name)}</option>`)
    .join("");
  renderProfiles();
}

async function loadSeries() {
  if (seriesAbortController) seriesAbortController.abort();
  seriesAbortController = new AbortController();
  const qs = currentFilter === "all" ? "" : `?media_type=${encodeURIComponent(currentFilter)}`;
  const el = document.getElementById("series-list");
  try {
    const items = await api(`/api/v1/series${qs}`, { signal: seriesAbortController.signal });
    if (!items.length) {
      el.innerHTML = `<div class="card empty-state"><p class="muted">No series tracked yet. Click "+ Add Series" to start.</p></div>`;
      return;
    }
    el.innerHTML = items
      .map(
        (s) => `
        <div class="card" data-series-id="${s.id}">
          <h3>${escapeHtml(s.title)}</h3>
          <p class="muted">${escapeHtml(s.media_type)}${s.total_volumes ? ` · ${s.total_volumes} vols` : ""}${s.external_provider ? ` · ${escapeHtml(s.external_provider)}` : ""}</p>
          <p class="muted">Profile: ${escapeHtml(s.profile_id)}</p>
          <label class="inline-status">Status
            <select data-action="status" data-id="${s.id}">
              ${["wanted", "downloading", "complete", "manual_required"]
                .map(
                  (st) =>
                    `<option value="${st}"${s.status === st ? " selected" : ""}>${st}</option>`
                )
                .join("")}
            </select>
          </label>
          <div class="card-actions">
            <button type="button" class="btn small" data-action="volumes" data-id="${s.id}">Volumes</button>
            <button type="button" class="btn small" data-action="scan" data-id="${s.id}">Scan</button>
            <button type="button" class="btn small" data-action="search" data-id="${s.id}">Search</button>
            <button type="button" class="btn small danger" data-action="remove" data-id="${s.id}" data-title="${escapeHtml(s.title)}">Remove</button>
          </div>
          <div class="card-drawer hidden" id="drawer-${s.id}"></div>
        </div>`
      )
      .join("");
  } catch (err) {
    if (err.name === "AbortError") return;
    showToast(`Failed to load series: ${err.message}`, "error");
    el.innerHTML = `<div class="card empty-state"><p class="status-bad">Could not load series list.</p></div>`;
  }
}

async function loadVolumesDrawer(id, drawer) {
  const vols = await api(`/api/v1/series/${id}/volumes`);
  drawer.dataset.mode = "volumes";
  drawer.classList.remove("hidden");
  const closeBtn = `<div class="drawer-head"><span class="muted">Owned Volumes (${vols.length})</span><button type="button" class="btn small" data-action="close-drawer" data-id="${id}">Close</button></div>`;
  drawer.innerHTML = vols.length
    ? `${closeBtn}<div class="table-wrap"><table><thead><tr><th>Volume</th><th>Format</th><th>Score</th><th>Size</th></tr></thead><tbody>${vols
        .map(
          (v) =>
            `<tr><td title="${escapeHtml(v.filename)}">${escapeHtml(v.volume_label)}</td><td>${escapeHtml(v.archive_format)}</td><td>${v.score}</td><td>${formatBytes(v.size_bytes)}</td></tr>`
        )
        .join("")}</tbody></table></div>`
    : `${closeBtn}<p class="muted">No owned volumes recorded yet. Try "Scan".</p>`;
}

async function handleSeriesAction(btn) {
  const action = btn.dataset.action;
  const id = Number(btn.dataset.id);
  const drawer = document.getElementById(`drawer-${id}`);

  if (action === "close-drawer") {
    drawer.classList.add("hidden");
    return;
  }

  if (action === "remove") {
    const title = btn.dataset.title || `series #${id}`;
    if (!window.confirm(`Remove "${title}" from tracking?`)) return;
    btn.disabled = true;
    try {
      await api(`/api/v1/series/${id}`, { method: "DELETE" });
      showToast(`Removed "${title}".`, "success");
      await loadSeries();
    } catch (err) {
      showToast(`Remove failed: ${err.message}`, "error");
      btn.disabled = false;
    }
    return;
  }

  if (action === "volumes") {
    if (!drawer.classList.contains("hidden") && drawer.dataset.mode === "volumes") {
      drawer.classList.add("hidden");
      return;
    }
    btn.disabled = true;
    try {
      await loadVolumesDrawer(id, drawer);
    } catch (err) {
      showToast(`Failed to load volumes: ${err.message}`, "error");
    } finally {
      btn.disabled = false;
    }
    return;
  }

  if (action === "scan") {
    btn.disabled = true;
    try {
      const res = await api(`/api/v1/series/${id}/scan`, { method: "POST" });
      showToast(
        `Scan complete: ${res.scanned_files} found, ${res.added_files} added (${res.total_volumes_owned} total).`,
        "success"
      );
      if (!drawer.classList.contains("hidden") && drawer.dataset.mode === "volumes") {
        await loadVolumesDrawer(id, drawer);
      }
    } catch (err) {
      showToast(`Scan failed: ${err.message}`, "error");
    } finally {
      btn.disabled = false;
    }
    return;
  }

  if (action === "search") {
    btn.disabled = true;
    try {
      const results = await api(`/api/v1/series/${id}/search`, { method: "POST" });
      drawer.dataset.mode = "search";
      drawer.classList.remove("hidden");
      const closeBtn = `<div class="drawer-head"><span class="muted">Search Results (${Math.min(results.length, 10)} of ${results.length})</span><button type="button" class="btn small" data-action="close-drawer" data-id="${id}">Close</button></div>`;
      drawer.innerHTML = results.length
        ? `${closeBtn}<div class="table-wrap"><table><thead><tr><th>Score</th><th>Release</th><th>Action</th></tr></thead><tbody>${results
            .slice(0, 10)
            .map((r) => {
              const canGrab = r.accepted && r.candidate.guid && r.candidate.indexer_id != null;
              return `<tr>
                <td class="${r.accepted ? "status-ok" : "status-bad"}">${r.score}</td>
                <td>${escapeHtml(r.candidate.title)}</td>
                <td>${
                  canGrab
                    ? `<button type="button" class="btn small primary" data-action="grab" data-id="${id}" data-guid="${escapeHtml(r.candidate.guid)}" data-indexer-id="${r.candidate.indexer_id}" data-protocol="${escapeHtml(r.candidate.protocol)}" data-title="${escapeHtml(r.candidate.title)}">Grab</button>`
                    : `<span class="muted">${r.accepted ? "No guid" : "Rejected"}</span>`
                }</td>
              </tr>`;
            })
            .join("")}</tbody></table></div>`
        : `${closeBtn}<p class="muted">No releases returned by Prowlarr.</p>`;
    } catch (err) {
      showToast(`Search failed: ${err.message}`, "error");
    } finally {
      btn.disabled = false;
    }
    return;
  }

  if (action === "grab") {
    btn.disabled = true;
    try {
      await api(`/api/v1/series/${id}/grab`, {
        method: "POST",
        body: JSON.stringify({
          guid: btn.dataset.guid,
          indexer_id: Number(btn.dataset.indexerId),
          title: btn.dataset.title,
          protocol: btn.dataset.protocol || "usenet",
        }),
      });
      showToast(`Grabbed "${btn.dataset.title}".`, "success");
    } catch (err) {
      showToast(`Grab failed: ${err.message}`, "error");
      btn.disabled = false;
    }
  }
}

async function loadHistory() {
  const hEl = document.getElementById("history-list");
  const bEl = document.getElementById("blocklist-list");
  try {
    const [history, blocklist] = await Promise.all([
      api("/api/v1/history"),
      api("/api/v1/blocklist"),
    ]);
    hEl.innerHTML = history.length
      ? `<table><thead><tr><th>File</th><th>Score</th><th>Size</th><th>Imported</th></tr></thead><tbody>${history
          .map(
            (h) =>
              `<tr><td>${escapeHtml(h.filename)}</td><td>${h.score}</td><td>${formatBytes(h.size_bytes)}</td><td>${escapeHtml(formatDate(h.imported_at))}</td></tr>`
          )
          .join("")}</tbody></table>`
      : `<p class="muted">No imports recorded yet.</p>`;

    bEl.innerHTML = blocklist.length
      ? `<table><thead><tr><th>Release</th><th>Protocol</th><th>Reason</th><th>Created</th><th>Action</th></tr></thead><tbody>${blocklist
          .map(
            (b) =>
              `<tr><td>${escapeHtml(b.release_title)}</td><td>${escapeHtml(b.protocol)}</td><td>${escapeHtml(b.reason)}</td><td>${escapeHtml(formatDate(b.created_at))}</td><td><button type="button" class="btn small danger" data-action="unblock" data-id="${b.id}">Delete</button></td></tr>`
          )
          .join("")}</tbody></table>`
      : `<p class="muted">Blocklist is empty.</p>`;
  } catch (err) {
    showToast(`Failed to load history: ${err.message}`, "error");
  }
}

document.querySelectorAll(".tab").forEach((btn) => {
  btn.addEventListener("click", () => {
    document.querySelectorAll(".tab").forEach((b) => {
      b.classList.remove("active");
      b.setAttribute("aria-selected", "false");
    });
    document.querySelectorAll(".panel").forEach((p) => p.classList.remove("active"));
    btn.classList.add("active");
    btn.setAttribute("aria-selected", "true");
    document.getElementById(`tab-${btn.dataset.tab}`).classList.add("active");
    if (btn.dataset.tab === "history") loadHistory();
  });
});

document.querySelectorAll(".chip").forEach((chip) => {
  chip.addEventListener("click", () => {
    document.querySelectorAll(".chip").forEach((c) => {
      c.classList.remove("active");
      c.setAttribute("aria-pressed", "false");
    });
    chip.classList.add("active");
    chip.setAttribute("aria-pressed", "true");
    currentFilter = chip.dataset.filter;
    loadSeries();
  });
});

document.querySelectorAll("button[data-run-job]").forEach((btn) => {
  btn.addEventListener("click", async () => {
    const job = btn.dataset.runJob;
    btn.disabled = true;
    try {
      const res = await api(`/api/v1/scheduler/run/${encodeURIComponent(job)}`, {
        method: "POST",
      });
      showToast(`${job} sweep done: ${JSON.stringify(res)}`, "success");
      await Promise.allSettled([loadSchedulerStatus(), loadSeries()]);
    } catch (err) {
      showToast(`${job} sweep failed: ${err.message}`, "error");
    } finally {
      btn.disabled = false;
    }
  });
});

document.getElementById("series-type").addEventListener("change", () => {
  syncProfileOptionsForType();
  document.getElementById("series-ext-provider").value = "";
  document.getElementById("series-ext-id").value = "";
  document.getElementById("metadata-results").classList.add("hidden");
});

document.getElementById("series-list").addEventListener("click", (e) => {
  const btn = e.target.closest("button[data-action]");
  if (btn) handleSeriesAction(btn);
});

document.getElementById("series-list").addEventListener("change", async (e) => {
  const sel = e.target.closest("select[data-action='status']");
  if (!sel) return;
  const id = Number(sel.dataset.id);
  sel.disabled = true;
  try {
    await api(`/api/v1/series/${id}`, {
      method: "PATCH",
      body: JSON.stringify({ status: sel.value }),
    });
    showToast(`Updated status to ${sel.value}.`, "success");
  } catch (err) {
    showToast(`Status update failed: ${err.message}`, "error");
    await loadSeries();
  } finally {
    sel.disabled = false;
  }
});

document.getElementById("blocklist-list").addEventListener("click", async (e) => {
  const btn = e.target.closest("button[data-action='unblock']");
  if (!btn) return;
  const id = Number(btn.dataset.id);
  btn.disabled = true;
  try {
    await api(`/api/v1/blocklist/${id}`, { method: "DELETE" });
    showToast("Removed blocklist entry.", "success");
    await loadHistory();
  } catch (err) {
    showToast(`Failed to delete entry: ${err.message}`, "error");
    btn.disabled = false;
  }
});

document.getElementById("refresh-history-btn").addEventListener("click", loadHistory);

document.getElementById("sync-anilist-btn").addEventListener("click", async (e) => {
  const raw = window.prompt("Enter your numeric AniList user ID:");
  if (!raw) return;
  const userId = Number(raw.trim());
  if (!Number.isInteger(userId) || userId <= 0) {
    showToast("AniList user ID must be a positive integer.", "error");
    return;
  }
  const btn = e.currentTarget;
  btn.disabled = true;
  try {
    const res = await api("/api/v1/sync/anilist", {
      method: "POST",
      body: JSON.stringify({ user_id: userId }),
    });
    showToast(`AniList sync: ${res.added.length} added, ${res.existing.length} existing.`, "success");
    await loadSeries();
  } catch (err) {
    showToast(`AniList sync failed: ${err.message}`, "error");
  } finally {
    btn.disabled = false;
  }
});

const toggleAddBtn = document.getElementById("toggle-add-btn");
const addForm = document.getElementById("add-form");
const metadataResults = document.getElementById("metadata-results");

toggleAddBtn.addEventListener("click", () => {
  const hidden = addForm.classList.toggle("hidden");
  toggleAddBtn.setAttribute("aria-expanded", String(!hidden));
});
document.getElementById("cancel-add-btn").addEventListener("click", () => {
  addForm.classList.add("hidden");
  metadataResults.classList.add("hidden");
  document.getElementById("series-ext-provider").value = "";
  document.getElementById("series-ext-id").value = "";
  toggleAddBtn.setAttribute("aria-expanded", "false");
});

document.getElementById("metadata-search-btn").addEventListener("click", async (e) => {
  const query = document.getElementById("series-title").value.trim();
  const mediaType = document.getElementById("series-type").value;
  if (!query) {
    showToast("Type a title first to search metadata.", "error");
    return;
  }
  const btn = e.currentTarget;
  btn.disabled = true;
  try {
    const matches = await api(
      `/api/v1/metadata/search?query=${encodeURIComponent(query)}&media_type=${encodeURIComponent(mediaType)}`
    );
    metadataResults.classList.remove("hidden");
    metadataResults.innerHTML = matches.length
      ? matches
          .slice(0, 8)
          .map(
            (m) => `<button type="button" class="meta-match" data-title="${escapeHtml(m.title)}" data-provider="${escapeHtml(m.provider)}" data-ext-id="${escapeHtml(m.external_id)}" data-vols="${m.volume_count ?? ""}">
              <strong>${escapeHtml(m.title)}</strong>
              <span class="muted">${escapeHtml(m.provider)}${m.year ? ` · ${escapeHtml(m.year)}` : ""}${m.volume_count ? ` · ${escapeHtml(m.volume_count)} vols` : ""}</span>
            </button>`
          )
          .join("")
      : `<p class="muted">No metadata matches found.</p>`;
  } catch (err) {
    showToast(`Metadata lookup failed: ${err.message}`, "error");
  } finally {
    btn.disabled = false;
  }
});

metadataResults.addEventListener("click", (e) => {
  const match = e.target.closest("button.meta-match");
  if (!match) return;
  document.getElementById("series-title").value = match.dataset.title;
  document.getElementById("series-ext-provider").value = match.dataset.provider;
  document.getElementById("series-ext-id").value = match.dataset.extId;
  document.getElementById("series-vols").value = match.dataset.vols;
  metadataResults.classList.add("hidden");
  showToast(`Selected "${match.dataset.title}".`, "success");
});

addForm.addEventListener("submit", async (e) => {
  e.preventDefault();
  const title = document.getElementById("series-title").value.trim();
  const profileId = document.getElementById("series-profile").value;
  if (!title) {
    showToast("Series title cannot be blank.", "error");
    return;
  }
  if (!profileId) {
    showToast("No quality profile available.", "error");
    return;
  }
  const saveBtn = document.getElementById("save-series-btn");
  saveBtn.disabled = true;
  const volsVal = document.getElementById("series-vols").value;
  const extProvider = document.getElementById("series-ext-provider").value || null;
  const extId = document.getElementById("series-ext-id").value || null;
  try {
    await api("/api/v1/series", {
      method: "POST",
      body: JSON.stringify({
        title,
        media_type: document.getElementById("series-type").value,
        profile_id: profileId,
        external_provider: extProvider,
        external_id: extId,
        total_volumes: volsVal ? Number(volsVal) : null,
      }),
    });
    e.target.reset();
    document.getElementById("series-ext-provider").value = "";
    document.getElementById("series-ext-id").value = "";
    metadataResults.classList.add("hidden");
    syncProfileOptionsForType();
    addForm.classList.add("hidden");
    toggleAddBtn.setAttribute("aria-expanded", "false");
    showToast(`Added "${title}".`, "success");
    await loadSeries();
  } catch (err) {
    showToast(`Failed to add series: ${err.message}`, "error");
  } finally {
    saveBtn.disabled = false;
  }
});

// Profiles management
const toggleProfileBtn = document.getElementById("toggle-profile-btn");
const newProfileForm = document.getElementById("new-profile-form");
toggleProfileBtn.addEventListener("click", () => {
  const hidden = newProfileForm.classList.toggle("hidden");
  toggleProfileBtn.setAttribute("aria-expanded", String(!hidden));
});
document.getElementById("cancel-profile-btn").addEventListener("click", () => {
  newProfileForm.classList.add("hidden");
  toggleProfileBtn.setAttribute("aria-expanded", "false");
});

newProfileForm.addEventListener("submit", async (e) => {
  e.preventDefault();
  try {
    await api("/api/v1/profiles", {
      method: "POST",
      body: JSON.stringify({
        id: document.getElementById("np-id").value.trim(),
        name: document.getElementById("np-name").value.trim(),
        media_type: document.getElementById("np-type").value,
        upgrade_mode: document.getElementById("np-upgrade").value,
        min_seeders: Number(document.getElementById("np-seeders").value) || 0,
        usenet_bonus: Number(document.getElementById("np-usenet").value) || 0,
        digital_bonus: Number(document.getElementById("np-digital").value) || 0,
        allow_singles: document.getElementById("np-singles").checked,
      }),
    });
    e.target.reset();
    newProfileForm.classList.add("hidden");
    toggleProfileBtn.setAttribute("aria-expanded", "false");
    showToast("Created quality profile.", "success");
    await loadProfiles();
  } catch (err) {
    showToast(`Create profile failed: ${err.message}`, "error");
  }
});

document.getElementById("profiles-list").addEventListener("click", async (e) => {
  const btn = e.target.closest("button[data-profile-action]");
  if (!btn) return;
  const action = btn.dataset.profileAction;
  const pid = btn.dataset.id;
  const form = document.querySelector(`form[data-profile-form="${CSS.escape(pid)}"]`);
  if (action === "edit" && form) {
    form.classList.toggle("hidden");
    return;
  }
  if (action === "cancel-edit" && form) {
    form.classList.add("hidden");
    return;
  }
  if (action === "delete") {
    if (!window.confirm(`Delete profile "${pid}"?`)) return;
    btn.disabled = true;
    try {
      await api(`/api/v1/profiles/${encodeURIComponent(pid)}`, { method: "DELETE" });
      showToast(`Deleted profile "${pid}".`, "success");
      await loadProfiles();
    } catch (err) {
      showToast(`Delete failed: ${err.message}`, "error");
      btn.disabled = false;
    }
  }
});

document.getElementById("profiles-list").addEventListener("submit", async (e) => {
  const form = e.target.closest("form[data-profile-form]");
  if (!form) return;
  e.preventDefault();
  const pid = form.dataset.profileForm;
  try {
    await api(`/api/v1/profiles/${encodeURIComponent(pid)}`, {
      method: "PUT",
      body: JSON.stringify({
        name: form.elements.name.value.trim(),
        upgrade_mode: form.elements.upgrade_mode.value,
        min_seeders: Number(form.elements.min_seeders.value) || 0,
        usenet_bonus: Number(form.elements.usenet_bonus.value) || 0,
        digital_bonus: Number(form.elements.digital_bonus.value) || 0,
        allow_singles: form.elements.allow_singles.checked,
      }),
    });
    showToast(`Updated profile "${pid}".`, "success");
    await loadProfiles();
  } catch (err) {
    showToast(`Update failed: ${err.message}`, "error");
  }
});

document.getElementById("score-btn").addEventListener("click", async (e) => {
  const lines = document
    .getElementById("score-input")
    .value.split("\n")
    .map((l) => l.trim())
    .filter(Boolean);
  if (!lines.length) {
    showToast("Enter at least one candidate release title.", "error");
    return;
  }
  const scoreProfileId = document.getElementById("score-profile").value;
  if (!scoreProfileId) {
    showToast("No quality profile available.", "error");
    return;
  }
  const protocol = document.getElementById("score-protocol").value;
  const sizeMb = Math.max(0, Number(document.getElementById("score-size-mb").value) || 0);
  const seeders = Math.max(0, Number(document.getElementById("score-seeders").value) || 0);
  const btn = e.currentTarget;
  btn.disabled = true;
  try {
    const results = await api("/api/v1/scoring/preview", {
      method: "POST",
      body: JSON.stringify({
        profile_id: scoreProfileId,
        candidates: lines.map((title) => ({
          title,
          protocol,
          size_bytes: Math.round(sizeMb * 1e6),
          seeders: protocol === "torrent" ? seeders : null,
        })),
      }),
    });
    document.getElementById("score-results").innerHTML = `<div class="card table-wrap"><table>
      <thead><tr><th>Status</th><th>Score</th><th>Tier</th><th>Vols</th><th>Format</th><th>Title</th><th>Notes</th></tr></thead>
      <tbody>${results
        .map((r) => {
          const notes = [
            ...(r.matched_formats?.length ? [`CF: ${r.matched_formats.join(", ")}`] : []),
            ...r.rejection_reasons,
          ].join("; ");
          return `<tr>
          <td class="${r.accepted ? "status-ok" : "status-bad"}">${r.accepted ? "ACCEPT" : "REJECT"}</td>
          <td><strong>${r.score}</strong></td>
          <td>${escapeHtml(r.parsed.edition_tier)}</td>
          <td>${r.parsed.volumes?.length ? escapeHtml(r.parsed.volumes.join(", ")) : "—"}</td>
          <td>${escapeHtml(r.parsed.archive_format)}</td>
          <td>${escapeHtml(r.candidate.title)}</td>
          <td class="muted">${escapeHtml(notes)}</td>
        </tr>`;
        })
        .join("")}</tbody></table></div>`;
  } catch (err) {
    showToast(`Scoring preview failed: ${err.message}`, "error");
  } finally {
    btn.disabled = false;
  }
});

(async () => {
  const results = await Promise.allSettled([
    loadHealth(),
    loadSchedulerStatus(),
    loadProfiles(),
    loadSeries(),
  ]);
  const failed = results.filter((r) => r.status === "rejected");
  if (failed.length) {
    showToast(`Startup warning: ${failed[0].reason?.message || "API error"}`, "error");
  }
})();
