let currentFilter = "all";
let profilesCache = [];

async function api(path, opts = {}) {
  const resp = await fetch(path, {
    headers: { "Content-Type": "application/json" },
    ...opts,
  });
  if (!resp.ok) {
    throw new Error(`HTTP ${resp.status}`);
  }
  return resp.status === 204 ? null : resp.json();
}

function escapeHtml(text) {
  const div = document.createElement("div");
  div.textContent = text ?? "";
  return div.innerHTML;
}

async function loadHealth() {
  const data = await api("/api/v1/health");
  document.getElementById("version-badge").textContent = `v${data.version}`;
}

async function loadProfiles() {
  profilesCache = await api("/api/v1/profiles");
  const selectIds = ["series-profile", "score-profile"];
  for (const id of selectIds) {
    const sel = document.getElementById(id);
    sel.innerHTML = profilesCache
      .map((p) => `<option value="${escapeHtml(p.id)}">${escapeHtml(p.name)}</option>`)
      .join("");
  }
  document.getElementById("profiles-list").innerHTML = profilesCache
    .map(
      (p) => `
      <div class="card">
        <h3>${escapeHtml(p.name)}</h3>
        <p class="muted">${escapeHtml(p.id)} · ${escapeHtml(p.media_type)}</p>
        <p>Singles: <strong>${p.allow_singles ? "Allowed" : "Rejected"}</strong></p>
        <p>Upgrade mode: <strong>${escapeHtml(p.upgrade_mode)}</strong></p>
        <p>Min seeders: <strong>${p.min_seeders}</strong> · Usenet bonus: <strong>+${p.usenet_bonus}</strong></p>
      </div>`
    )
    .join("");
}

async function loadSeries() {
  const qs = currentFilter === "all" ? "" : `?media_type=${encodeURIComponent(currentFilter)}`;
  const items = await api(`/api/v1/series${qs}`);
  const el = document.getElementById("series-list");
  if (!items.length) {
    el.innerHTML = `<div class="card"><p class="muted">No series tracked yet. Click "+ Add Series" to start.</p></div>`;
    return;
  }
  el.innerHTML = items
    .map(
      (s) => `
      <div class="card">
        <h3>${escapeHtml(s.title)}</h3>
        <p class="muted">${escapeHtml(s.media_type)} · ${escapeHtml(s.status)}${s.total_volumes ? ` · ${s.total_volumes} vols` : ""}</p>
        <p class="muted">Profile: ${escapeHtml(s.profile_id)}</p>
        <button class="btn danger" onclick="removeSeries(${s.id})">Remove</button>
      </div>`
    )
    .join("");
}

window.removeSeries = async (id) => {
  await api(`/api/v1/series/${id}`, { method: "DELETE" });
  await loadSeries();
};

async function loadHistory() {
  const [history, blocklist] = await Promise.all([
    api("/api/v1/history"),
    api("/api/v1/blocklist"),
  ]);
  const hEl = document.getElementById("history-list");
  hEl.innerHTML = history.length
    ? `<table><thead><tr><th>File</th><th>Score</th><th>Size</th></tr></thead><tbody>${history
        .map(
          (h) =>
            `<tr><td>${escapeHtml(h.filename)}</td><td>${h.score}</td><td>${(h.size_bytes / 1e6).toFixed(1)} MB</td></tr>`
        )
        .join("")}</tbody></table>`
    : `<p class="muted">No imports recorded yet.</p>`;

  const bEl = document.getElementById("blocklist-list");
  bEl.innerHTML = blocklist.length
    ? `<table><thead><tr><th>Release</th><th>Protocol</th><th>Reason</th></tr></thead><tbody>${blocklist
        .map(
          (b) =>
            `<tr><td>${escapeHtml(b.release_title)}</td><td>${escapeHtml(b.protocol)}</td><td>${escapeHtml(b.reason)}</td></tr>`
        )
        .join("")}</tbody></table>`
    : `<p class="muted">Blocklist is empty.</p>`;
}

document.querySelectorAll(".tab").forEach((btn) => {
  btn.addEventListener("click", () => {
    document.querySelectorAll(".tab").forEach((b) => b.classList.remove("active"));
    document.querySelectorAll(".panel").forEach((p) => p.classList.remove("active"));
    btn.classList.add("active");
    document.getElementById(`tab-${btn.dataset.tab}`).classList.add("active");
    if (btn.dataset.tab === "history") loadHistory();
  });
});

document.querySelectorAll(".chip").forEach((chip) => {
  chip.addEventListener("click", () => {
    document.querySelectorAll(".chip").forEach((c) => c.classList.remove("active"));
    chip.classList.add("active");
    currentFilter = chip.dataset.filter;
    loadSeries();
  });
});

document.getElementById("toggle-add-btn").addEventListener("click", () => {
  document.getElementById("add-form").classList.toggle("hidden");
});
document.getElementById("cancel-add-btn").addEventListener("click", () => {
  document.getElementById("add-form").classList.add("hidden");
});

document.getElementById("add-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const volsVal = document.getElementById("series-vols").value;
  await api("/api/v1/series", {
    method: "POST",
    body: JSON.stringify({
      title: document.getElementById("series-title").value.trim(),
      media_type: document.getElementById("series-type").value,
      profile_id: document.getElementById("series-profile").value,
      total_volumes: volsVal ? Number(volsVal) : null,
    }),
  });
  e.target.reset();
  e.target.classList.add("hidden");
  await loadSeries();
});

document.getElementById("score-btn").addEventListener("click", async () => {
  const lines = document
    .getElementById("score-input")
    .value.split("\n")
    .map((l) => l.trim())
    .filter(Boolean);
  if (!lines.length) return;
  const results = await api("/api/v1/scoring/preview", {
    method: "POST",
    body: JSON.stringify({
      profile_id: document.getElementById("score-profile").value,
      candidates: lines.map((title) => ({
        title,
        protocol: "usenet",
        size_bytes: 50000000,
      })),
    }),
  });
  document.getElementById("score-results").innerHTML = `<div class="card"><table>
    <thead><tr><th>Status</th><th>Score</th><th>Tier</th><th>Format</th><th>Title</th><th>Notes</th></tr></thead>
    <tbody>${results
      .map(
        (r) => `<tr>
        <td class="${r.accepted ? "status-ok" : "status-bad"}">${r.accepted ? "ACCEPT" : "REJECT"}</td>
        <td><strong>${r.score}</strong></td>
        <td>${escapeHtml(r.parsed.edition_tier)}</td>
        <td>${escapeHtml(r.parsed.archive_format)}</td>
        <td>${escapeHtml(r.candidate.title)}</td>
        <td class="muted">${escapeHtml(r.rejection_reasons.join("; "))}</td>
      </tr>`
      )
      .join("")}</tbody></table></div>`;
});

Promise.all([loadHealth(), loadProfiles(), loadSeries()]);
