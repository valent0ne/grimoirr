let currentFilter = "all";
let currentStatusFilter = "all";
let currentSearchText = "";
let profilesCache = [];
let seriesCache = [];
let discoveredCache = [];
let seriesAbortController = null;
let downloadsAbortController = null;
let settingsModalRequestId = 0;
let activeTab = "library";
let currentDetailSeriesId = null;
let addSearchType = "manga";
let addSearchResults = [];
let historyPage = 1;
let historyPageSize = 25;
let blocklistPage = 1;
let blocklistPageSize = 25;
let activeSettingsSection = null;
let settingsPrevFocus = null;
let activeDetailFilesTab = "volumes";
let currentDetailData = null;
const selectedVolumeNumbers = new Set();
const selectedSingleIds = new Set();
const selectedUnnumberedIds = new Set();
const DEFAULT_PROFILE_IDS = new Set(["comics-collected-default", "manga-tankobon-default"]);
const ICONS = {
  scan: `<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polyline points="23 4 23 10 17 10"/><path d="M20.49 15a9 9 0 1 1-2.12-9.36L23 10"/></svg>`,
  search: `<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="11" cy="11" r="8"/><line x1="21" y1="21" x2="16.65" y2="16.65"/></svg>`,
  manualSearch: `<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M20 21v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v2"/><circle cx="12" cy="7" r="4"/></svg>`,
  edit: `<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 20h9"/><path d="M16.5 3.5a2.121 2.121 0 0 1 3 3L7 19l-4 1 1-4L16.5 3.5z"/></svg>`,
  rename: `<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M5 4h1a3 3 0 0 1 3 3 3 3 0 0 1 3-3h1"/><path d="M13 20h-1a3 3 0 0 1-3-3 3 3 0 0 1-3 3H5"/><path d="M5 16H4a2 2 0 0 1-2-2v-4a2 2 0 0 1 2-2h1"/><path d="M13 8h7a2 2 0 0 1 2 2v4a2 2 0 0 1-2 2h-7"/><path d="M9 7v10"/></svg>`,
  remove: `<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polyline points="3 6 5 6 21 6"/><path d="M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/><path d="M10 11v6"/><path d="M14 11v6"/><path d="M9 6V4a1 1 0 0 1 1-1h4a1 1 0 0 1 1 1v2"/></svg>`,
  bookmarkOn: `<svg viewBox="0 0 24 24" width="14" height="14" fill="currentColor" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M19 21l-7-5-7 5V5a2 2 0 0 1 2-2h10a2 2 0 0 1 2 2z"/></svg>`,
  bookmarkOff: `<svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M19 21l-7-5-7 5V5a2 2 0 0 1 2-2h10a2 2 0 0 1 2 2z"/></svg>`,
  metadata: `<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="10"/><line x1="12" y1="16" x2="12" y2="12"/><line x1="12" y1="8" x2="12.01" y2="8"/></svg>`,
  spinner: `<svg class="spin" viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M21 12a9 9 0 1 1-6.219-8.56"/></svg>`,
  back: `<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polyline points="15 18 9 12 15 6"/></svg>`,
  plus: `<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><line x1="12" y1="5" x2="12" y2="19"/><line x1="5" y1="12" x2="19" y2="12"/></svg>`,
  check: `<svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polyline points="20 6 9 17 4 12"/></svg>`,
  download: `<svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="7 10 12 15 17 10"/><line x1="12" y1="15" x2="12" y2="3"/></svg>`,
  play: `<svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polygon points="5 3 19 12 5 21 5 3"/></svg>`,
  external: `<svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"/><polyline points="15 3 21 3 21 9"/><line x1="10" y1="14" x2="21" y2="3"/></svg>`,
  convertPdf: `<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/><path d="M9 15l2 2 4-4"/></svg>`,
  more: `<svg viewBox="0 0 24 24" width="16" height="16" fill="currentColor" aria-hidden="true"><circle cx="12" cy="5" r="1.75"/><circle cx="12" cy="12" r="1.75"/><circle cx="12" cy="19" r="1.75"/></svg>`,
};

const INTEGRATION_META = {
  prowlarr: {
    label: "Prowlarr",
    desc: "Indexer proxy",
    icon: `<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><circle cx="11" cy="11" r="7"/><line x1="21" y1="21" x2="16.65" y2="16.65"/></svg>`,
  },
  sabnzbd: {
    label: "SABnzbd",
    desc: "Usenet client",
    icon: `<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="7 10 12 15 17 10"/><line x1="12" y1="15" x2="12" y2="3"/></svg>`,
  },
  transmission: {
    label: "Transmission",
    desc: "Torrent client",
    icon: `<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><circle cx="18" cy="5" r="3"/><circle cx="6" cy="12" r="3"/><circle cx="18" cy="19" r="3"/><line x1="8.59" y1="13.51" x2="15.42" y2="17.49"/><line x1="15.41" y1="6.51" x2="8.59" y2="10.49"/></svg>`,
  },
  komga: {
    label: "Komga",
    desc: "Comics & manga reader",
    icon: `<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><path d="M2 3h6a4 4 0 0 1 4 4v14a3 3 0 0 0-3-3H2z"/><path d="M22 3h-6a4 4 0 0 0-4 4v14a3 3 0 0 1 3-3h7z"/></svg>`,
  },
  anilist: {
    label: "AniList",
    desc: "Manga metadata & TBR",
    icon: `<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><polygon points="12 2 15.09 8.26 22 9.27 17 14.14 18.18 21.02 12 17.77 5.82 21.02 7 14.14 2 9.27 8.91 8.26 12 2"/></svg>`,
  },
  comicvine: {
    label: "ComicVine",
    desc: "Comics metadata",
    icon: `<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><polygon points="12 2 2 7 12 12 22 7 12 2"/><polyline points="2 17 12 22 22 17"/><polyline points="2 12 12 17 22 12"/></svg>`,
  },
  telegram: {
    label: "Telegram",
    desc: "Alert notifications",
    icon: `<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><line x1="22" y1="2" x2="11" y2="13"/><polygon points="22 2 15 22 11 13 2 9 22 2"/></svg>`,
  },
};
const PATH_LABELS = {
  db_path: "Database",
  comics_root: "Comics Root",
  manga_root: "Manga Root",
  sabnzbd_download_dir: "SABnzbd Downloads",
  transmission_download_dir: "Transmission Downloads",
};
const JOB_LABELS = {
  import: "Import Sweep",
  watchdog: "Watchdog",
  search: "Search Wanted",
};
const PROTOCOL_LABELS = {
  usenet: "Usenet",
  torrent: "Torrent",
  ddl: "DDL",
};
const UPGRADE_LABELS = {
  auto: "Auto",
  notify: "Notify",
  off: "Off",
};
const TIER_LABELS = {
  single_issue: "Single Issue",
  volume: "Volume",
  deluxe: "Deluxe",
  omnibus: "Omnibus",
  unknown: "Unknown",
};
const PROVIDER_LABELS = {
  anilist: "AniList",
  comicvine: "ComicVine",
};

function labelMediaType(v) {
  return v === "comics" ? "Comics" : v === "manga" ? "Manga" : String(v || "");
}
function labelProvider(v) {
  return PROVIDER_LABELS[v] || String(v || "");
}
function getExternalProviderUrl(provider, externalId) {
  const id = String(externalId ?? "").trim();
  if (!/^\d+$/.test(id)) return null;
  if (provider === "anilist") {
    return `https://anilist.co/manga/${id}`;
  }
  if (provider === "comicvine") {
    return `https://comicvine.gamespot.com/volume/4050-${id}/`;
  }
  return null;
}
function renderProviderBadge(provider, externalId) {
  if (!provider) return "";
  const label = labelProvider(provider);
  const url = getExternalProviderUrl(provider, externalId);
  if (!url) {
    return `<span class="badge">${escapeHtml(label)}</span>`;
  }
  return `<a class="badge badge-link" href="${escapeHtml(url)}" target="_blank" rel="noopener noreferrer" title="Open on ${escapeHtml(label)}" aria-label="Open on ${escapeHtml(label)}"><span>${escapeHtml(label)}</span>${ICONS.external}</a>`;
}
function labelTier(v) {
  return TIER_LABELS[v] || String(v || "");
}
function labelFormat(v) {
  return v && v !== "unknown" ? String(v).toUpperCase() : "Unknown";
}
function labelProtocol(v) {
  return PROTOCOL_LABELS[v] || String(v || "");
}
function labelUpgrade(v) {
  return UPGRADE_LABELS[v] || String(v || "");
}
function labelJob(v) {
  return JOB_LABELS[v] || String(v || "");
}

async function withButtonSpinner(btn, fn) {
  if (!btn) return fn();
  const original = btn.innerHTML;
  const svg = btn.querySelector("svg");
  if (svg) {
    svg.outerHTML = ICONS.spinner;
  } else {
    btn.innerHTML = `${ICONS.spinner}<span>${escapeHtml(btn.textContent.trim())}</span>`;
  }
  btn.disabled = true;
  try {
    return await fn();
  } finally {
    if (btn.isConnected) {
      btn.innerHTML = original;
      btn.disabled = false;
    }
  }
}


function isSeriesMonitored(status) {
  return status === "wanted" || status === "downloading";
}

function renderLiveBadge(status) {
  if (status === "downloading") {
    return `<span class="live-pill live-pill-downloading">Downloading</span>`;
  }
  if (status === "manual_required") {
    return `<span class="live-pill live-pill-manual_required">Manual Action</span>`;
  }
  return "";
}

function wireCoverImages(root) {
  root.querySelectorAll("img.cover-img").forEach((img) => {
    const handleError = () => {
      const fb = img.dataset.fallbackCover;
      if (fb && img.src !== fb) {
        img.dataset.fallbackCover = "";
        img.src = fb;
        return;
      }
      img.classList.add("cover-missing");
    };
    img.addEventListener("error", handleError);
    img.addEventListener("load", () => {
      img.classList.add("cover-loaded");
    });
    if (img.complete) {
      if (img.naturalWidth > 0) {
        img.classList.add("cover-loaded");
      } else {
        handleError();
      }
    }
  });
  root.querySelectorAll("img.detail-backdrop-img").forEach((img) => {
    const handleError = () => {
      const fb = img.dataset.fallbackCover;
      if (fb && img.src !== fb) {
        img.dataset.fallbackCover = "";
        img.src = fb;
        return;
      }
      img.remove();
    };
    img.addEventListener("error", handleError);
    if (img.complete && img.naturalWidth === 0) handleError();
  });
}

function getInitials(title) {
  const words = String(title || "?").trim().split(/\s+/).filter(Boolean);
  return (words.length >= 2 ? words[0][0] + words[1][0] : words[0].slice(0, 2)).toUpperCase();
}

async function api(path, opts = {}) {
  const { signal, headers, ...rest } = opts;
  const resp = await fetch(path, {
    headers: { "Content-Type": "application/json", "X-Requested-With": "fetch", ...headers },
    signal,
    ...rest,
  });
  if (resp.status === 401) {
    window.location.href = "/login";
    throw new Error("Authentication required.");
  }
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

function isSafeHttpUrl(raw) {
  try {
    const parsed = new URL(String(raw ?? ""));
    return parsed.protocol === "http:" || parsed.protocol === "https:";
  } catch {
    return false;
  }
}

function storageGet(key) {
  try {
    return localStorage.getItem(key);
  } catch {
    return null;
  }
}

function storageSet(key, value) {
  try {
    localStorage.setItem(key, value);
  } catch {
    // Ignore storage quota/privacy errors
  }
}

let komgaLinkAbortController = null;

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

function formatRate(bps) {
  const value = Number(bps);
  if (!Number.isFinite(value) || value <= 0) return "—";
  if (value >= 1e9) return `${(value / 1e9).toFixed(2)} GB/s`;
  if (value >= 1e6) return `${(value / 1e6).toFixed(1)} MB/s`;
  if (value >= 1e3) return `${(value / 1e3).toFixed(0)} KB/s`;
  return `${Math.round(value)} B/s`;
}

async function apiWithHeaders(path, opts = {}) {
  const { signal, headers, ...rest } = opts;
  const resp = await fetch(path, {
    headers: { "Content-Type": "application/json", "X-Requested-With": "fetch", ...headers },
    signal,
    ...rest,
  });
  if (resp.status === 401) {
    window.location.href = "/login";
    throw new Error("Authentication required.");
  }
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
  const data = resp.status === 204 ? null : await resp.json();
  return { data, headers: resp.headers };
}

function formatDate(iso) {
  if (!iso) return "—";
  let raw = String(iso).trim();
  if (/^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}/.test(raw)) {
    raw = raw.replace(" ", "T");
  }
  if (/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?$/.test(raw)) {
    raw += "Z";
  }
  const d = new Date(raw);
  return Number.isNaN(d.getTime()) ? String(iso) : d.toLocaleString();
}

function summarizeJobResult(job, res) {
  if (!res) return "—";
  if (res.status === "already_running") return "Already running";
  if (res.status === "prowlarr_unconfigured") return "Prowlarr unconfigured";
  const errs = Array.isArray(res.errors) && res.errors.length ? ` · ${res.errors.length} error(s)` : "";
  if (job === "import") {
    return `Imported ${res.imported ?? 0}, skipped ${res.skipped ?? 0}, scanned ${res.scanned_libraries ?? 0} lib(s)${errs}`;
  }
  if (job === "watchdog") {
    return `Blocklisted ${(res.blocklisted_nzbs || []).length}, removed ${(res.removed_torrents || []).length}${errs}`;
  }
  if (job === "search") {
    return `Searched ${res.searched ?? 0}, grabbed ${(res.grabbed || []).length}${errs}`;
  }
  return "Done";
}

function showConfirmModal({ title = "Confirm action", message = "", confirmText = "Confirm", danger = false, checkboxLabel = "", returnFocusEl = null } = {}) {
  const dialog = document.getElementById("confirm-modal");
  if (!dialog || typeof dialog.showModal !== "function") {
    const confirmed = window.confirm(message || title);
    return Promise.resolve(checkboxLabel ? { confirmed, checked: false } : confirmed);
  }
  if (dialog.open) return Promise.resolve(checkboxLabel ? { confirmed: false, checked: false } : false);
  const titleEl = document.getElementById("confirm-modal-title");
  const msgEl = document.getElementById("confirm-modal-message");
  const checkWrap = document.getElementById("confirm-modal-check-wrap");
  const checkEl = document.getElementById("confirm-modal-check");
  const checkLabelEl = document.getElementById("confirm-modal-check-label");
  const okBtn = document.getElementById("confirm-modal-ok");
  const cancelBtn = document.getElementById("confirm-modal-cancel");
  const closeBtn = document.getElementById("confirm-modal-close");

  titleEl.textContent = title;
  msgEl.textContent = message;
  okBtn.textContent = confirmText;
  okBtn.classList.toggle("danger", danger);
  okBtn.classList.toggle("primary", !danger);
  if (checkWrap && checkEl && checkLabelEl) {
    checkEl.checked = false;
    if (checkboxLabel) {
      checkLabelEl.textContent = checkboxLabel;
      checkWrap.classList.remove("hidden");
    } else {
      checkLabelEl.textContent = "";
      checkWrap.classList.add("hidden");
    }
  }

  return new Promise((resolve) => {
    const prevFocus = returnFocusEl || document.activeElement;
    let settled = false;
    const finish = (value) => {
      if (settled) return;
      settled = true;
      const checked = Boolean(checkEl && checkEl.checked);
      okBtn.removeEventListener("click", onOk);
      cancelBtn.removeEventListener("click", onCancel);
      closeBtn?.removeEventListener("click", onCancel);
      dialog.removeEventListener("cancel", onDialogCancel);
      dialog.removeEventListener("click", onBackdropClick);
      if (dialog.open) dialog.close();
      if (prevFocus && typeof prevFocus.focus === "function" && prevFocus.isConnected) {
        prevFocus.focus();
      }
      resolve(checkboxLabel ? { confirmed: value, checked: value && checked } : value);
    };
    const onOk = () => finish(true);
    const onCancel = () => finish(false);
    const onDialogCancel = (ev) => {
      ev.preventDefault();
      finish(false);
    };
    const onBackdropClick = (ev) => {
      if (ev.target === dialog) finish(false);
    };
    okBtn.addEventListener("click", onOk);
    cancelBtn.addEventListener("click", onCancel);
    closeBtn?.addEventListener("click", onCancel);
    dialog.addEventListener("cancel", onDialogCancel);
    dialog.addEventListener("click", onBackdropClick);
    dialog.showModal();
    cancelBtn.focus();
  });
}

const TOAST_ICONS = {
  success: `<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><polyline points="9 12 11.2 14.2 15.5 9.8"/></svg>`,
  error: `<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><line x1="12" y1="8" x2="12" y2="12"/><line x1="12" y1="16" x2="12.01" y2="16"/></svg>`,
  warning: `<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M10.29 3.86L1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z"/><line x1="12" y1="9" x2="12" y2="13"/><line x1="12" y1="17" x2="12.01" y2="17"/></svg>`,
  info: `<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><line x1="12" y1="16" x2="12" y2="12"/><line x1="12" y1="8" x2="12.01" y2="8"/></svg>`,
};

function showToast(message, type = "info") {
  const container = document.getElementById("toast-container");
  if (!container) return;
  const safeType = Object.hasOwn(TOAST_ICONS, type) ? type : "info";
  const duration = safeType === "error" ? 6500 : 4500;

  const activeToasts = () =>
    Array.from(container.children).filter((n) => !n.classList.contains("toast-leaving"));
  while (activeToasts().length >= 4) {
    const oldest = activeToasts()[0];
    if (oldest && typeof oldest._toastCancel === "function") oldest._toastCancel();
    oldest?.remove();
  }

  const el = document.createElement("div");
  el.className = `toast toast-${safeType}`;
  el.style.setProperty("--toast-duration", `${duration}ms`);
  el.setAttribute("role", safeType === "error" ? "alert" : "status");

  const iconEl = document.createElement("span");
  iconEl.className = "toast-icon";
  iconEl.setAttribute("aria-hidden", "true");
  iconEl.innerHTML = TOAST_ICONS[safeType];

  const bodyEl = document.createElement("span");
  bodyEl.className = "toast-body";
  bodyEl.textContent = String(message ?? "");

  const closeBtn = document.createElement("button");
  closeBtn.type = "button";
  closeBtn.className = "toast-close";
  closeBtn.setAttribute("aria-label", "Dismiss notification");
  closeBtn.innerHTML = `<svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><line x1="18" y1="6" x2="6" y2="18"/><line x1="6" y1="6" x2="18" y2="18"/></svg>`;

  const progressEl = document.createElement("span");
  progressEl.className = "toast-progress";
  progressEl.setAttribute("aria-hidden", "true");

  el.append(iconEl, bodyEl, closeBtn, progressEl);
  container.appendChild(el);

  let dismissed = false;
  let remaining = duration;
  let startedAt = Date.now();
  let timer = null;
  let hovered = false;
  let focused = false;

  const dismiss = () => {
    if (dismissed) return;
    dismissed = true;
    clearTimeout(timer);
    timer = null;
    el.classList.add("toast-leaving");
    setTimeout(() => el.remove(), 180);
  };
  el._toastCancel = () => {
    dismissed = true;
    clearTimeout(timer);
    timer = null;
  };

  const pauseTimer = () => {
    if (dismissed) return;
    if (timer !== null) {
      clearTimeout(timer);
      timer = null;
      remaining = Math.max(0, remaining - (Date.now() - startedAt));
    }
    el.classList.add("toast-paused");
  };

  const startTimer = () => {
    if (dismissed || hovered || focused) return;
    clearTimeout(timer);
    startedAt = Date.now();
    timer = setTimeout(dismiss, Math.max(0, remaining));
    el.classList.remove("toast-paused");
  };

  el.addEventListener("mouseenter", () => {
    hovered = true;
    pauseTimer();
  });
  el.addEventListener("mouseleave", () => {
    hovered = false;
    startTimer();
  });
  el.addEventListener("focusin", () => {
    focused = true;
    pauseTimer();
  });
  el.addEventListener("focusout", (e) => {
    if (!el.contains(e.relatedTarget)) {
      focused = false;
      startTimer();
    }
  });

  closeBtn.addEventListener("click", dismiss);
  startTimer();
}

function syncProfileOptionsForType() {
  document.getElementById("discover-comics-profile").innerHTML = profilesCache
    .filter((p) => p.media_type === "comics")
    .map((p) => `<option value="${escapeHtml(p.id)}">${escapeHtml(p.name)}</option>`)
    .join("");
  document.getElementById("discover-manga-profile").innerHTML = profilesCache
    .filter((p) => p.media_type === "manga")
    .map((p) => `<option value="${escapeHtml(p.id)}">${escapeHtml(p.name)}</option>`)
    .join("");
  const manualTypeEl = document.getElementById("manual-series-type");
  const manualProfEl = document.getElementById("manual-series-profile");
  if (manualTypeEl && manualProfEl) {
    const t = manualTypeEl.value;
    manualProfEl.innerHTML = profilesCache
      .filter((p) => p.media_type === t)
      .map((p) => `<option value="${escapeHtml(p.id)}">${escapeHtml(p.name)}</option>`)
      .join("");
  }
}

async function loadHealth() {
  const badge = document.getElementById("health-badge");
  try {
    const data = await api("/api/v1/health");
    badge.textContent = `v${data.version}`;
    badge.className = "badge health-online";
  } catch {
    badge.textContent = "Offline";
    badge.className = "badge health-offline";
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
    return data;
  } catch {
    badge.textContent = "Unavailable";
    badge.className = "badge health-offline";
    return null;
  }
}

async function loadSystemStatusSections({ refreshPaths = false } = {}) {
  const jobsEl = document.getElementById("scheduler-jobs-list");
  const intEl = document.getElementById("integrations-list");
  const pathsEl = document.getElementById("paths-list");
  try {
    const qs = refreshPaths ? "?refresh_paths=true" : "";
    const statusData = await api(`/api/v1/system/status${qs}`);

    // Scheduler jobs
    const autoRemoveToggle = document.getElementById("auto-remove-torrents-toggle");
    if (autoRemoveToggle) {
      autoRemoveToggle.checked = Boolean(statusData.scheduler.remove_completed_torrents);
    }
    const jobs = statusData.scheduler.jobs || [];
    jobsEl.innerHTML = `<table><thead><tr><th>Job</th><th>Schedule</th><th>Interval</th><th>State</th><th>Last Run</th><th>Last Result</th><th>Action</th></tr></thead><tbody>${jobs
      .map((j) => {
        const isEnabled = j.enabled !== false;
        return `<tr>
        <td><strong>${escapeHtml(labelJob(j.name))}</strong></td>
        <td><button type="button" class="btn small ${isEnabled ? "job-toggle-on" : "job-toggle-off"}" data-toggle-job="${escapeHtml(j.name)}" data-enabled="${isEnabled ? "true" : "false"}" aria-pressed="${isEnabled ? "true" : "false"}">${isEnabled ? "Enabled" : "Paused"}</button></td>
        <td>${Math.round(j.interval_seconds / 60)}m</td>
        <td>${j.running ? "Running" : "Idle"}</td>
        <td>${escapeHtml(formatDate(j.last_run))}</td>
        <td class="${j.last_error ? "status-bad" : "muted"}">${escapeHtml(j.last_error || summarizeJobResult(j.name, j.last_result))}</td>
        <td><button type="button" class="btn small secondary" data-run-job="${escapeHtml(j.name)}"${j.running ? " disabled" : ""}>${ICONS.play}<span>Run Now</span></button></td>
      </tr>`;
      })
      .join("")}</tbody></table>`;

    // Integrations (clickable per-item modal cards)
    intEl.innerHTML = Object.entries(statusData.integrations)
      .map(([name, ok]) => {
        const meta = Object.hasOwn(INTEGRATION_META, name)
          ? INTEGRATION_META[name]
          : {
              label: name,
              desc: "Integration",
              icon: ICONS.edit,
            };
        const stateClass = ok ? "is-active" : "is-inactive";
        const stateLabel = ok ? "Active" : "Not configured";
        return `<button type="button" class="integration-card ${stateClass}" data-edit-setting="${escapeHtml(name)}" aria-label="Edit ${escapeHtml(meta.label)} settings (${stateLabel})">
          <span class="integration-icon" aria-hidden="true">${meta.icon}</span>
          <span class="integration-info">
            <span class="integration-name">${escapeHtml(meta.label)}</span>
            <span class="integration-desc">${escapeHtml(meta.desc)}</span>
          </span>
          <span class="integration-meta">
            <span class="integration-status"><span class="integration-dot" aria-hidden="true"></span>${stateLabel}</span>
            <span class="integration-edit" aria-hidden="true">${ICONS.edit}</span>
          </span>
        </button>`;
      })
      .join("");

    // Paths
    pathsEl.innerHTML = `<table><thead><tr><th>Setting</th><th>Path</th><th>Exists</th></tr></thead><tbody>${statusData.paths
      .map(
        (p) =>
          `<tr><td>${escapeHtml(PATH_LABELS[p.name] || p.name)}</td><td><code>${escapeHtml(p.path)}</code></td><td class="${p.exists ? "status-ok" : "status-bad"}">${p.exists ? "Yes" : "No"}</td></tr>`
      )
      .join("")}</tbody></table>`;

    // File Naming summary
    await loadNamingSummary();
  } catch (err) {
    showToast(`Failed to load system status: ${err.message}`, "error");
  }
}

const DEFAULT_VOLUME_FORMAT = "{Series Title} - {Volume}{ Edition}{ (Year)}{ (Digital)}";
const DEFAULT_SINGLE_FORMAT = "{Series Title} - {Issue}{ (Year)}{ (Digital)}";
const COLON_REPLACEMENT_LABELS = {
  smart: 'Smart (": " → " - ")',
  dash: 'Dash ("-")',
  space_dash: 'Space Dash (" - ")',
  delete: "Delete",
};

let namingPreviewTimer = null;
let namingActiveInput = null;
let namingTokensCache = [];
let pendingRenameSeriesId = null;

async function loadNamingSummary() {
  const summaryEl = document.getElementById("naming-summary");
  if (!summaryEl) return;
  try {
    const cfg = await api("/api/v1/system/config");
    const enabled = cfg.rename_enabled !== false;
    const convertPdfToggle = document.getElementById("convert-pdf-toggle");
    if (convertPdfToggle) {
      convertPdfToggle.checked = Boolean(cfg.convert_pdf_to_cbz);
    }
    summaryEl.innerHTML = `<table><tbody>
      <tr><td><strong>Status</strong></td><td><span class="badge ${enabled ? "health-online" : "health-offline"}">${enabled ? "Enabled" : "Disabled"}</span></td></tr>
      <tr><td><strong>Volume Format</strong></td><td><code>${escapeHtml(cfg.rename_volume_format || DEFAULT_VOLUME_FORMAT)}</code></td></tr>
      <tr><td><strong>Single Issue / Chapter</strong></td><td><code>${escapeHtml(cfg.rename_single_format || DEFAULT_SINGLE_FORMAT)}</code></td></tr>
      <tr><td><strong>Colon Replacement</strong></td><td>${escapeHtml(COLON_REPLACEMENT_LABELS[cfg.rename_colon_replacement] || cfg.rename_colon_replacement || "Smart")}</td></tr>
    </tbody></table>`;
  } catch (err) {
    summaryEl.innerHTML = `<p class="status-bad">Failed to load naming config: ${escapeHtml(err.message)}</p>`;
  }
}

async function loadDownloadsSection() {
  if (downloadsAbortController) downloadsAbortController.abort();
  downloadsAbortController = new AbortController();
  const dlEl = document.getElementById("downloads-list");
  if (!dlEl.innerHTML.trim()) {
    dlEl.innerHTML = `<p class="muted">Loading downloads…</p>`;
  }
  try {
    const showAll = Boolean(document.getElementById("downloads-show-all")?.checked);
    const downloads = await api(`/api/v1/downloads?show_all=${showAll ? "true" : "false"}`, {
      signal: downloadsAbortController.signal,
    });
    const dlRows = downloads.items || [];
    const dlErr = (downloads.errors || []).length
      ? `<p class="status-bad">${escapeHtml(downloads.errors.join(" | "))}</p>`
      : "";
    dlEl.innerHTML =
      dlErr +
      (dlRows.length
        ? `<table class="downloads-table"><thead><tr><th>Name</th><th>Client</th><th>Status</th><th>Progress</th><th>Size</th><th>Speed / Peers</th><th>Action</th></tr></thead><tbody>${dlRows
            .map((d) => {
              const pct = Math.min(100, Math.max(0, Number(d.progress_pct) || 0));
              const rateStr = formatRate(d.rate_bps);
              const peerStr = d.peers != null ? `${d.peers}p` : "";
              const bad = ["failed", "aborted"].includes(d.status.toLowerCase());
              const clientLabel = d.client === "sabnzbd" ? "SABnzbd" : d.client === "transmission" ? "Transmission" : d.client;
              return `<tr>
                <td class="dl-name-cell" title="${escapeHtml(d.name)}"><strong>${escapeHtml(d.name)}</strong></td>
                <td class="dl-client-cell"><span class="badge">${escapeHtml(clientLabel)}</span></td>
                <td class="dl-status-cell${bad ? " status-bad" : ""}">${escapeHtml(d.status)}${d.fail_message ? `<div class="muted">${escapeHtml(d.fail_message)}</div>` : ""}</td>
                <td class="dl-progress-cell"><span class="progress-cell"><span class="progress-track"><span class="progress-fill" style="width:${pct}%"></span></span><span class="dl-pct">${Math.round(pct)}%</span></span></td>
                <td class="dl-size-cell">${escapeHtml(d.size)}</td>
                <td class="dl-speed-cell">${escapeHtml([rateStr, peerStr].filter(Boolean).join(" · "))}</td>
                <td class="dl-action-cell"><button type="button" class="btn small icon-btn danger" data-dl-client="${escapeHtml(d.client)}" data-dl-id="${escapeHtml(d.id)}" data-dl-history="${d.is_history ? "true" : "false"}" data-dl-name="${escapeHtml(d.name)}" data-dl-progress="${pct}" title="Delete download" aria-label="Delete ${escapeHtml(d.name)}">${ICONS.remove}</button></td>
              </tr>`;
            })
            .join("")}</tbody></table>`
        : `<p class="muted">${showAll ? "No active or failed downloads." : "No active or failed Grimoirr downloads."}</p>`);
  } catch (err) {
    if (err.name === "AbortError") return;
    dlEl.innerHTML = `<p class="status-bad">Could not load downloads: ${escapeHtml(err.message)}</p>`;
  }
}

function renderProfiles() {
  const container = document.getElementById("profiles-list");
  container.innerHTML = profilesCache
    .map((p) => {
      const isDefault = DEFAULT_PROFILE_IDS.has(p.id);
      const cfCount = (p.custom_formats || []).length;
      const minMb = Math.round((Number(p.min_size_bytes) || 0) / 1e6);
      const singlesPolicy = p.singles_policy || (p.allow_singles ? "manual" : "off");
      return `
      <div class="card" data-profile-id="${escapeHtml(p.id)}">
        <h3>${escapeHtml(p.name)}</h3>
        <p class="muted">${escapeHtml(p.id)} · <span class="nowrap">${escapeHtml(labelMediaType(p.media_type))}</span> · lang: ${escapeHtml(p.preferred_language)} · <span class="nowrap">min: ${minMb} MB</span></p>
        <p><span class="nowrap">Singles: <strong>${escapeHtml(labelSinglesPolicy(singlesPolicy))}</strong></span> · <span class="nowrap">Upgrades: <strong>${escapeHtml(labelUpgrade(p.upgrade_mode))}</strong></span></p>
        <p><span class="nowrap">Seeders: <strong>${Number(p.min_seeders) || 0}</strong></span> · <span class="nowrap">Usenet: <strong>+${Number(p.usenet_bonus) || 0}</strong></span> · <span class="nowrap">Digital: <strong>+${Number(p.digital_bonus) || 0}</strong></span> · <span class="nowrap">Custom rules: <strong>${cfCount}</strong></span></p>
        <div class="card-actions">
          <button type="button" class="btn small" data-profile-action="edit" data-id="${escapeHtml(p.id)}">${ICONS.edit}<span>Edit</span></button>
          ${isDefault ? "" : `<button type="button" class="btn small danger" data-profile-action="delete" data-id="${escapeHtml(p.id)}">${ICONS.remove}<span>Delete</span></button>`}
        </div>
      </div>`;
    })
    .join("");
}

async function loadProfiles() {
  profilesCache = await api("/api/v1/profiles");
  syncProfileOptionsForType();
  document.getElementById("score-profile").innerHTML = profilesCache
    .map((p) => `<option value="${escapeHtml(p.id)}">${escapeHtml(p.name)}</option>`)
    .join("");
  renderProfiles();
  if (seriesCache.length) renderSeriesList();
}

function updateMediaFilterCounts() {
  const total = seriesCache.length;
  const comics = seriesCache.filter((s) => s.media_type === "comics").length;
  const manga = seriesCache.filter((s) => s.media_type === "manga").length;
  const labels = {
    all: total > 0 ? `All (${total})` : "All",
    comics: total > 0 ? `Comics (${comics})` : "Comics",
    manga: total > 0 ? `Manga (${manga})` : "Manga",
  };
  document.querySelectorAll("#library-list-view .chip[data-filter]").forEach((chip) => {
    const key = chip.dataset.filter;
    if (key in labels) chip.textContent = labels[key];
  });
}

function renderSeriesList() {
  updateMediaFilterCounts();
  const el = document.getElementById("series-list");
  const q = currentSearchText.trim().toLowerCase();
  const filtered = seriesCache.filter((s) => {
    if (currentFilter !== "all" && s.media_type !== currentFilter) {
      return false;
    }
    if (currentStatusFilter === "wanted") {
      if (!isSeriesMonitored(s.status)) return false;
    } else if (currentStatusFilter !== "all" && s.status !== currentStatusFilter) {
      return false;
    }
    if (q && !s.title.toLowerCase().includes(q) && !s.folder_name.toLowerCase().includes(q)) {
      return false;
    }
    return true;
  });
  if (!filtered.length) {
    el.innerHTML = `<div class="card empty-state"><p class="muted">${seriesCache.length ? "No series match current filters." : "No series tracked yet. Click \"Import Library\" or \"Add Series\" to start."}</p></div>`;
    return;
  }
  el.innerHTML = filtered
    .map((s) => {
      const volText = s.total_volumes
        ? `${s.owned_volumes} / ${s.total_volumes} vols`
        : `${s.owned_volumes} owned`;
      const compatibleProfiles = profilesCache.filter((p) => p.media_type === s.media_type);
      const safeFallback =
        s.cover_url && s.cover_url.startsWith("https://") ? s.cover_url : "";
      const monitored = isSeriesMonitored(s.status);
      return `
      <div class="card series-card" data-series-id="${s.id}" data-media-type="${escapeHtml(s.media_type)}">
        <div class="series-top">
          <div class="cover-box cover-box-btn" data-action="open-detail" data-id="${s.id}" role="button" tabindex="0" aria-label="Open ${escapeHtml(s.title)} details" data-initials="${escapeHtml(getInitials(s.title))}">
            <img class="cover-img" src="/api/v1/series/${s.id}/cover" alt="${escapeHtml(s.title)} cover" loading="lazy" data-fallback-cover="${escapeHtml(safeFallback)}" />
            <span class="cover-fallback" aria-hidden="true">${escapeHtml(getInitials(s.title))}</span>
          </div>
          <div class="series-meta">
            <div class="card-title-row">
              <h3><button type="button" class="series-title-btn" data-action="open-detail" data-id="${s.id}" title="${escapeHtml(s.title)}">${escapeHtml(s.title)}</button></h3>
              <span class="badge">${escapeHtml(volText)}</span>
            </div>
            <div class="series-sub">
              <span class="media-pill media-pill-${escapeHtml(s.media_type)}">${escapeHtml(labelMediaType(s.media_type))}</span>
              ${s.external_provider ? `<span class="muted series-provider">${escapeHtml(labelProvider(s.external_provider))}</span>` : ""}
            </div>
            <div class="series-status-row">
              <button type="button" class="monitor-toggle${monitored ? " is-monitored" : ""}" data-action="toggle-monitor" data-id="${s.id}" data-status="${escapeHtml(s.status)}" aria-pressed="${monitored ? "true" : "false"}" title="${monitored ? "Monitored: click to unmonitor" : "Unmonitored: click to monitor"}">
                ${monitored ? ICONS.bookmarkOn : ICONS.bookmarkOff}
                <span>${monitored ? "Monitored" : "Unmonitored"}</span>
              </button>
              ${renderLiveBadge(s.status)}
            </div>
          </div>
        </div>
        <div class="icon-actions" role="group" aria-label="Actions for ${escapeHtml(s.title)}">
          <button type="button" class="btn icon-btn" data-action="search" data-id="${s.id}" title="Search releases" aria-label="Search releases">${ICONS.search}</button>
          <button type="button" class="btn icon-btn" data-action="scan" data-id="${s.id}" title="Scan folder" aria-label="Scan folder">${ICONS.scan}</button>
          <button type="button" class="btn icon-btn" data-action="edit" data-id="${s.id}" title="Edit series" aria-label="Edit series">${ICONS.edit}</button>
          <button type="button" class="btn icon-btn danger" data-action="remove" data-id="${s.id}" data-title="${escapeHtml(s.title)}" data-folder="${escapeHtml(s.folder_name || "")}" title="Remove series" aria-label="Remove series">${ICONS.remove}</button>
        </div>
      </div>`;
    })
    .join("");
  wireCoverImages(el);
}

async function loadSeries() {
  if (seriesAbortController) seriesAbortController.abort();
  seriesAbortController = new AbortController();
  const el = document.getElementById("series-list");
  try {
    seriesCache = await api("/api/v1/series", { signal: seriesAbortController.signal });
    renderSeriesList();
  } catch (err) {
    if (err.name === "AbortError") return;
    showToast(`Failed to load series: ${err.message}`, "error");
    el.innerHTML = `<div class="card empty-state"><p class="status-bad">Could not load series list.</p></div>`;
  }
}

let searchModalState = {
  seriesId: null,
  results: [],
  headingLabel: "Results",
  prevFocus: null,
  requestId: 0,
  abortController: null,
  grabbedKeys: new Set(),
  dirty: false,
};

function closeSearchModal() {
  searchModalState.requestId += 1;
  if (searchModalState.abortController) {
    searchModalState.abortController.abort();
    searchModalState.abortController = null;
  }
  const shouldRefresh = searchModalState.dirty;
  const refreshSid = searchModalState.seriesId;
  searchModalState.dirty = false;
  const dialog = document.getElementById("search-modal");
  if (!dialog) return;
  if (dialog.open) dialog.close();
  const prev = searchModalState.prevFocus;
  searchModalState.prevFocus = null;
  if (prev && typeof prev.focus === "function" && prev.isConnected) {
    prev.focus();
  }
  if (shouldRefresh) {
    void (async () => {
      await loadSeries();
      if (currentDetailSeriesId === refreshSid) {
        await openSeriesDetail(refreshSid, { updateHash: false, preserveScroll: true });
      }
    })();
  }
}

function openSearchModal(title, loadingText, triggerBtn = null) {
  if (searchModalState.abortController) {
    searchModalState.abortController.abort();
  }
  searchModalState.requestId += 1;
  searchModalState.grabbedKeys = new Set();
  searchModalState.dirty = false;
  const controller = new AbortController();
  searchModalState.abortController = controller;
  const requestId = searchModalState.requestId;
  const dialog = document.getElementById("search-modal");
  const titleEl = document.getElementById("search-modal-title");
  const contentEl = document.getElementById("search-modal-content");
  const showAllBtn = document.getElementById("search-modal-show-all");
  if (!dialog || !titleEl || !contentEl) return { requestId, signal: controller.signal };
  searchModalState.prevFocus = triggerBtn || document.activeElement;
  titleEl.textContent = title;
  if (showAllBtn) showAllBtn.classList.add("hidden");
  contentEl.innerHTML = `<div class="loading-row">${ICONS.spinner}<span>${escapeHtml(loadingText)}</span></div>`;
  if (!dialog.open && typeof dialog.showModal === "function") {
    dialog.showModal();
  }
  return { requestId, signal: controller.signal };
}

function renderSearchModalResults(seriesId, results, headingLabel = "Results", showAll = false) {
  const titleEl = document.getElementById("search-modal-title");
  const contentEl = document.getElementById("search-modal-content");
  const showAllBtn = document.getElementById("search-modal-show-all");
  if (!titleEl || !contentEl) return;
  searchModalState.seriesId = seriesId;
  searchModalState.results = results;
  searchModalState.headingLabel = headingLabel;
  const visible = showAll ? results : results.slice(0, 12);
  titleEl.textContent = `${headingLabel} (${visible.length} of ${results.length})`;
  if (showAllBtn) {
    showAllBtn.classList.toggle("hidden", !(results.length > 12 && !showAll));
  }
  contentEl.innerHTML = visible.length
    ? `<div class="table-wrap"><table class="search-results-table"><thead><tr><th>Score</th><th>Tier/Fmt</th><th>Proto</th><th>Size</th><th>Seed</th><th>Release</th><th>Action</th></tr></thead><tbody>${visible
        .map((r) => {
          const canGrab = Boolean(r.candidate.guid && r.candidate.indexer_id != null);
          const grabKey = `${r.candidate.indexer_id}:${r.candidate.guid}`;
          const isGrabbed = searchModalState.grabbedKeys.has(grabKey);
          const hasSeeders = r.candidate.seeders != null;
          const seedLabel = Number(r.candidate.seeders) === 1 ? "seed" : "seeds";
          const safeScore = escapeHtml(r.score);
          const safeSeeders = escapeHtml(r.candidate.seeders);
          const safeSeriesId = escapeHtml(seriesId);
          const safeIndexerId = escapeHtml(r.candidate.indexer_id);
          const notes = r.rejection_reasons?.length ? `<div class="status-bad">${escapeHtml(r.rejection_reasons.join("; "))}</div>` : "";
          return `<tr>
            <td class="sr-score-cell ${r.accepted ? "status-ok" : "status-bad"}" aria-label="Score: ${safeScore}, ${r.accepted ? "accepted" : "rejected"}">${safeScore}</td>
            <td class="sr-tier-cell">${escapeHtml(labelTier(r.parsed.edition_tier))} / ${escapeHtml(labelFormat(r.parsed.archive_format))}</td>
            <td class="sr-proto-cell">${escapeHtml(labelProtocol(r.candidate.protocol))}</td>
            <td class="sr-size-cell">${formatBytes(r.candidate.size_bytes)}</td>
            <td class="sr-seed-cell"${hasSeeders ? ` data-seed-label="${seedLabel}"` : ' data-empty="true"'}>${hasSeeders ? safeSeeders : "—"}</td>
            <td class="sr-release-cell">${escapeHtml(r.candidate.title)}${notes}</td>
            <td class="sr-action-cell">${
              !canGrab
                ? `<span class="muted">No guid</span>`
                : isGrabbed
                  ? `<button type="button" class="btn small icon-btn status-ok" disabled title="Grabbed" aria-label="Grabbed">${ICONS.check}</button>`
                  : `<button type="button" class="btn small icon-btn${r.accepted ? " secondary" : ""}" data-modal-action="grab" data-id="${safeSeriesId}" data-guid="${escapeHtml(r.candidate.guid)}" data-indexer-id="${safeIndexerId}" data-protocol="${escapeHtml(r.candidate.protocol)}" data-title="${escapeHtml(r.candidate.title)}" title="${r.accepted ? "Grab release" : "Override rejection and grab anyway"}" aria-label="${r.accepted ? "Grab" : "Override and grab"} ${escapeHtml(r.candidate.title)}">${ICONS.download}</button>`
            }</td>
          </tr>`;
        })
        .join("")}</tbody></table></div>`
    : `<p class="muted">No releases returned by Prowlarr.</p>`;
}

const searchModalEl = document.getElementById("search-modal");
if (searchModalEl) {
  document.getElementById("search-modal-close")?.addEventListener("click", closeSearchModal);
  document.getElementById("search-modal-show-all")?.addEventListener("click", () => {
    renderSearchModalResults(
      searchModalState.seriesId,
      searchModalState.results,
      searchModalState.headingLabel,
      true
    );
  });
  searchModalEl.addEventListener("cancel", (ev) => {
    ev.preventDefault();
    closeSearchModal();
  });
  searchModalEl.addEventListener("click", async (ev) => {
    if (ev.target === searchModalEl) {
      closeSearchModal();
      return;
    }
    const grabBtn = ev.target.closest('button[data-modal-action="grab"]');
    if (!grabBtn) return;
    const sid = Number(grabBtn.dataset.id);
    const grabKey = `${grabBtn.dataset.indexerId}:${grabBtn.dataset.guid}`;
    let grabbed = false;
    await withButtonSpinner(grabBtn, async () => {
      try {
        await api(`/api/v1/series/${sid}/grab`, {
          method: "POST",
          body: JSON.stringify({
            guid: grabBtn.dataset.guid,
            indexer_id: Number(grabBtn.dataset.indexerId),
            title: grabBtn.dataset.title,
            protocol: grabBtn.dataset.protocol || "usenet",
          }),
        });
        grabbed = true;
        searchModalState.grabbedKeys.add(grabKey);
        searchModalState.dirty = true;
        showToast(`Grabbed "${grabBtn.dataset.title}" — marked downloading.`, "success");
      } catch (err) {
        showToast(`Grab failed: ${err.message}`, "error");
      }
    });
    if (grabbed && grabBtn.isConnected) {
      grabBtn.disabled = true;
      grabBtn.classList.remove("secondary");
      grabBtn.classList.add("status-ok");
      grabBtn.title = "Grabbed";
      grabBtn.setAttribute("aria-label", "Grabbed");
      grabBtn.innerHTML = ICONS.check;
    }
  });
}


const PUB_STATUS_LABELS = {
  FINISHED: "Finished",
  RELEASING: "Ongoing",
  NOT_YET_RELEASED: "Upcoming",
  CANCELLED: "Cancelled",
  HIATUS: "Hiatus",
};

function formatReleaseSpan(s) {
  if (!s.start_year && !s.end_year) return "";
  if (s.start_year && s.end_year && s.start_year !== s.end_year) {
    return `${s.start_year} – ${s.end_year}`;
  }
  if (s.start_year && s.publication_status === "RELEASING") {
    return `${s.start_year} – Present`;
  }
  return String(s.start_year || s.end_year);
}

function formatPubStatus(raw) {
  if (!raw) return "";
  return PUB_STATUS_LABELS[raw] || raw.replace(/_/g, " ").toLowerCase().replace(/\b\w/g, (c) => c.toUpperCase());
}

function renderVolumeFileRow(seriesId, f) {
  return `<div class="vol-file-item">
    <div class="vol-file-meta">
      <div>${escapeHtml(f.filename)}</div>
      <div class="vol-file-sub">${escapeHtml(labelTier(f.edition_tier))} · ${escapeHtml(labelFormat(f.archive_format))} · score ${f.score} · ${formatBytes(f.size_bytes)}</div>
    </div>
    <button type="button" class="btn small danger vol-delete-btn" data-detail-action="delete-volume" data-series-id="${seriesId}" data-volume-id="${f.id}" data-filename="${escapeHtml(f.filename)}" title="Delete file from disk and database" aria-label="Delete ${escapeHtml(f.filename)}">${ICONS.remove}</button>
  </div>`;
}

const SINGLES_POLICY_LABELS = {
  off: "Volumes Only",
  manual: "Manual Only",
  auto: "Auto (Volume-First)",
};
function labelSinglesPolicy(policy) {
  return SINGLES_POLICY_LABELS[policy] || "Volumes Only";
}

function syncSelectAllStates(detail) {
  if (!detail) return;
  const vols = detail.volumes || [];
  const singles = detail.singles || [];
  const unnum = detail.unnumbered_files || [];
  const setTriState = (id, total, selected) => {
    const cb = document.getElementById(id);
    if (!cb) return;
    cb.checked = total > 0 && selected === total;
    cb.indeterminate = selected > 0 && selected < total;
  };
  setTriState("vol-select-all", vols.length, vols.filter((v) => selectedVolumeNumbers.has(v.volume_number)).length);
  setTriState("singles-select-all", singles.length, singles.filter((it) => selectedSingleIds.has(it.file.id)).length);
  setTriState("unnumbered-select-all", unnum.length, unnum.filter((f) => selectedUnnumberedIds.has(f.id)).length);
}

function isPdfFile(f) {
  return Boolean(f && (f.archive_format === "pdf" || /\.pdf$/i.test(f.filename || "")));
}

function closeActionMenu(popoverId, triggerSelector, { restoreFocus = false } = {}) {
  const popover = document.getElementById(popoverId);
  const trigger = document.querySelector(triggerSelector);
  if (!popover || popover.classList.contains("hidden")) return;
  popover.classList.add("hidden");
  if (trigger) {
    trigger.setAttribute("aria-expanded", "false");
    if (restoreFocus && typeof trigger.focus === "function") trigger.focus();
  }
}

function closeDetailMoreMenu(opts = {}) {
  closeActionMenu("detail-more-popover", "#detail-more-menu .action-menu-trigger", opts);
}

function closeLibraryMoreMenu(opts = {}) {
  closeActionMenu("library-more-popover", "#library-more-trigger", opts);
}

function renderDetailBulkBar(detail) {
  const bar = document.getElementById("detail-bulk-bar");
  if (!bar || !detail) return;
  if (activeDetailFilesTab === "volumes") {
    const count = selectedVolumeNumbers.size;
    if (count === 0) {
      bar.classList.add("hidden");
      bar.innerHTML = "";
      return;
    }
    const ownedIds = new Set();
    const pdfIds = new Set();
    for (const v of detail.volumes || []) {
      if (selectedVolumeNumbers.has(v.volume_number) && v.files?.length) {
        for (const f of v.files) {
          ownedIds.add(f.id);
          if (isPdfFile(f)) pdfIds.add(f.id);
        }
      }
    }
    const ownedCount = ownedIds.size;
    const pdfCount = pdfIds.size;
    bar.classList.remove("hidden");
    bar.innerHTML = `
      <span><strong>${count}</strong> volume(s) selected</span>
      <div class="bulk-bar-actions">
        <button type="button" class="btn small secondary" data-detail-action="bulk-monitor-on">${ICONS.bookmarkOn}<span>Monitor</span></button>
        <button type="button" class="btn small" data-detail-action="bulk-monitor-off">${ICONS.bookmarkOff}<span>Unmonitor</span></button>
        ${pdfCount ? `<button type="button" class="btn small" data-detail-action="bulk-convert-pdfs">${ICONS.convertPdf}<span>Convert PDFs (${pdfCount})</span></button>` : ""}
        ${ownedCount ? `<button type="button" class="btn small danger" data-detail-action="bulk-delete-volumes">${ICONS.remove}<span>Delete Files (${ownedCount})</span></button>` : ""}
        <button type="button" class="btn small" data-detail-action="bulk-clear">Clear</button>
      </div>`;
  } else if (activeDetailFilesTab === "singles") {
    const count = selectedSingleIds.size;
    if (count === 0) {
      bar.classList.add("hidden");
      bar.innerHTML = "";
      return;
    }
    const pdfCount = (detail.singles || []).filter(
      (it) => selectedSingleIds.has(it.file.id) && isPdfFile(it.file)
    ).length;
    bar.classList.remove("hidden");
    bar.innerHTML = `
      <span><strong>${count}</strong> single(s) selected</span>
      <div class="bulk-bar-actions">
        ${pdfCount ? `<button type="button" class="btn small" data-detail-action="bulk-convert-pdfs">${ICONS.convertPdf}<span>Convert PDFs (${pdfCount})</span></button>` : ""}
        <button type="button" class="btn small danger" data-detail-action="bulk-delete-singles">${ICONS.remove}<span>Delete Selected (${count})</span></button>
        <button type="button" class="btn small" data-detail-action="bulk-clear">Clear</button>
      </div>`;
  } else {
    const count = selectedUnnumberedIds.size;
    if (count === 0) {
      bar.classList.add("hidden");
      bar.innerHTML = "";
      return;
    }
    const pdfCount = (detail.unnumbered_files || []).filter(
      (f) => selectedUnnumberedIds.has(f.id) && isPdfFile(f)
    ).length;
    bar.classList.remove("hidden");
    bar.innerHTML = `
      <span><strong>${count}</strong> file(s) selected</span>
      <div class="bulk-bar-actions">
        ${pdfCount ? `<button type="button" class="btn small" data-detail-action="bulk-convert-pdfs">${ICONS.convertPdf}<span>Convert PDFs (${pdfCount})</span></button>` : ""}
        <button type="button" class="btn small danger" data-detail-action="bulk-delete-unnumbered">${ICONS.remove}<span>Delete Selected (${count})</span></button>
        <button type="button" class="btn small" data-detail-action="bulk-clear">Clear</button>
      </div>`;
  }
}

function renderSeriesDetail(detail) {
  currentDetailData = detail;
  const container = document.getElementById("series-detail-view");
  const s = detail.series;
  const monitored = isSeriesMonitored(s.status);
  const volText = s.total_volumes
    ? `${s.owned_volumes} / ${s.total_volumes} vols`
    : `${s.owned_volumes} owned`;
  const compatibleProfiles = profilesCache.filter((p) => p.media_type === s.media_type);
  const safeFallback =
    s.cover_url && s.cover_url.startsWith("https://") ? s.cover_url : "";
  const vols = detail.volumes || [];
  const singles = detail.singles || [];
  const unnumbered = detail.unnumbered_files || [];
  const ownedCount = vols.filter((v) => v.owned).length;
  const missingCount = vols.length - ownedCount;
  const availableTabs = [];
  if (vols.length > 0 || (singles.length === 0 && unnumbered.length === 0)) {
    availableTabs.push("volumes");
  }
  if (singles.length > 0) availableTabs.push("singles");
  if (unnumbered.length > 0) availableTabs.push("unnumbered");
  if (!availableTabs.includes(activeDetailFilesTab)) {
    activeDetailFilesTab = availableTabs[0];
  }
  const validVolNums = new Set(vols.map((v) => v.volume_number));
  for (const n of [...selectedVolumeNumbers]) {
    if (!validVolNums.has(n)) selectedVolumeNumbers.delete(n);
  }
  const validSingleIds = new Set(singles.map((it) => it.file.id));
  for (const fid of [...selectedSingleIds]) {
    if (!validSingleIds.has(fid)) selectedSingleIds.delete(fid);
  }
  const validUnnumIds = new Set(unnumbered.map((f) => f.id));
  for (const fid of [...selectedUnnumberedIds]) {
    if (!validUnnumIds.has(fid)) selectedUnnumberedIds.delete(fid);
  }
  const allVolsChecked = vols.length > 0 && vols.every((v) => selectedVolumeNumbers.has(v.volume_number));
  const allSinglesChecked = singles.length > 0 && singles.every((it) => selectedSingleIds.has(it.file.id));
  const allUnnumChecked = unnumbered.length > 0 && unnumbered.every((f) => selectedUnnumberedIds.has(f.id));
  const singleHeading = s.media_type === "manga" ? "Chapter" : "Issue";
  const formatSingleLabel = (it) => {
    if (!it.issue_number) return "Single";
    return s.media_type === "manga" ? `Ch. ${it.issue_number}` : `#${it.issue_number}`;
  };

  container.innerHTML = `
    <div class="detail-topbar">
      <button type="button" class="btn small" data-detail-action="back">${ICONS.back} <span>Back to Library</span></button>
    </div>
    <div class="card detail-header-card">
      <div class="detail-hero-backdrop" aria-hidden="true">
        <img class="detail-backdrop-img" src="/api/v1/series/${s.id}/cover" alt="" data-fallback-cover="${escapeHtml(safeFallback)}" />
      </div>
      <div class="detail-hero">
        <div class="cover-box detail-cover" data-initials="${escapeHtml(getInitials(s.title))}">
          <img class="cover-img" src="/api/v1/series/${s.id}/cover" alt="${escapeHtml(s.title)} cover" data-fallback-cover="${escapeHtml(safeFallback)}" />
          <span class="cover-fallback" aria-hidden="true">${escapeHtml(getInitials(s.title))}</span>
        </div>
        <div class="detail-hero-body">
          <div class="detail-eyebrow">
            <span class="media-pill media-pill-${escapeHtml(s.media_type)}">${escapeHtml(labelMediaType(s.media_type))}</span>
            <button type="button" class="monitor-toggle${monitored ? " is-monitored" : ""}" data-detail-action="toggle-monitor" data-status="${escapeHtml(s.status)}" aria-pressed="${monitored ? "true" : "false"}" title="${monitored ? "Monitored: click to unmonitor" : "Unmonitored: click to monitor"}">
              ${monitored ? ICONS.bookmarkOn : ICONS.bookmarkOff}
              <span>${monitored ? "Monitored" : "Unmonitored"}</span>
            </button>
            ${renderLiveBadge(s.status)}
            <div class="detail-external-links">
              ${renderProviderBadge(s.external_provider, s.external_id)}
              <span id="detail-komga-link-slot"></span>
            </div>
          </div>
          <h2 class="detail-title">${escapeHtml(s.title)}</h2>
          ${(() => {
            const parts = [
              s.authors ? `<span>${escapeHtml(s.authors)}</span>` : "",
              s.publisher ? `<span>${escapeHtml(s.publisher)}</span>` : "",
              formatReleaseSpan(s) ? `<span>${escapeHtml(formatReleaseSpan(s))}</span>` : "",
              formatPubStatus(s.publication_status) ? `<span>${escapeHtml(formatPubStatus(s.publication_status))}</span>` : "",
            ].filter(Boolean);
            return parts.length ? `<p class="detail-byline">${parts.join(" · ")}</p>` : "";
          })()}
          <div class="detail-specs">
            <span class="badge">${escapeHtml(volText)}</span>
            <span class="badge">${escapeHtml(detail.profile_name || s.profile_id)}</span>
            <p class="muted detail-folder">Folder: <code>${escapeHtml(s.folder_name)}</code></p>
          </div>
          ${s.genres ? `<div class="detail-genres">${s.genres.split(",").map((g) => g.trim()).filter(Boolean).map((g) => `<span class="genre-pill">${escapeHtml(g)}</span>`).join("")}</div>` : ""}
          ${(() => {
            if (!s.synopsis) return "";
            const full = s.synopsis;
            if (full.length <= 320) return `<p class="detail-synopsis">${escapeHtml(full)}</p>`;
            const short = full.slice(0, 320).replace(/\s+\S*$/, "") + "…";
            return `<p class="detail-synopsis" data-full="${escapeHtml(full)}" data-short="${escapeHtml(short)}" data-expanded="false"><span class="synopsis-text">${escapeHtml(short)}</span><button type="button" class="synopsis-toggle" data-detail-action="toggle-synopsis" aria-expanded="false">Show more</button></p>`;
          })()}
          <div class="detail-actions">
            <button type="button" class="btn small primary detail-action-primary" data-detail-action="search-missing" title="Auto-search and grab missing volumes" aria-label="Search missing volumes">${ICONS.search}<span class="btn-label">Search Missing</span></button>
            <button type="button" class="btn small detail-action-secondary" data-detail-action="search" title="Manual release search" aria-label="Manual release search">${ICONS.manualSearch}<span class="btn-label">Manual Search</span></button>
            <button type="button" class="btn small detail-action-secondary" data-detail-action="scan" title="Scan folder" aria-label="Scan folder">${ICONS.scan}<span class="btn-label">Scan</span></button>
            <div class="action-menu" id="detail-more-menu">
              <button type="button" class="btn small action-menu-trigger" data-detail-action="toggle-more-menu" aria-haspopup="menu" aria-expanded="false" aria-controls="detail-more-popover" title="More actions" aria-label="More actions">${ICONS.more}<span class="btn-label">More</span></button>
              <div id="detail-more-popover" class="action-menu-popover hidden" role="menu">
                <button type="button" class="action-menu-item" role="menuitem" data-detail-action="refresh-metadata">${ICONS.metadata}<span>Refresh Metadata</span></button>
                ${(s.owned_volumes > 0 || singles.length > 0 || unnumbered.length > 0) ? `<button type="button" class="action-menu-item" role="menuitem" data-detail-action="rename-files">${ICONS.rename}<span>Rename Files</span></button>` : ""}
                ${(() => {
                  const allFiles = [
                    ...vols.flatMap((v) => v.files || []),
                    ...singles.map((it) => it.file),
                    ...unnumbered,
                  ];
                  return allFiles.some(isPdfFile)
                    ? `<button type="button" class="action-menu-item" role="menuitem" data-detail-action="convert-pdfs">${ICONS.convertPdf}<span>Convert All PDFs</span></button>`
                    : "";
                })()}
                <button type="button" class="action-menu-item" role="menuitem" data-detail-action="edit">${ICONS.edit}<span>Edit Series</span></button>
                <div class="action-menu-divider" role="separator"></div>
                <button type="button" class="action-menu-item danger" role="menuitem" data-detail-action="remove" data-title="${escapeHtml(s.title)}" data-folder="${escapeHtml(s.folder_name || "")}">${ICONS.remove}<span>Remove Series</span></button>
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>

    <div class="card">
      ${
        availableTabs.length > 1
          ? `<div class="detail-tabs" role="tablist" aria-label="Series files view">
              ${
                availableTabs.includes("volumes")
                  ? `<button type="button" id="detail-tab-volumes" class="detail-tab-btn${activeDetailFilesTab === "volumes" ? " active" : ""}" role="tab" aria-selected="${activeDetailFilesTab === "volumes"}" aria-controls="detail-tabpanel-volumes" data-detail-tab="volumes">Volumes <span class="tab-verbose">(${ownedCount} owned · ${missingCount} missing)</span><span class="tab-compact">(${missingCount > 0 ? `${ownedCount}/${vols.length}` : ownedCount})</span></button>`
                  : ""
              }
              ${
                availableTabs.includes("singles")
                  ? `<button type="button" id="detail-tab-singles" class="detail-tab-btn${activeDetailFilesTab === "singles" ? " active" : ""}" role="tab" aria-selected="${activeDetailFilesTab === "singles"}" aria-controls="detail-tabpanel-singles" data-detail-tab="singles">Singles (${singles.length})</button>`
                  : ""
              }
              ${
                availableTabs.includes("unnumbered")
                  ? `<button type="button" id="detail-tab-unnumbered" class="detail-tab-btn${activeDetailFilesTab === "unnumbered" ? " active" : ""}" role="tab" aria-selected="${activeDetailFilesTab === "unnumbered"}" aria-controls="detail-tabpanel-unnumbered" data-detail-tab="unnumbered">Other (${unnumbered.length})</button>`
                  : ""
              }
            </div>`
          : availableTabs[0] === "singles"
            ? `<div class="drawer-head"><h3>Singles (${singles.length})</h3></div>`
            : availableTabs[0] === "unnumbered"
              ? `<div class="drawer-head"><h3>Other (${unnumbered.length})</h3></div>`
              : `<div class="drawer-head"><h3>Volumes (${ownedCount} owned · ${missingCount} missing)</h3></div>`
      }
      <div id="detail-bulk-bar" class="bulk-bar hidden"></div>
      ${
        availableTabs.includes("volumes")
          ? `<div id="detail-tabpanel-volumes"${availableTabs.length > 1 ? ' role="tabpanel" aria-labelledby="detail-tab-volumes"' : ""} class="${activeDetailFilesTab === "volumes" ? "" : "hidden"}" data-detail-tabpanel="volumes">
        ${
          vols.length
            ? `<div class="table-wrap"><table class="volumes-table"><thead><tr><th class="vol-check-cell"><label class="checkbox-inline"><input type="checkbox" id="vol-select-all" aria-label="Select all volumes"${allVolsChecked ? " checked" : ""} /><span class="mobile-select-all-label">Select all</span></label></th><th>Mon.</th><th>Volume</th><th>Status</th><th>Files</th></tr></thead><tbody>${vols
                .map(
                  (v) => `<tr>
                  <td class="vol-check-cell"><label class="checkbox-hit"><input type="checkbox" data-select-vol="${v.volume_number}" aria-label="Select Volume ${v.volume_number}"${selectedVolumeNumbers.has(v.volume_number) ? " checked" : ""} /></label></td>
                  <td>
                    <button type="button" class="vol-monitor-btn${v.monitored ? " is-monitored" : ""}" data-detail-action="toggle-vol-monitor" data-volume-number="${v.volume_number}" data-monitored="${v.monitored ? "true" : "false"}" aria-pressed="${v.monitored ? "true" : "false"}" title="${v.monitored ? "Monitored: click to unmonitor" : "Unmonitored: click to monitor"}" aria-label="${v.monitored ? "Unmonitor" : "Monitor"} Volume ${v.volume_number}">
                      ${v.monitored ? ICONS.bookmarkOn : ICONS.bookmarkOff}
                    </button>
                  </td>
                  <td class="vol-label-cell"><strong>Vol. ${String(v.volume_number).padStart(2, "0")}</strong></td>
                  <td class="vol-status-cell"><span class="badge ${v.owned ? "vol-status-owned" : "vol-status-missing"}">${v.owned ? "Owned" : "Missing"}</span></td>
                  <td class="vol-files-cell">${
                    v.files && v.files.length
                      ? `<div class="vol-file-list">${v.files.map((f) => renderVolumeFileRow(s.id, f)).join("")}</div>`
                      : `<div class="vol-file-item"><span class="muted">Not downloaded</span><button type="button" class="btn small vol-delete-btn" data-detail-action="search-volume" data-volume-number="${v.volume_number}" title="Search Vol. ${String(v.volume_number).padStart(2, "0")}" aria-label="Search Volume ${v.volume_number}">${ICONS.search}</button></div>`
                  }</td>
                </tr>`
                )
                .join("")}</tbody></table></div>`
            : `<p class="muted">No numbered volumes known yet. Click <strong>Refresh Metadata</strong> or <strong>Scan Folder</strong>.</p>`
        }
      </div>`
          : ""
      }
      ${
        singles.length
          ? `<div id="detail-tabpanel-singles"${availableTabs.length > 1 ? ' role="tabpanel" aria-labelledby="detail-tab-singles"' : ""} class="${activeDetailFilesTab === "singles" ? "" : "hidden"}" data-detail-tabpanel="singles">
              <div class="table-wrap"><table class="volumes-table singles-table"><thead><tr><th class="vol-check-cell"><label class="checkbox-inline"><input type="checkbox" id="singles-select-all" aria-label="Select all singles"${allSinglesChecked ? " checked" : ""} /><span class="mobile-select-all-label">Select all</span></label></th><th>${singleHeading}</th><th>Format</th><th>File</th></tr></thead><tbody>${singles
                .map(
                  (it) => `<tr>
                  <td class="vol-check-cell"><label class="checkbox-hit"><input type="checkbox" data-select-single="${it.file.id}" aria-label="Select ${escapeHtml(it.file.filename)}"${selectedSingleIds.has(it.file.id) ? " checked" : ""} /></label></td>
                  <td class="vol-label-cell"><strong>${escapeHtml(formatSingleLabel(it))}</strong></td>
                  <td class="vol-status-cell"><span class="badge">${escapeHtml(labelFormat(it.file.archive_format))} · ${formatBytes(it.file.size_bytes)}</span></td>
                  <td class="vol-files-cell"><div class="vol-file-list">${renderVolumeFileRow(s.id, it.file)}</div></td>
                </tr>`
                )
                .join("")}</tbody></table></div>
            </div>`
          : ""
      }
      ${
        unnumbered.length
          ? `<div id="detail-tabpanel-unnumbered"${availableTabs.length > 1 ? ' role="tabpanel" aria-labelledby="detail-tab-unnumbered"' : ""} class="${activeDetailFilesTab === "unnumbered" ? "" : "hidden"}" data-detail-tabpanel="unnumbered">
              <div class="unnumbered-head">
                <label class="checkbox-inline"><input type="checkbox" id="unnumbered-select-all" aria-label="Select all other files"${allUnnumChecked ? " checked" : ""} /><span>Select all</span></label>
              </div>
              <div class="vol-file-list">${unnumbered
                .map(
                  (f) => `<div class="unnumbered-select-row">
                    <label class="checkbox-hit"><input type="checkbox" data-select-unnumbered="${f.id}" aria-label="Select ${escapeHtml(f.filename)}"${selectedUnnumberedIds.has(f.id) ? " checked" : ""} /></label>
                    <div class="unnumbered-file-wrap">${renderVolumeFileRow(s.id, f)}</div>
                  </div>`
                )
                .join("")}</div>
            </div>`
          : ""
      }
    </div>
  `;
  syncSelectAllStates(detail);
  renderDetailBulkBar(detail);
  wireCoverImages(container);
  const slot = container.querySelector("#detail-komga-link-slot");
  if (komgaLinkAbortController) {
    komgaLinkAbortController.abort();
    komgaLinkAbortController = null;
  }
  if (slot) {
    const requestedId = s.id;
    const controller = new AbortController();
    komgaLinkAbortController = controller;
    api(`/api/v1/series/${requestedId}/komga-link`, { signal: controller.signal })
      .then((res) => {
        if (controller.signal.aborted || !slot.isConnected) return;
        if (!currentDetailData || currentDetailData.series?.id !== requestedId) return;
        if (res?.url && isSafeHttpUrl(res.url)) {
          slot.innerHTML = `<a class="badge badge-link" href="${escapeHtml(res.url)}" target="_blank" rel="noopener noreferrer" title="Open in Komga" aria-label="Open in Komga"><span>Komga</span>${ICONS.external}</a>`;
        }
      })
      .catch(() => {});
  }
}

async function openSeriesDetail(seriesId, { updateHash = true, preserveScroll = false } = {}) {
  const id = Number(seriesId);
  if (!Number.isInteger(id) || id <= 0) return;
  const savedScrollY = preserveScroll ? window.scrollY : 0;
  if (currentDetailSeriesId !== id) {
    activeDetailFilesTab = "volumes";
    selectedVolumeNumbers.clear();
    selectedSingleIds.clear();
    selectedUnnumberedIds.clear();
  }
  currentDetailSeriesId = id;
  if (updateHash && !preserveScroll) {
    window.location.hash = `#series/${id}`;
    window.scrollTo(0, 0);
  }
  document.getElementById("library-list-view").classList.add("hidden");
  document.getElementById("add-series-view").classList.add("hidden");
  const container = document.getElementById("series-detail-view");
  container.classList.remove("hidden");
  if (!preserveScroll) {
    container.innerHTML = `<div class="card"><div class="loading-row">${ICONS.spinner}<span>Loading series details…</span></div></div>`;
  }
  if (detailAbortController) detailAbortController.abort();
  detailAbortController = new AbortController();
  try {
    const detail = await api(`/api/v1/series/${id}`, { signal: detailAbortController.signal });
    if (currentDetailSeriesId !== id) return;
    renderSeriesDetail(detail);
    if (preserveScroll) {
      requestAnimationFrame(() => window.scrollTo(0, savedScrollY));
    }
  } catch (err) {
    if (err.name === "AbortError" || currentDetailSeriesId !== id) return;
    showToast(`Failed to load series: ${err.message}`, "error");
    closeSeriesDetail({ updateHash: true });
  }
}

function closeSeriesDetail({ updateHash = true } = {}) {
  if (detailAbortController) {
    detailAbortController.abort();
    detailAbortController = null;
  }
  closeRenamePreviewModal();
  currentDetailSeriesId = null;
  currentDetailData = null;
  document.getElementById("series-detail-view").classList.add("hidden");
  document.getElementById("add-series-view").classList.add("hidden");
  document.getElementById("library-list-view").classList.remove("hidden");
  if (
    updateHash &&
    (window.location.hash.startsWith("#series/") || window.location.hash === "#add")
  ) {
    history.replaceState(null, "", window.location.pathname + window.location.search);
  }
}

function normalizeSeriesTitle(text) {
  return String(text || "")
    .normalize("NFKD")
    .replace(/[\u0300-\u036f]/g, "")
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, " ")
    .trim();
}

function findTrackedMatch(match) {
  const normTitle = normalizeSeriesTitle(match.title);
  return seriesCache.find(
    (s) =>
      s.media_type === match.media_type &&
      ((match.external_id &&
        s.external_provider === match.provider &&
        s.external_id === match.external_id) ||
        (normTitle && normalizeSeriesTitle(s.title) === normTitle) ||
        (normTitle && normalizeSeriesTitle(s.folder_name) === normTitle))
  );
}

function renderAddSearchResults() {
  const container = document.getElementById("add-search-results");
  if (!container) return;
  if (!addSearchResults.length) {
    container.innerHTML = `<div class="card empty-state"><p class="muted">No matches found. Try a different title or use <strong>Add Manually</strong>.</p></div>`;
    return;
  }
  const compatibleProfiles = profilesCache.filter((p) => p.media_type === addSearchType);
  container.innerHTML = `<div class="add-results-list">${addSearchResults
    .map((m, idx) => {
      const existing = findTrackedMatch(m);
      const safeCover = m.cover_url && m.cover_url.startsWith("https://") ? m.cover_url : "";
      const spanText = formatReleaseSpan({
        start_year: m.start_year || m.year,
        end_year: m.end_year,
        publication_status: m.publication_status || m.status,
      });
      const metaParts = [
        m.authors ? escapeHtml(m.authors) : "",
        m.publisher ? escapeHtml(m.publisher) : "",
        spanText ? escapeHtml(spanText) : "",
        m.volume_count ? `${escapeHtml(m.volume_count)} vols` : "",
        formatPubStatus(m.publication_status || m.status)
          ? escapeHtml(formatPubStatus(m.publication_status || m.status))
          : "",
      ].filter(Boolean);
      const shortSyn = m.synopsis
        ? m.synopsis.length > 220
          ? `${m.synopsis.slice(0, 220).replace(/\s+\S*$/, "")}…`
          : m.synopsis
        : "";
      return `
      <div class="card add-result-card${existing ? " is-existing" : ""}" data-result-idx="${idx}">
        <div class="add-result-top">
          <div class="cover-box add-result-cover">
            ${safeCover ? `<img class="cover-img" src="${escapeHtml(safeCover)}" alt="${escapeHtml(m.title)} cover" loading="lazy" />` : ""}
            <span class="cover-fallback" aria-hidden="true">${escapeHtml(getInitials(m.title))}</span>
          </div>
          <div class="add-result-info">
            <div class="add-result-head">
              <h3>${escapeHtml(m.title)}</h3>
              <div class="add-result-actions">
                ${renderProviderBadge(m.provider, m.external_id)}
                ${
                  existing
                    ? `<span class="badge vol-status-owned">${ICONS.check} In Library</span><button type="button" class="btn small" data-add-action="open-existing" data-series-id="${existing.id}">${ICONS.external}<span>Open Series</span></button>`
                    : `<button type="button" class="btn small secondary" data-add-action="toggle-config" data-idx="${idx}">${ICONS.plus}<span>Select</span></button>`
                }
              </div>
            </div>
            ${metaParts.length ? `<p class="detail-byline">${metaParts.join(" · ")}</p>` : ""}
            ${m.genres ? `<div class="detail-genres">${m.genres.split(",").map((g) => g.trim()).filter(Boolean).map((g) => `<span class="genre-pill">${escapeHtml(g)}</span>`).join("")}</div>` : ""}
            ${shortSyn ? `<p class="detail-synopsis">${escapeHtml(shortSyn)}</p>` : ""}
          </div>
        </div>
        ${
          existing
            ? ""
            : `<form class="add-result-config hidden" data-add-result-form="${idx}">
                <div class="form-grid">
                  <label>Quality Profile
                    <select name="profile_id">
                      ${compatibleProfiles
                        .map((p) => `<option value="${escapeHtml(p.id)}">${escapeHtml(p.name)}</option>`)
                        .join("")}
                    </select>
                  </label>
                  <label>Monitoring
                    <select name="status">
                      <option value="wanted">Monitored (Auto-Search)</option>
                      <option value="complete">Unmonitored</option>
                    </select>
                  </label>
                  <label>Folder Name (optional)
                    <input name="folder_name" placeholder="${escapeHtml(m.title)}" />
                  </label>
                </div>
                <div class="form-actions">
                  <button type="button" class="btn small" data-add-action="cancel-config" data-idx="${idx}">Cancel</button>
                  <button type="submit" class="btn small secondary">${ICONS.plus}<span>Add Series</span></button>
                </div>
              </form>`
        }
      </div>`;
    })
    .join("")}</div>`;
  wireCoverImages(container);
}

function renderAddSeriesPage() {
  const container = document.getElementById("add-series-view");
  const manualProfiles = profilesCache.filter((p) => p.media_type === addSearchType);
  container.innerHTML = `
    <div class="detail-topbar">
      <button type="button" class="btn small" data-add-action="back">${ICONS.back}<span>Back to Library</span></button>
    </div>
    <div class="card">
      <div class="drawer-head">
        <h2 class="section-title">Add Series</h2>
        <button type="button" class="btn small" id="toggle-manual-add-btn" aria-expanded="false" aria-controls="manual-add-form">${ICONS.plus}<span>Add Manually</span></button>
      </div>
      <div class="filters" role="group" aria-label="Search media type">
        <button type="button" class="chip${addSearchType === "manga" ? " active" : ""}" aria-pressed="${addSearchType === "manga"}" data-add-type="manga">Manga (AniList)</button>
        <button type="button" class="chip${addSearchType === "comics" ? " active" : ""}" aria-pressed="${addSearchType === "comics"}" data-add-type="comics">Comics (ComicVine)</button>
      </div>
      <form id="add-search-form" class="add-search-form">
        <input id="add-search-input" type="search" required placeholder="Search ${addSearchType === "manga" ? "AniList" : "ComicVine"} by title…" aria-label="Search series title" />
        <button type="submit" id="add-search-submit" class="btn primary">${ICONS.search}<span>Search</span></button>
      </form>
      <form id="manual-add-form" class="card-drawer hidden">
        <div class="form-grid">
          <label>Title <input id="manual-series-title" required placeholder="e.g. Saga" /></label>
          <label>Type
            <select id="manual-series-type">
              <option value="manga"${addSearchType === "manga" ? " selected" : ""}>Manga</option>
              <option value="comics"${addSearchType === "comics" ? " selected" : ""}>Comics</option>
            </select>
          </label>
          <label>Quality Profile
            <select id="manual-series-profile">
              ${manualProfiles.map((p) => `<option value="${escapeHtml(p.id)}">${escapeHtml(p.name)}</option>`).join("")}
            </select>
          </label>
          <label>Monitoring
            <select id="manual-series-status">
              <option value="wanted">Monitored (Auto-Search)</option>
              <option value="complete">Unmonitored</option>
            </select>
          </label>
          <label>Folder Name (optional)
            <input id="manual-series-folder" placeholder="Defaults to title" />
          </label>
        </div>
        <div class="form-actions">
          <button type="button" class="btn small" data-add-action="cancel-manual">Cancel</button>
          <button type="submit" id="manual-save-btn" class="btn small primary">${ICONS.plus}<span>Add Series</span></button>
        </div>
      </form>
    </div>
    <div id="add-search-results">
      <div class="card empty-state"><p class="muted">Search by title above to browse results from AniList or ComicVine, then pick one to add.</p></div>
    </div>
  `;
}

function openAddSeriesView({ updateHash = true } = {}) {
  currentDetailSeriesId = null;
  if (updateHash) {
    window.location.hash = "#add";
    window.scrollTo(0, 0);
  }
  document.getElementById("library-list-view").classList.add("hidden");
  document.getElementById("series-detail-view").classList.add("hidden");
  const container = document.getElementById("add-series-view");
  container.classList.remove("hidden");
  renderAddSeriesPage();
  const input = document.getElementById("add-search-input");
  if (input) input.focus();
}

function syncRouteFromHash() {
  const hash = window.location.hash || "";
  const m = /^#series\/(\d+)$/.exec(hash);
  if (m || hash === "#add") {
    if (activeTab !== "library") {
      document.querySelectorAll(".nav-item").forEach((b) => {
        const isLib = b.dataset.tab === "library";
        b.classList.remove("parent-active");
        b.classList.toggle("active", isLib);
        if (isLib) b.setAttribute("aria-current", "page");
        else b.removeAttribute("aria-current");
      });
      document.querySelectorAll(".panel").forEach((p) => {
        p.classList.toggle("active", p.id === "tab-library");
      });
      activeTab = "library";
    }
    if (hash === "#add") {
      if (!document.getElementById("add-series-view").classList.contains("hidden")) return;
      openAddSeriesView({ updateHash: false });
    } else {
      const nextId = Number(m[1]);
      if (currentDetailSeriesId === nextId) return;
      openSeriesDetail(nextId, { updateHash: false });
    }
  } else if (
    currentDetailSeriesId !== null ||
    !document.getElementById("add-series-view").classList.contains("hidden")
  ) {
    closeSeriesDetail({ updateHash: false });
  }
}

async function toggleSeriesMonitoring(id, currentStatus, btn) {
  const nextStatus = isSeriesMonitored(currentStatus) ? "complete" : "wanted";
  if (btn) btn.disabled = true;
  try {
    await api(`/api/v1/series/${id}`, {
      method: "PATCH",
      body: JSON.stringify({ status: nextStatus }),
    });
    showToast(
      `Monitoring set to "${nextStatus === "wanted" ? "Monitored" : "Unmonitored"}".`,
      "success"
    );
    await loadSeries();
    if (currentDetailSeriesId === id) {
      await openSeriesDetail(id, { updateHash: false, preserveScroll: true });
    }
  } catch (err) {
    showToast(`Status update failed: ${err.message}`, "error");
    if (btn) btn.disabled = false;
  }
}

async function handleSeriesAction(btn) {
  const action = btn.dataset.action;
  const id = Number(btn.dataset.id);
  const series = seriesCache.find((item) => item.id === id) || null;

  if (action === "open-detail") {
    await openSeriesDetail(id);
    return;
  }
  if (action === "toggle-monitor") {
    await toggleSeriesMonitoring(id, btn.dataset.status, btn);
    return;
  }
  if (action === "edit" && series) {
    openSeriesEditModal(series, btn);
    return;
  }
  if (action === "remove") {
    const title = btn.dataset.title || `series #${id}`;
    const folder = btn.dataset.folder || "";
    const res = await showConfirmModal({
      title: "Remove series",
      message: `Remove "${title}" from Grimoirr tracking?`,
      confirmText: "Remove",
      danger: true,
      checkboxLabel: folder
        ? `Also permanently delete folder "${folder}" and all files on disk`
        : "Also permanently delete series folder and all files on disk",
    });
    if (!res.confirmed) return;
    btn.disabled = true;
    try {
      await api(`/api/v1/series/${id}?delete_files=${res.checked ? "true" : "false"}`, {
        method: "DELETE",
      });
      showToast(
        res.checked ? `Removed "${title}" and deleted files on disk.` : `Removed "${title}".`,
        "success"
      );
      await loadSeries();
    } catch (err) {
      showToast(`Remove failed: ${err.message}`, "error");
      btn.disabled = false;
    }
    return;
  }
  if (action === "scan") {
    await withButtonSpinner(btn, async () => {
      try {
        const res = await api(`/api/v1/series/${id}/scan`, { method: "POST" });
        showToast(
          `Scan complete: ${res.scanned_files} found, ${res.added_files} added (${res.total_volumes_owned} total).`,
          "success"
        );
        await loadSeries();
      } catch (err) {
        showToast(`Scan failed: ${err.message}`, "error");
      }
    });
    return;
  }
  if (action === "search") {
    const title = series ? series.title : `Series #${id}`;
    const { requestId, signal } = openSearchModal(`${title} — Search`, "Searching Prowlarr…", btn);
    await withButtonSpinner(btn, async () => {
      try {
        const results = await api(`/api/v1/series/${id}/search`, { method: "POST", signal });
        if (requestId !== searchModalState.requestId) return;
        renderSearchModalResults(id, results, `${title} — Results`, false);
        if (!results.length) showToast("No releases found.", "info");
      } catch (err) {
        if (err.name === "AbortError" || requestId !== searchModalState.requestId) return;
        closeSearchModal();
        showToast(`Search failed: ${err.message}`, "error");
      }
    });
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
      showToast(`Grabbed "${btn.dataset.title}" — marked downloading.`, "success");
      await loadSeries();
    } catch (err) {
      showToast(`Grab failed: ${err.message}`, "error");
      btn.disabled = false;
    }
  }
}

function renderPagination(container, { page, pageSize, total, onPageChange, onPageSizeChange }) {
  if (!container) return;
  if (total === 0) {
    container.innerHTML = "";
    container.classList.add("hidden");
    return;
  }
  container.classList.remove("hidden");
  const totalPages = Math.max(1, Math.ceil(total / pageSize));
  const safePage = Math.min(Math.max(1, page), totalPages);
  const start = total === 0 ? 0 : (safePage - 1) * pageSize + 1;
  const end = Math.min(total, safePage * pageSize);
  container.innerHTML = `
    <span class="muted">${total === 0 ? "0 items" : `Showing ${start}–${end} of ${total}`}</span>
    <div class="pagination-controls">
      <label class="pagination-size">Per page
        <select data-pg-size>
          ${[10, 25, 50, 100].map((n) => `<option value="${n}"${n === pageSize ? " selected" : ""}>${n}</option>`).join("")}
        </select>
      </label>
      <button type="button" class="btn small" data-pg-nav="prev"${safePage <= 1 ? " disabled" : ""}>Prev</button>
      <span class="muted">Page ${safePage} / ${totalPages}</span>
      <button type="button" class="btn small" data-pg-nav="next"${safePage >= totalPages ? " disabled" : ""}>Next</button>
    </div>`;
  container.querySelector("[data-pg-size]")?.addEventListener("change", (ev) => {
    onPageSizeChange(Number(ev.currentTarget.value));
  });
  container.querySelector('[data-pg-nav="prev"]')?.addEventListener("click", () => {
    if (safePage > 1) onPageChange(safePage - 1);
  });
  container.querySelector('[data-pg-nav="next"]')?.addEventListener("click", () => {
    if (safePage < totalPages) onPageChange(safePage + 1);
  });
}

async function loadImportHistory() {
  const hEl = document.getElementById("history-list");
  const pgEl = document.getElementById("history-pagination");
  try {
    const offset = (historyPage - 1) * historyPageSize;
    const { data: history, headers } = await apiWithHeaders(
      `/api/v1/history?limit=${historyPageSize}&offset=${offset}`
    );
    const total = Number(headers.get("X-Total-Count") || history.length) || 0;
    const totalPages = Math.max(1, Math.ceil(total / historyPageSize));
    if (historyPage > totalPages) {
      historyPage = totalPages;
      return loadImportHistory();
    }
    hEl.innerHTML = history.length
      ? `<table><thead><tr><th>Series</th><th>File</th><th>Score</th><th>Size</th><th>Imported</th></tr></thead><tbody>${history
          .map(
            (h) =>
              `<tr><td>${escapeHtml(h.series_title || `#${h.series_id}`)}</td><td>${escapeHtml(h.filename)}</td><td>${h.score}</td><td>${formatBytes(h.size_bytes)}</td><td>${escapeHtml(formatDate(h.imported_at))}</td></tr>`
          )
          .join("")}</tbody></table>`
      : `<p class="muted">No imports recorded yet.</p>`;
    renderPagination(pgEl, {
      page: historyPage,
      pageSize: historyPageSize,
      total,
      onPageChange: (p) => {
        historyPage = p;
        loadImportHistory();
      },
      onPageSizeChange: (sz) => {
        historyPageSize = sz;
        historyPage = 1;
        loadImportHistory();
      },
    });
  } catch (err) {
    showToast(`Failed to load import history: ${err.message}`, "error");
  }
}

async function loadBlocklist() {
  const bEl = document.getElementById("blocklist-list");
  const pgEl = document.getElementById("blocklist-pagination");
  try {
    const offset = (blocklistPage - 1) * blocklistPageSize;
    const { data: blocklist, headers } = await apiWithHeaders(
      `/api/v1/blocklist?limit=${blocklistPageSize}&offset=${offset}`
    );
    const total = Number(headers.get("X-Total-Count") || blocklist.length) || 0;
    const totalPages = Math.max(1, Math.ceil(total / blocklistPageSize));
    if (blocklistPage > totalPages) {
      blocklistPage = totalPages;
      return loadBlocklist();
    }
    bEl.innerHTML = blocklist.length
      ? `<table><thead><tr><th>Release</th><th>Protocol</th><th>Reason</th><th>Created</th><th>Action</th></tr></thead><tbody>${blocklist
          .map(
            (b) =>
              `<tr><td>${escapeHtml(b.release_title)}</td><td>${escapeHtml(labelProtocol(b.protocol))}</td><td>${escapeHtml(b.reason)}</td><td>${escapeHtml(formatDate(b.created_at))}</td><td><button type="button" class="btn small danger" data-action="unblock" data-id="${b.id}">${ICONS.remove}<span>Delete</span></button></td></tr>`
          )
          .join("")}</tbody></table>`
      : `<p class="muted">Blocklist is empty.</p>`;
    renderPagination(pgEl, {
      page: blocklistPage,
      pageSize: blocklistPageSize,
      total,
      onPageChange: (p) => {
        blocklistPage = p;
        loadBlocklist();
      },
      onPageSizeChange: (sz) => {
        blocklistPageSize = sz;
        blocklistPage = 1;
        loadBlocklist();
      },
    });
  } catch (err) {
    showToast(`Failed to load blocklist: ${err.message}`, "error");
  }
}

async function runSchedulerJob(job, btn) {
  await withButtonSpinner(btn, async () => {
    try {
      const res = await api(`/api/v1/scheduler/run/${encodeURIComponent(job)}`, {
        method: "POST",
      });
      const hasErrors = Array.isArray(res.errors) && res.errors.length > 0;
      showToast(
        `${labelJob(job)}: ${summarizeJobResult(job, res)}`,
        hasErrors ? "error" : "success"
      );
      await Promise.allSettled([
        loadSchedulerStatus(),
        loadSeries(),
        ...(activeTab === "automation" || activeTab === "settings" ? [loadSystemStatusSections()] : []),
        ...(activeTab === "downloads" ? [loadDownloadsSection()] : []),
      ]);
    } catch (err) {
      showToast(`${labelJob(job)} failed: ${err.message}`, "error");
    }
  });
}

// Sidebar navigation & mobile drawer
const sidebar = document.getElementById("sidebar");
const sidebarBackdrop = document.getElementById("sidebar-backdrop");
const sidebarToggleBtn = document.getElementById("sidebar-toggle-btn");
function closeSidebar({ restoreFocus = false } = {}) {
  sidebar.classList.remove("open");
  sidebarBackdrop.classList.add("hidden");
  sidebarToggleBtn.setAttribute("aria-expanded", "false");
  if (restoreFocus && sidebarToggleBtn && typeof sidebarToggleBtn.focus === "function") {
    sidebarToggleBtn.focus();
  }
}
sidebarToggleBtn.addEventListener("click", () => {
  const isOpen = sidebar.classList.toggle("open");
  sidebarBackdrop.classList.toggle("hidden", !isOpen);
  sidebarToggleBtn.setAttribute("aria-expanded", String(isOpen));
});
sidebarBackdrop.addEventListener("click", () => closeSidebar());
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") {
    closeDetailMoreMenu({ restoreFocus: true });
    closeLibraryMoreMenu({ restoreFocus: true });
    if (sidebar.classList.contains("open")) {
      closeSidebar({ restoreFocus: true });
    }
  }
});
const brandHomeLink = document.getElementById("brand-home-link");
if (brandHomeLink) {
  brandHomeLink.addEventListener("click", (e) => {
    e.preventDefault();
    const libBtn = document.getElementById("tab-btn-library");
    if (libBtn) libBtn.click();
    window.scrollTo({ top: 0, behavior: "smooth" });
  });
}

const historyNavGroup = document.getElementById("nav-group-history");
const historyNavToggle = document.getElementById("tab-btn-history");
function setHistoryNavOpen(open, { persist = true } = {}) {
  if (!historyNavGroup || !historyNavToggle) return;
  historyNavGroup.classList.toggle("is-open", open);
  historyNavToggle.setAttribute("aria-expanded", String(open));
  if (persist) storageSet("grimoirr_history_nav_open", open ? "true" : "false");
}
if (storageGet("grimoirr_history_nav_open") === "true") {
  setHistoryNavOpen(true, { persist: false });
}
historyNavToggle?.addEventListener("click", () => {
  const nextOpen = !historyNavGroup?.classList.contains("is-open");
  setHistoryNavOpen(nextOpen);
});

document.querySelectorAll(".nav-item[data-tab]").forEach((btn) => {
  btn.addEventListener("click", () => {
    const targetTab = btn.dataset.tab;
    document.querySelectorAll(".nav-item").forEach((b) => {
      b.classList.remove("active", "parent-active");
      b.removeAttribute("aria-current");
    });
    document.querySelectorAll(".panel").forEach((p) => p.classList.remove("active"));
    activeTab = targetTab;
    const activePanel = document.getElementById(`tab-${activeTab}`);
    if (activePanel) activePanel.classList.add("active");
    if (activeTab === "history-imports" || activeTab === "history-blocklist") {
      setHistoryNavOpen(true, { persist: false });
      document.getElementById("tab-btn-history")?.classList.add("parent-active");
      const subId = activeTab === "history-imports" ? "tab-btn-history-imports" : "tab-btn-history-blocklist";
      const subBtn = document.getElementById(subId);
      if (subBtn) {
        subBtn.classList.add("active");
        subBtn.setAttribute("aria-current", "page");
      }
    } else {
      btn.classList.add("active");
      btn.setAttribute("aria-current", "page");
    }
    if (activeTab === "history-imports") loadImportHistory();
    if (activeTab === "history-blocklist") loadBlocklist();
    if (activeTab === "downloads") loadDownloadsSection();
    if (activeTab === "automation" || activeTab === "settings") loadSystemStatusSections();
    closeSeriesDetail({ updateHash: true });
    closeSidebar();
  });
});

// Filters & Search
document.querySelectorAll("#library-list-view .chip[data-filter]").forEach((chip) => {
  chip.addEventListener("click", () => {
    document.querySelectorAll("#library-list-view .chip[data-filter]").forEach((c) => {
      c.classList.remove("active");
      c.setAttribute("aria-pressed", "false");
    });
    chip.classList.add("active");
    chip.setAttribute("aria-pressed", "true");
    currentFilter = chip.dataset.filter;
    loadSeries();
  });
});
const seriesSearchInput = document.getElementById("series-search-input");
const seriesSearchClear = document.getElementById("series-search-clear");
function syncSeriesSearchClear() {
  if (seriesSearchClear) {
    seriesSearchClear.classList.toggle("hidden", !seriesSearchInput.value.length);
  }
}
function clearSeriesSearch() {
  seriesSearchInput.value = "";
  currentSearchText = "";
  syncSeriesSearchClear();
  renderSeriesList();
  seriesSearchInput.focus();
}
seriesSearchInput.addEventListener("input", (e) => {
  currentSearchText = e.target.value;
  syncSeriesSearchClear();
  renderSeriesList();
});
seriesSearchInput.addEventListener("keydown", (e) => {
  if (e.key === "Escape" && seriesSearchInput.value) {
    e.preventDefault();
    clearSeriesSearch();
  }
});
seriesSearchClear?.addEventListener("click", clearSeriesSearch);
currentSearchText = seriesSearchInput.value;
syncSeriesSearchClear();
window.addEventListener("pageshow", () => {
  currentSearchText = seriesSearchInput.value;
  syncSeriesSearchClear();
});
document.getElementById("series-status-filter").addEventListener("change", (e) => {
  currentStatusFilter = e.target.value;
  renderSeriesList();
});

// Library Actions overflow menu
const libraryMoreTrigger = document.getElementById("library-more-trigger");
const libraryMorePopover = document.getElementById("library-more-popover");
libraryMoreTrigger?.addEventListener("click", () => {
  if (!libraryMorePopover) return;
  const nextOpen = libraryMorePopover.classList.toggle("hidden") === false;
  libraryMoreTrigger.setAttribute("aria-expanded", String(nextOpen));
});
libraryMorePopover?.addEventListener("click", (e) => {
  if (e.target.closest(".action-menu-item")) closeLibraryMoreMenu();
});

// Global delegated keyboard navigation & focusout for .action-menu popovers
document.addEventListener("keydown", (e) => {
  const menu = e.target.closest?.(".action-menu");
  if (!menu) return;
  const popover = menu.querySelector(".action-menu-popover");
  if (!popover || popover.classList.contains("hidden")) return;
  const items = Array.from(popover.querySelectorAll('[role="menuitem"]:not(:disabled)'));
  if (!items.length) return;
  const idx = items.indexOf(document.activeElement);
  if (e.key === "ArrowDown") {
    e.preventDefault();
    items[(idx + 1) % items.length].focus();
  } else if (e.key === "ArrowUp") {
    e.preventDefault();
    items[(idx - 1 + items.length) % items.length].focus();
  } else if (e.key === "Home") {
    e.preventDefault();
    items[0].focus();
  } else if (e.key === "End") {
    e.preventDefault();
    items[items.length - 1].focus();
  }
});
document.addEventListener("focusout", (e) => {
  const menu = e.target.closest?.(".action-menu");
  if (!menu) return;
  if (!menu.contains(e.relatedTarget)) {
    closeDetailMoreMenu();
    closeLibraryMoreMenu();
  }
});

// Global delegated scheduler run buttons (library toolbar + system tab)
document.addEventListener("click", (e) => {
  if (!e.target.closest(".action-menu")) {
    closeDetailMoreMenu();
    closeLibraryMoreMenu();
  }
  const jobBtn = e.target.closest("button[data-run-job]");
  if (jobBtn) {
    const inLibMenu = Boolean(jobBtn.closest("#library-more-popover"));
    const spinnerBtn = inLibMenu ? libraryMoreTrigger || jobBtn : jobBtn;
    if (inLibMenu) closeLibraryMoreMenu();
    runSchedulerJob(jobBtn.dataset.runJob, spinnerBtn);
  }
});

// Section refresh buttons
document.getElementById("refresh-downloads-btn").addEventListener("click", (e) => {
  withButtonSpinner(e.currentTarget, loadDownloadsSection);
});
document.getElementById("downloads-show-all")?.addEventListener("change", () => {
  loadDownloadsSection();
});
document.getElementById("refresh-automation-btn").addEventListener("click", (e) => {
  withButtonSpinner(e.currentTarget, loadSystemStatusSections);
});
document.getElementById("refresh-settings-btn").addEventListener("click", (e) => {
  withButtonSpinner(e.currentTarget, () => loadSystemStatusSections({ refreshPaths: true }));
});

const SETTINGS_SECTIONS = {
  prowlarr: {
    title: "Prowlarr Settings",
    fields: [
      { name: "prowlarr_url", label: "Prowlarr URL", placeholder: "http://prowlarr:9696" },
      { name: "prowlarr_api_key", label: "Prowlarr API Key", type: "password", secret: true },
    ],
  },
  sabnzbd: {
    title: "SABnzbd Settings",
    fields: [
      { name: "sabnzbd_url", label: "SABnzbd URL", placeholder: "https://sabnzbd:8080" },
      { name: "sabnzbd_api_key", label: "SABnzbd API Key", type: "password", secret: true },
      { name: "sabnzbd_category", label: "SABnzbd Category", placeholder: "comics" },
      { name: "sabnzbd_verify_ssl", label: "Verify SABnzbd SSL", type: "checkbox" },
    ],
  },
  transmission: {
    title: "Transmission Settings",
    fields: [
      { name: "transmission_url", label: "Transmission URL", placeholder: "http://transmission:9091/transmission/rpc" },
      { name: "transmission_username", label: "Transmission User" },
      { name: "transmission_password", label: "Transmission Password", type: "password", secret: true },
      { name: "transmission_labels", label: "Transmission Labels", placeholder: "comics,manga" },
    ],
  },
  komga: {
    title: "Komga Settings",
    fields: [
      { name: "komga_url", label: "Komga URL", placeholder: "http://komga:25600" },
      { name: "komga_external_url", label: "Komga Public URL (for browser links)", placeholder: "https://komga.example.com" },
      { name: "komga_api_key", label: "Komga API Key", type: "password", secret: true },
    ],
  },
  anilist: {
    title: "AniList Settings",
    fields: [
      { name: "anilist_token", label: "AniList Token", type: "password", secret: true },
    ],
  },
  comicvine: {
    title: "ComicVine Settings",
    fields: [
      { name: "comicvine_api_key", label: "ComicVine API Key", type: "password", secret: true },
    ],
  },
  telegram: {
    title: "Telegram Settings",
    fields: [
      { name: "telegram_enabled", label: "Enable Telegram notifications", type: "checkbox" },
      { name: "telegram_notify_on_grab", label: "Notify on release grab", type: "checkbox", subOption: true },
      { name: "telegram_notify_on_import", label: "Notify on volume import", type: "checkbox", subOption: true },
      { name: "telegram_bot_token", label: "Telegram Bot Token", type: "password", secret: true },
      { name: "telegram_chat_id", label: "Telegram Chat ID", placeholder: "123456789" },
      { name: "grimoirr_external_url", label: "Grimoirr Public URL (for Telegram links)", placeholder: "https://grimoirr.example.com" },
    ],
  },
  paths: {
    title: "Storage Paths",
    fields: [
      { name: "comics_root", label: "Comics Root", required: true },
      { name: "manga_root", label: "Manga Root", required: true },
      { name: "sabnzbd_download_dir", label: "SABnzbd Download Dir", required: true },
      { name: "transmission_download_dir", label: "Transmission Download Dir", required: true },
    ],
  },
};

function closeSettingsModal() {
  settingsModalRequestId += 1;
  const dialog = document.getElementById("settings-modal");
  if (dialog && dialog.open) dialog.close();
  activeSettingsSection = null;
  if (settingsPrevFocus && typeof settingsPrevFocus.focus === "function" && settingsPrevFocus.isConnected) {
    settingsPrevFocus.focus();
  }
  settingsPrevFocus = null;
}

async function openSettingsModal(sectionKey, triggerBtn = null) {
  const section = SETTINGS_SECTIONS[sectionKey];
  const dialog = document.getElementById("settings-modal");
  const titleEl = document.getElementById("settings-modal-title");
  const fieldsEl = document.getElementById("settings-modal-fields");
  const hintEl = document.getElementById("settings-modal-hint");
  const saveBtn = document.getElementById("settings-modal-save");
  if (!section || !dialog || !titleEl || !fieldsEl) return;

  const requestId = ++settingsModalRequestId;
  settingsPrevFocus = triggerBtn || document.activeElement;
  activeSettingsSection = sectionKey;
  titleEl.textContent = section.title;
  const hasSecret = section.fields.some((f) => f.secret);
  if (hintEl) hintEl.classList.toggle("hidden", !hasSecret);
  if (saveBtn) saveBtn.disabled = true;

  fieldsEl.innerHTML = `<div class="loading-row">${ICONS.spinner}<span>Loading settings…</span></div>`;
  if (!dialog.open && typeof dialog.showModal === "function") dialog.showModal();

  try {
    const cfg = await api("/api/v1/system/config");
    if (requestId !== settingsModalRequestId || !dialog.open || activeSettingsSection !== sectionKey) {
      return;
    }
    fieldsEl.innerHTML = section.fields
      .map((f) => {
        if (f.type === "checkbox") {
          const subCls = f.subOption ? " is-sub-option" : "";
          return `<label class="checkbox-row${subCls}"><input name="${escapeHtml(f.name)}" type="checkbox"${cfg[f.name] ? " checked" : ""} /> ${escapeHtml(f.label)}</label>`;
        }
        if (f.secret) {
          const ph = cfg[`has_${f.name}`]
            ? "•••••••• (configured — leave blank to keep)"
            : "Not set";
          return `<label>${escapeHtml(f.label)} <input name="${escapeHtml(f.name)}" type="password" autocomplete="off" placeholder="${escapeHtml(ph)}" /></label>`;
        }
        return `<label>${escapeHtml(f.label)} <input name="${escapeHtml(f.name)}" value="${escapeHtml(cfg[f.name] ?? "")}" placeholder="${escapeHtml(f.placeholder || "")}"${f.required ? " required" : ""} /></label>`;
      })
      .join("");
    if (sectionKey === "telegram") {
      const masterCb = fieldsEl.querySelector('input[name="telegram_enabled"]');
      const syncTelegramDeps = () => {
        const disabled = !masterCb?.checked;
        for (const name of ["telegram_notify_on_grab", "telegram_notify_on_import"]) {
          const subCb = fieldsEl.querySelector(`input[name="${name}"]`);
          if (subCb) {
            subCb.disabled = disabled;
            subCb.closest(".checkbox-row")?.classList.toggle("is-disabled", disabled);
          }
        }
      };
      syncTelegramDeps();
      masterCb?.addEventListener("change", syncTelegramDeps);
    }
    if (saveBtn) saveBtn.disabled = false;
  } catch (err) {
    if (requestId !== settingsModalRequestId) return;
    closeSettingsModal();
    showToast(`Failed to load settings: ${err.message}`, "error");
  }
}

document.getElementById("integrations-list")?.addEventListener("click", (e) => {
  const btn = e.target.closest("button[data-edit-setting]");
  if (btn) openSettingsModal(btn.dataset.editSetting, btn);
});
document.getElementById("edit-paths-btn")?.addEventListener("click", (e) => {
  openSettingsModal("paths", e.currentTarget);
});

let namingModalRequestId = 0;
let namingPreviewRequestId = 0;
let namingPreviewAbortController = null;
let namingPrevFocus = null;
let renamePreviewRequestId = 0;
let renamePreviewAbortController = null;
let renamePreviewPrevFocus = null;
let detailAbortController = null;

function closeNamingModal() {
  namingModalRequestId += 1;
  namingPreviewRequestId += 1;
  if (namingPreviewAbortController) {
    namingPreviewAbortController.abort();
    namingPreviewAbortController = null;
  }
  const dialog = document.getElementById("naming-modal");
  if (dialog && dialog.open) dialog.close();
  if (namingPreviewTimer) {
    clearTimeout(namingPreviewTimer);
    namingPreviewTimer = null;
  }
  if (namingPrevFocus && typeof namingPrevFocus.focus === "function" && namingPrevFocus.isConnected) {
    namingPrevFocus.focus();
  }
  namingPrevFocus = null;
}

function renderNamingTokens(tokens) {
  const chipsEl = document.getElementById("nm-token-chips");
  if (!chipsEl || !Array.isArray(tokens)) return;
  namingTokensCache = tokens;
  chipsEl.innerHTML = tokens
    .map(
      (t) =>
        `<button type="button" class="token-chip" data-token="${escapeHtml(t.token)}" title="${escapeHtml(t.description)} (e.g. ${escapeHtml(t.example)})">${escapeHtml(t.token)}</button>`
    )
    .join("");
}

async function refreshNamingPreview() {
  const dialog = document.getElementById("naming-modal");
  const errEl = document.getElementById("nm-preview-error");
  const listEl = document.getElementById("nm-preview-list");
  const saveBtn = document.getElementById("naming-modal-save");
  if (!listEl || !errEl) return;
  if (namingPreviewAbortController) namingPreviewAbortController.abort();
  namingPreviewAbortController = new AbortController();
  const reqId = ++namingPreviewRequestId;
  const payload = {
    enabled: Boolean(document.getElementById("nm-enabled")?.checked),
    volume_format: document.getElementById("nm-volume-format")?.value || "",
    single_format: document.getElementById("nm-single-format")?.value || "",
    colon_replacement: document.getElementById("nm-colon-replacement")?.value || "smart",
  };
  try {
    const res = await api("/api/v1/system/naming/preview", {
      method: "POST",
      body: JSON.stringify(payload),
      signal: namingPreviewAbortController.signal,
    });
    if (reqId !== namingPreviewRequestId || (dialog && !dialog.open)) return;
    errEl.classList.add("hidden");
    errEl.textContent = "";
    if (saveBtn) saveBtn.disabled = false;
    if (!namingTokensCache.length && res.tokens) renderNamingTokens(res.tokens);
    listEl.innerHTML = (res.previews || [])
      .map(
        (p) => `<div class="naming-preview-row"><span class="badge">${escapeHtml(p.label)}</span><code>${escapeHtml(p.renamed)}</code></div>`
      )
      .join("");
  } catch (err) {
    if (err.name === "AbortError" || reqId !== namingPreviewRequestId || (dialog && !dialog.open)) {
      return;
    }
    errEl.textContent = err.message;
    errEl.classList.remove("hidden");
    listEl.innerHTML = "";
    if (saveBtn) saveBtn.disabled = true;
  }
}

function scheduleNamingPreview() {
  if (namingPreviewTimer) clearTimeout(namingPreviewTimer);
  namingPreviewTimer = setTimeout(refreshNamingPreview, 180);
}

async function openNamingModal(triggerBtn = null) {
  const dialog = document.getElementById("naming-modal");
  if (!dialog) return;
  namingPrevFocus = triggerBtn || document.activeElement;
  const reqId = ++namingModalRequestId;
  try {
    const cfg = await api("/api/v1/system/config");
    if (reqId !== namingModalRequestId) return;
    document.getElementById("nm-enabled").checked = cfg.rename_enabled !== false;
    document.getElementById("nm-volume-format").value = cfg.rename_volume_format || DEFAULT_VOLUME_FORMAT;
    document.getElementById("nm-single-format").value = cfg.rename_single_format || DEFAULT_SINGLE_FORMAT;
    document.getElementById("nm-colon-replacement").value = cfg.rename_colon_replacement || "smart";
    namingActiveInput = document.getElementById("nm-volume-format");
    if (!dialog.open && typeof dialog.showModal === "function") dialog.showModal();
    await refreshNamingPreview();
  } catch (err) {
    if (reqId !== namingModalRequestId) return;
    showToast(`Failed to load naming settings: ${err.message}`, "error");
  }
}

document.getElementById("edit-naming-btn")?.addEventListener("click", (e) => {
  const btn = e.currentTarget;
  withButtonSpinner(btn, () => openNamingModal(btn));
});
const namingModalEl = document.getElementById("naming-modal");
if (namingModalEl) {
  document.getElementById("naming-modal-cancel")?.addEventListener("click", closeNamingModal);
  namingModalEl.addEventListener("cancel", (ev) => {
    ev.preventDefault();
    closeNamingModal();
  });
  namingModalEl.addEventListener("click", (ev) => {
    if (ev.target === namingModalEl) closeNamingModal();
  });
  document.getElementById("naming-modal-reset")?.addEventListener("click", () => {
    document.getElementById("nm-enabled").checked = true;
    document.getElementById("nm-volume-format").value = DEFAULT_VOLUME_FORMAT;
    document.getElementById("nm-single-format").value = DEFAULT_SINGLE_FORMAT;
    document.getElementById("nm-colon-replacement").value = "smart";
    refreshNamingPreview();
  });
  for (const id of ["nm-volume-format", "nm-single-format"]) {
    const input = document.getElementById(id);
    input?.addEventListener("focus", () => { namingActiveInput = input; });
    input?.addEventListener("input", scheduleNamingPreview);
  }
  document.getElementById("nm-enabled")?.addEventListener("change", refreshNamingPreview);
  document.getElementById("nm-colon-replacement")?.addEventListener("change", refreshNamingPreview);
  document.getElementById("nm-token-chips")?.addEventListener("click", (e) => {
    const chip = e.target.closest("button[data-token]");
    if (!chip) return;
    const target = namingActiveInput || document.getElementById("nm-volume-format");
    if (!target) return;
    const tok = chip.dataset.token;
    const start = target.selectionStart ?? target.value.length;
    const end = target.selectionEnd ?? target.value.length;
    target.value = target.value.slice(0, start) + tok + target.value.slice(end);
    target.focus();
    const pos = start + tok.length;
    target.setSelectionRange(pos, pos);
    scheduleNamingPreview();
  });
}

document.getElementById("naming-modal-form")?.addEventListener("submit", async (e) => {
  e.preventDefault();
  const payload = {
    rename_enabled: Boolean(document.getElementById("nm-enabled").checked),
    rename_volume_format: document.getElementById("nm-volume-format").value.trim(),
    rename_single_format: document.getElementById("nm-single-format").value.trim(),
    rename_colon_replacement: document.getElementById("nm-colon-replacement").value,
  };
  const btn = document.getElementById("naming-modal-save");
  await withButtonSpinner(btn, async () => {
    try {
      await api("/api/v1/system/config", {
        method: "PATCH",
        body: JSON.stringify(payload),
      });
      closeNamingModal();
      showToast("File naming settings saved.", "success");
      await loadNamingSummary();
    } catch (err) {
      showToast(`Save failed: ${err.message}`, "error");
    }
  });
});

function closeRenamePreviewModal() {
  renamePreviewRequestId += 1;
  if (renamePreviewAbortController) {
    renamePreviewAbortController.abort();
    renamePreviewAbortController = null;
  }
  const dialog = document.getElementById("rename-preview-modal");
  if (dialog && dialog.open) dialog.close();
  pendingRenameSeriesId = null;
  if (
    renamePreviewPrevFocus &&
    typeof renamePreviewPrevFocus.focus === "function" &&
    renamePreviewPrevFocus.isConnected
  ) {
    renamePreviewPrevFocus.focus();
  }
  renamePreviewPrevFocus = null;
}

async function openRenamePreviewModal(seriesId, triggerBtn = null) {
  const dialog = document.getElementById("rename-preview-modal");
  const summaryEl = document.getElementById("rename-preview-summary");
  const tableEl = document.getElementById("rename-preview-table");
  if (!dialog || !summaryEl || !tableEl) return;
  if (renamePreviewAbortController) renamePreviewAbortController.abort();
  renamePreviewAbortController = new AbortController();
  const reqId = ++renamePreviewRequestId;
  renamePreviewPrevFocus = triggerBtn || document.activeElement;
  try {
    const res = await api(`/api/v1/series/${seriesId}/rename/preview`, {
      signal: renamePreviewAbortController.signal,
    });
    if (reqId !== renamePreviewRequestId || currentDetailSeriesId !== seriesId) return;
    if (!res.rename_enabled) {
      showToast("File renaming is disabled in Settings → File Naming.", "warning");
      return;
    }
    const changes = (res.items || []).filter((it) => it.changed);
    if (!changes.length) {
      showToast("All files already match the naming format.", "info");
      return;
    }
    pendingRenameSeriesId = seriesId;
    summaryEl.textContent = `${changes.length} file${changes.length === 1 ? "" : "s"} will be renamed on disk and in the database.`;
    tableEl.innerHTML = `<table class="rename-diff-table"><thead><tr><th>Current Filename</th><th>New Filename</th></tr></thead><tbody>${changes
      .map(
        (c) => `<tr><td class="muted"><code>${escapeHtml(c.current_filename)}</code></td><td><code>${escapeHtml(c.new_filename)}</code></td></tr>`
      )
      .join("")}</tbody></table>`;
    if (!dialog.open && typeof dialog.showModal === "function") dialog.showModal();
  } catch (err) {
    if (err.name === "AbortError" || reqId !== renamePreviewRequestId || currentDetailSeriesId !== seriesId) {
      return;
    }
    showToast(`Failed to preview renames: ${err.message}`, "error");
  }
}

const renamePreviewModalEl = document.getElementById("rename-preview-modal");
if (renamePreviewModalEl) {
  document.getElementById("rename-preview-cancel")?.addEventListener("click", closeRenamePreviewModal);
  renamePreviewModalEl.addEventListener("cancel", (ev) => {
    ev.preventDefault();
    closeRenamePreviewModal();
  });
  renamePreviewModalEl.addEventListener("click", (ev) => {
    if (ev.target === renamePreviewModalEl) closeRenamePreviewModal();
  });
  document.getElementById("rename-preview-confirm")?.addEventListener("click", async (e) => {
    const sid = pendingRenameSeriesId;
    if (!sid) return;
    await withButtonSpinner(e.currentTarget, async () => {
      try {
        const res = await api(`/api/v1/series/${sid}/rename`, { method: "POST" });
        closeRenamePreviewModal();
        const errSuffix = res.errors && res.errors.length ? ` (${res.errors.length} errors)` : "";
        showToast(`Renamed ${res.renamed} file${res.renamed === 1 ? "" : "s"}${errSuffix}.`, res.errors?.length ? "warning" : "success");
        await Promise.all([loadSeries(), openSeriesDetail(sid, { updateHash: false, preserveScroll: true })]);
      } catch (err) {
        showToast(`Rename failed: ${err.message}`, "error");
      }
    });
  });
}
const settingsModalEl = document.getElementById("settings-modal");
if (settingsModalEl) {
  document.getElementById("settings-modal-cancel")?.addEventListener("click", closeSettingsModal);
  settingsModalEl.addEventListener("cancel", (ev) => {
    ev.preventDefault();
    closeSettingsModal();
  });
  settingsModalEl.addEventListener("click", (ev) => {
    if (ev.target === settingsModalEl) closeSettingsModal();
  });
}
document.getElementById("settings-modal-form")?.addEventListener("submit", async (e) => {
  e.preventDefault();
  const section = SETTINGS_SECTIONS[activeSettingsSection];
  if (!section) return;
  const form = e.currentTarget;
  const payload = {};
  for (const f of section.fields) {
    const el = form.elements[f.name];
    if (!el) continue;
    if (f.type === "checkbox") {
      payload[f.name] = el.checked;
    } else if (f.secret) {
      const val = el.value.trim();
      if (val) payload[f.name] = val;
    } else {
      payload[f.name] = el.value.trim();
    }
  }
  const btn = document.getElementById("settings-modal-save");
  await withButtonSpinner(btn, async () => {
    try {
      await api("/api/v1/system/config", {
        method: "PATCH",
        body: JSON.stringify(payload),
      });
      closeSettingsModal();
      showToast(`${section.title} saved and applied live.`, "success");
      await loadSystemStatusSections();
    } catch (err) {
      showToast(`Save failed: ${err.message}`, "error");
    }
  });
});
document.getElementById("convert-pdf-toggle")?.addEventListener("change", async (e) => {
  const cb = e.currentTarget;
  const enabled = cb.checked;
  cb.disabled = true;
  try {
    await api("/api/v1/system/config", {
      method: "PATCH",
      body: JSON.stringify({ convert_pdf_to_cbz: enabled }),
    });
    showToast(
      enabled
        ? "PDF-to-CBZ conversion on import enabled."
        : "PDF-to-CBZ conversion on import disabled.",
      "success"
    );
  } catch (err) {
    cb.checked = !enabled;
    showToast(`Failed to update setting: ${err.message}`, "error");
  } finally {
    cb.disabled = false;
  }
});
document.getElementById("auto-remove-torrents-toggle").addEventListener("change", async (e) => {
  const cb = e.currentTarget;
  const enabled = cb.checked;
  cb.disabled = true;
  try {
    await api("/api/v1/scheduler/settings", {
      method: "PATCH",
      body: JSON.stringify({ remove_completed_torrents: enabled }),
    });
    showToast(
      enabled
        ? "Auto-remove completed Transmission torrents enabled."
        : "Auto-remove completed Transmission torrents disabled.",
      "success"
    );
  } catch (err) {
    cb.checked = !enabled;
    showToast(`Failed to update setting: ${err.message}`, "error");
  } finally {
    cb.disabled = false;
  }
});
document.getElementById("scheduler-jobs-list").addEventListener("click", async (e) => {
  const btn = e.target.closest("button[data-toggle-job]");
  if (!btn) return;
  const job = btn.dataset.toggleJob;
  const nextEnabled = btn.dataset.enabled !== "true";
  btn.disabled = true;
  try {
    await api(`/api/v1/scheduler/jobs/${encodeURIComponent(job)}`, {
      method: "PATCH",
      body: JSON.stringify({ enabled: nextEnabled }),
    });
    btn.dataset.enabled = String(nextEnabled);
    btn.setAttribute("aria-pressed", String(nextEnabled));
    btn.textContent = nextEnabled ? "Enabled" : "Paused";
    btn.classList.toggle("job-toggle-on", nextEnabled);
    btn.classList.toggle("job-toggle-off", !nextEnabled);
    showToast(
      `Scheduler job "${job}" ${nextEnabled ? "enabled" : "paused"}.`,
      "success"
    );
  } catch (err) {
    showToast(`Failed to toggle job "${job}": ${err.message}`, "error");
  } finally {
    btn.disabled = false;
  }
});
document.getElementById("test-telegram-btn").addEventListener("click", async (e) => {
  await withButtonSpinner(e.currentTarget, async () => {
    try {
      await api("/api/v1/notifications/test", { method: "POST" });
      showToast("Telegram test notification sent!", "success");
    } catch (err) {
      showToast(`Telegram test failed: ${err.message}`, "error");
    }
  });
});
document.getElementById("komga-scan-btn").addEventListener("click", async (e) => {
  await withButtonSpinner(e.currentTarget, async () => {
    try {
      const res = await api("/api/v1/komga/scan", { method: "POST" });
      showToast(`Komga scan triggered: ${(res.scanned_libraries || []).join(", ") || "none"}`, "success");
    } catch (err) {
      showToast(`Komga scan failed: ${err.message}`, "error");
    }
  });
});
document.getElementById("downloads-list").addEventListener("click", async (e) => {
  const btn = e.target.closest("button[data-dl-client]");
  if (!btn) return;
  const client = btn.dataset.dlClient;
  const id = btn.dataset.dlId;
  const name = btn.dataset.dlName || id;
  const progress = Number(btn.dataset.dlProgress) || 0;
  const isHistory = btn.dataset.dlHistory === "true";
  const keepFiles = client === "transmission" && progress >= 100;
  const msg = keepFiles
    ? `Remove completed torrent "${name}" from Transmission? Local files will be kept.`
    : client === "transmission"
      ? `Delete "${name}" from Transmission AND delete its local downloaded files?`
      : `Delete "${name}" from SABnzbd?`;
  const ok = await showConfirmModal({
    title: "Delete download",
    message: msg,
    confirmText: "Delete",
    danger: true,
  });
  if (!ok) return;
  btn.disabled = true;
  try {
    await api(
      `/api/v1/downloads/${encodeURIComponent(client)}/${encodeURIComponent(id)}?history=${isHistory}&delete_data=${keepFiles ? "false" : "true"}`,
      { method: "DELETE" }
    );
    showToast("Download deleted.", "success");
    await loadDownloadsSection();
  } catch (err) {
    showToast(`Delete failed: ${err.message}`, "error");
    btn.disabled = false;
  }
});

// Discover / Import Existing Library
const discoverBtn = document.getElementById("discover-btn");
const discoverPanel = document.getElementById("discover-panel");
const discoverList = document.getElementById("discover-list");
discoverBtn.addEventListener("click", async () => {
  const nowHidden = discoverPanel.classList.toggle("hidden");
  discoverBtn.setAttribute("aria-expanded", String(!nowHidden));
  if (nowHidden) return;
  discoverList.innerHTML = `<div class="loading-row">${ICONS.spinner}<span>Scanning library folders…</span></div>`;
  try {
    discoveredCache = await api("/api/v1/library/discover");
    discoverList.innerHTML = discoveredCache.length
      ? discoveredCache
          .map(
            (f, i) => `<label class="discover-row"><input type="checkbox" data-idx="${i}" checked /> <strong>${escapeHtml(f.folder_name)}</strong> <span class="muted">${escapeHtml(labelMediaType(f.media_type))} · ${f.archive_count} file(s)</span></label>`
          )
          .join("")
      : `<p class="muted">All library folders are already tracked!</p>`;
  } catch (err) {
    showToast(`Discovery failed: ${err.message}`, "error");
    discoverList.innerHTML = `<p class="status-bad">Could not discover folders.</p>`;
  }
});
document.getElementById("close-discover-btn").addEventListener("click", () => {
  discoverPanel.classList.add("hidden");
  discoverBtn.setAttribute("aria-expanded", "false");
});
document.getElementById("discover-select-all-btn").addEventListener("click", () => {
  discoverList.querySelectorAll("input[type='checkbox']").forEach((cb) => (cb.checked = true));
});
document.getElementById("discover-clear-btn").addEventListener("click", () => {
  discoverList.querySelectorAll("input[type='checkbox']").forEach((cb) => (cb.checked = false));
});
document.getElementById("discover-import-btn").addEventListener("click", async (e) => {
  const selected = [];
  const statusVal = document.getElementById("discover-status").value;
  const comicsProf = document.getElementById("discover-comics-profile").value;
  const mangaProf = document.getElementById("discover-manga-profile").value;
  discoverList.querySelectorAll("input[type='checkbox']:checked").forEach((cb) => {
    const f = discoveredCache[Number(cb.dataset.idx)];
    if (!f) return;
    selected.push({
      folder_name: f.folder_name,
      media_type: f.media_type,
      profile_id: f.media_type === "comics" ? comicsProf : mangaProf,
      status: statusVal,
    });
  });
  if (!selected.length) {
    showToast("Select at least one folder to import.", "error");
    return;
  }
  const btn = e.currentTarget;
  btn.disabled = true;
  try {
    const res = await api("/api/v1/library/import", {
      method: "POST",
      body: JSON.stringify({ items: selected }),
    });
    showToast(
      `Imported ${res.added.length} series (${res.volumes_added} volume(s) indexed, ${res.skipped.length} skipped).`,
      "success"
    );
    discoverPanel.classList.add("hidden");
    discoverBtn.setAttribute("aria-expanded", "false");
    await loadSeries();
  } catch (err) {
    showToast(`Bulk import failed: ${err.message}`, "error");
  } finally {
    btn.disabled = false;
  }
});

// Scan All
document.getElementById("scan-all-btn").addEventListener("click", async (e) => {
  const spinnerBtn = e.currentTarget.closest("#library-more-popover")
    ? document.getElementById("library-more-trigger") || e.currentTarget
    : e.currentTarget;
  await withButtonSpinner(spinnerBtn, async () => {
    try {
      const res = await api("/api/v1/library/scan-all", { method: "POST" });
      showToast(
        `Scanned ${res.series_scanned} series: ${res.files_discovered} found, ${res.files_added} added.`,
        "success"
      );
      await loadSeries();
    } catch (err) {
      showToast(`Scan all failed: ${err.message}`, "error");
    }
  });
});

// Mass Unmonitor Complete Series
document.getElementById("unmonitor-complete-btn")?.addEventListener("click", async (e) => {
  const spinnerBtn = e.currentTarget.closest("#library-more-popover")
    ? document.getElementById("library-more-trigger") || e.currentTarget
    : e.currentTarget;
  await withButtonSpinner(spinnerBtn, async () => {
    try {
      const res = await api("/api/v1/series/unmonitor-complete", { method: "POST" });
      if (res.unmonitored_count > 0) {
        showToast(`Unmonitored ${res.unmonitored_count} complete series.`, "success");
        await loadSeries();
      } else {
        showToast("No complete monitored series to unmonitor.", "info");
      }
    } catch (err) {
      showToast(`Unmonitor complete failed: ${err.message}`, "error");
    }
  });
});

// Tracker Sync & Export Modal (AniList import/export + Goodreads deduped CSV export)
const toggleAniBtn = document.getElementById("toggle-anilist-btn");
const trackerModal = document.getElementById("tracker-sync-modal");
const trackerErrorEl = document.getElementById("tracker-modal-error");
const anilistImportForm = document.getElementById("anilist-import-form");
const anilistExportForm = document.getElementById("anilist-export-form");
const goodreadsExportForm = document.getElementById("goodreads-export-form");
const anilistExportResultsEl = document.getElementById("anilist-export-results");
const goodreadsExportResultsEl = document.getElementById("goodreads-export-results");
const goodreadsDownloadBtn = document.getElementById("goodreads-download-csv-btn");
const GOODREADS_CSV_MAX_BYTES = 5 * 1024 * 1024;
let lastGoodreadsCsv = "";
let trackerPrevFocus = null;
let aniListExportInFlight = false;

function showTrackerError(msg) {
  if (!trackerErrorEl) return;
  if (!msg) {
    trackerErrorEl.textContent = "";
    trackerErrorEl.classList.add("hidden");
    return;
  }
  trackerErrorEl.textContent = msg;
  trackerErrorEl.classList.remove("hidden");
  trackerErrorEl.scrollIntoView({ block: "nearest" });
}

function syncAniListIdInputs(val) {
  const imp = document.getElementById("anilist-user-id");
  const exp = document.getElementById("anilist-export-user-id");
  if (imp && imp.value !== val) imp.value = val;
  if (exp && exp.value !== val) exp.value = val;
}

const savedAniId = storageGet("grimoirr_anilist_user_id");
if (savedAniId) syncAniListIdInputs(savedAniId);

function setTrackerMode(mode) {
  showTrackerError("");
  trackerModal?.querySelectorAll("[data-tracker-mode]").forEach((btn) => {
    const active = btn.dataset.trackerMode === mode;
    btn.classList.toggle("active", active);
    btn.setAttribute("aria-pressed", String(active));
  });
  trackerModal?.querySelectorAll("[data-tracker-pane]").forEach((pane) => {
    pane.classList.toggle("hidden", pane.dataset.trackerPane !== mode);
  });
}

function closeTrackerModal() {
  showTrackerError("");
  if (trackerModal && trackerModal.open) trackerModal.close();
  if (trackerPrevFocus && typeof trackerPrevFocus.focus === "function" && trackerPrevFocus.isConnected) {
    trackerPrevFocus.focus();
  }
  trackerPrevFocus = null;
}

function openTrackerModal(mode = "import-anilist") {
  if (!trackerModal) return;
  trackerPrevFocus = document.activeElement;
  setTrackerMode(mode);
  if (!trackerModal.open && typeof trackerModal.showModal === "function") {
    trackerModal.showModal();
  }
  const activeTab = trackerModal.querySelector(`[data-tracker-mode="${mode}"]`);
  if (activeTab && typeof activeTab.focus === "function") activeTab.focus();
}

function renderTrackerResultHtml({ heading, added = [], skipped = [], extra = [] }) {
  const parts = [`<div class="tracker-result-head"><strong>${escapeHtml(heading)}</strong></div>`];
  if (added.length) {
    parts.push(`<div class="tracker-result-group"><span class="status-ok">Added / Exported (${added.length})</span><ul>${added.map((it) => `<li>${escapeHtml(it.title || it)}</li>`).join("")}</ul></div>`);
  }
  if (skipped.length) {
    parts.push(`<div class="tracker-result-group"><span class="muted">Skipped existing (${skipped.length})</span><ul>${skipped.map((it) => `<li>${escapeHtml(it.title)} — <span class="muted">${escapeHtml(it.reason)}</span></li>`).join("")}</ul></div>`);
  }
  for (const block of extra) {
    if (block.items?.length) {
      parts.push(`<div class="tracker-result-group"><span class="${escapeHtml(block.cls || "muted")}">${escapeHtml(block.label)} (${block.items.length})</span><ul>${block.items.map((x) => `<li>${escapeHtml(x)}</li>`).join("")}</ul></div>`);
    }
  }
  return parts.join("");
}

function triggerCsvDownload(csvText, filename) {
  const blob = new Blob([csvText], { type: "text/csv;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

toggleAniBtn.addEventListener("click", () => openTrackerModal("import-anilist"));
document.getElementById("tracker-sync-modal-close")?.addEventListener("click", closeTrackerModal);
document.getElementById("settings-modal-close")?.addEventListener("click", closeSettingsModal);
document.getElementById("profile-modal-close")?.addEventListener("click", closeProfileModal);
document.getElementById("series-edit-modal-close")?.addEventListener("click", closeSeriesEditModal);
document.getElementById("naming-modal-close")?.addEventListener("click", closeNamingModal);
document.getElementById("rename-preview-close")?.addEventListener("click", closeRenamePreviewModal);
trackerModal?.addEventListener("cancel", (ev) => {
  ev.preventDefault();
  closeTrackerModal();
});
trackerModal?.addEventListener("click", (ev) => {
  if (ev.target === trackerModal) closeTrackerModal();
});
trackerModal?.querySelectorAll("[data-tracker-mode]").forEach((btn) => {
  btn.addEventListener("click", () => setTrackerMode(btn.dataset.trackerMode));
});

anilistImportForm.addEventListener("submit", async (e) => {
  e.preventDefault();
  showTrackerError("");
  const rawId = document.getElementById("anilist-user-id").value.trim();
  const body = {};
  if (rawId) {
    const userId = Number(rawId);
    if (!Number.isInteger(userId) || userId <= 0) {
      showTrackerError("AniList user ID must be a positive integer.");
      return;
    }
    storageSet("grimoirr_anilist_user_id", String(userId));
    syncAniListIdInputs(String(userId));
    body.user_id = userId;
  }
  const btn = document.getElementById("anilist-submit-btn");
  await withButtonSpinner(btn, async () => {
    try {
      const res = await api("/api/v1/sync/anilist", {
        method: "POST",
        body: JSON.stringify(body),
      });
      showToast(`AniList sync: ${res.added.length} added, ${res.existing.length} existing.`, "success");
      closeTrackerModal();
      await loadSeries();
    } catch (err) {
      showTrackerError(`AniList sync failed: ${err.message}`);
    }
  });
});

async function runAniListExport(dryRun, triggerBtn) {
  if (aniListExportInFlight) return;
  showTrackerError("");
  const rawId = document.getElementById("anilist-export-user-id").value.trim();
  const statusVal = document.getElementById("anilist-export-status").value;
  const body = { dry_run: dryRun };
  if (rawId) {
    const userId = Number(rawId);
    if (!Number.isInteger(userId) || userId <= 0) {
      showTrackerError("AniList user ID must be a positive integer.");
      return;
    }
    storageSet("grimoirr_anilist_user_id", String(userId));
    syncAniListIdInputs(String(userId));
    body.user_id = userId;
  }
  if (statusVal) body.status_filter = statusVal;
  const previewBtn = document.getElementById("anilist-export-preview-btn");
  const submitBtn = document.getElementById("anilist-export-submit-btn");
  aniListExportInFlight = true;
  if (previewBtn) previewBtn.disabled = true;
  if (submitBtn) submitBtn.disabled = true;
  await withButtonSpinner(triggerBtn, async () => {
    try {
      const res = await api("/api/v1/export/anilist", {
        method: "POST",
        body: JSON.stringify(body),
      });
      const label = dryRun ? "Preview (no changes written)" : "Export complete";
      const verb = dryRun ? "to add" : "added";
      anilistExportResultsEl.innerHTML = renderTrackerResultHtml({
        heading: `${label}: ${res.added.length} ${verb}, ${res.skipped_existing.length} skipped`,
        added: res.added,
        skipped: res.skipped_existing,
        extra: [
          { label: "Unmatched", items: res.unmatched, cls: "status-warn" },
          { label: "Errors", items: res.errors, cls: "status-bad" },
        ],
      });
      anilistExportResultsEl.classList.remove("hidden");
    } catch (err) {
      anilistExportResultsEl.innerHTML = "";
      anilistExportResultsEl.classList.add("hidden");
      showTrackerError(`AniList export failed: ${err.message}`);
    } finally {
      aniListExportInFlight = false;
      if (previewBtn) previewBtn.disabled = false;
      if (submitBtn) submitBtn.disabled = false;
    }
  });
}

document.getElementById("anilist-export-preview-btn")?.addEventListener("click", (ev) => {
  runAniListExport(true, ev.currentTarget);
});
anilistExportForm?.addEventListener("submit", (e) => {
  e.preventDefault();
  runAniListExport(false, document.getElementById("anilist-export-submit-btn"));
});

goodreadsDownloadBtn?.addEventListener("click", () => {
  if (!lastGoodreadsCsv) return;
  triggerCsvDownload(lastGoodreadsCsv, "grimoirr-goodreads-tbr.csv");
});

goodreadsExportForm?.addEventListener("submit", async (e) => {
  e.preventDefault();
  showTrackerError("");
  const statusVal = document.getElementById("goodreads-export-status").value;
  const csvFileInput = document.getElementById("goodreads-export-csv-file");
  const mediaTypes = [];
  if (document.getElementById("gr-type-comics")?.checked) mediaTypes.push("comics");
  if (document.getElementById("gr-type-manga")?.checked) mediaTypes.push("manga");
  if (!mediaTypes.length) {
    showTrackerError("Select at least one media type to export.");
    return;
  }
  const file = csvFileInput?.files?.[0];
  if (!file) {
    showTrackerError("Select your Goodreads library export CSV first.");
    return;
  }
  if (file.size > GOODREADS_CSV_MAX_BYTES) {
    showTrackerError("Goodreads CSV file exceeds 5 MB limit.");
    return;
  }
  const body = { media_types: mediaTypes };
  if (statusVal) body.status_filter = statusVal;

  const btn = document.getElementById("goodreads-export-submit-btn");
  await withButtonSpinner(btn, async () => {
    try {
      if (file) {
        body.existing_csv = await file.text();
      }
      const res = await api("/api/v1/export/goodreads", {
        method: "POST",
        body: JSON.stringify(body),
      });
      lastGoodreadsCsv = res.csv_content || "";
      goodreadsDownloadBtn?.classList.toggle("hidden", !lastGoodreadsCsv);
      const importLink =
        res.import_url && isSafeHttpUrl(res.import_url)
          ? `<p class="settings-hint"><a href="${escapeHtml(res.import_url)}" target="_blank" rel="noopener noreferrer">Open Goodreads CSV Import &rarr;</a></p>`
          : "";
      goodreadsExportResultsEl.innerHTML =
        renderTrackerResultHtml({
          heading: `Checked ${res.goodreads_library_count} Goodreads books: ${res.exported.length} new, ${res.skipped_existing.length} skipped`,
          added: res.exported,
          skipped: res.skipped_existing,
        }) + importLink;
      goodreadsExportResultsEl.classList.remove("hidden");
      if (lastGoodreadsCsv) {
        triggerCsvDownload(lastGoodreadsCsv, "grimoirr-goodreads-tbr.csv");
      }
    } catch (err) {
      lastGoodreadsCsv = "";
      goodreadsDownloadBtn?.classList.add("hidden");
      goodreadsExportResultsEl.innerHTML = "";
      goodreadsExportResultsEl.classList.add("hidden");
      showTrackerError(`Goodreads export failed: ${err.message}`);
    }
  });
});

// Series actions & inline edit
document.getElementById("series-list").addEventListener("click", (e) => {
  const actionBtn = e.target.closest("button[data-action]");
  if (actionBtn) {
    handleSeriesAction(actionBtn);
    return;
  }
  if (e.target.closest(".icon-actions, .card-drawer, button, a, input, select, textarea, label, form")) {
    return;
  }
  const card = e.target.closest(".series-card[data-series-id]");
  if (card) {
    openSeriesDetail(Number(card.dataset.seriesId));
  }
});
document.getElementById("series-list").addEventListener("keydown", (e) => {
  if (e.key !== "Enter" && e.key !== " ") return;
  const box = e.target.closest(".cover-box-btn[data-action='open-detail']");
  if (!box) return;
  e.preventDefault();
  openSeriesDetail(Number(box.dataset.id));
});

// Series detail view actions
document.getElementById("series-detail-view").addEventListener("change", (e) => {
  if (!currentDetailData) return;
  if (e.target.id === "vol-select-all") {
    const checked = e.target.checked;
    selectedVolumeNumbers.clear();
    if (checked) {
      for (const v of currentDetailData.volumes || []) selectedVolumeNumbers.add(v.volume_number);
    }
    e.currentTarget.querySelectorAll("input[data-select-vol]").forEach((cb) => {
      cb.checked = checked;
    });
    syncSelectAllStates(currentDetailData);
    renderDetailBulkBar(currentDetailData);
    return;
  }
  if (e.target.matches("input[data-select-vol]")) {
    const num = Number(e.target.dataset.selectVol);
    if (e.target.checked) selectedVolumeNumbers.add(num);
    else selectedVolumeNumbers.delete(num);
    syncSelectAllStates(currentDetailData);
    renderDetailBulkBar(currentDetailData);
    return;
  }
  if (e.target.id === "singles-select-all") {
    const checked = e.target.checked;
    selectedSingleIds.clear();
    if (checked) {
      for (const it of currentDetailData.singles || []) selectedSingleIds.add(it.file.id);
    }
    e.currentTarget.querySelectorAll("input[data-select-single]").forEach((cb) => {
      cb.checked = checked;
    });
    syncSelectAllStates(currentDetailData);
    renderDetailBulkBar(currentDetailData);
    return;
  }
  if (e.target.matches("input[data-select-single]")) {
    const fid = Number(e.target.dataset.selectSingle);
    if (e.target.checked) selectedSingleIds.add(fid);
    else selectedSingleIds.delete(fid);
    syncSelectAllStates(currentDetailData);
    renderDetailBulkBar(currentDetailData);
    return;
  }
  if (e.target.id === "unnumbered-select-all") {
    const checked = e.target.checked;
    selectedUnnumberedIds.clear();
    if (checked) {
      for (const f of currentDetailData.unnumbered_files || []) selectedUnnumberedIds.add(f.id);
    }
    e.currentTarget.querySelectorAll("input[data-select-unnumbered]").forEach((cb) => {
      cb.checked = checked;
    });
    syncSelectAllStates(currentDetailData);
    renderDetailBulkBar(currentDetailData);
    return;
  }
  if (e.target.matches("input[data-select-unnumbered]")) {
    const fid = Number(e.target.dataset.selectUnnumbered);
    if (e.target.checked) selectedUnnumberedIds.add(fid);
    else selectedUnnumberedIds.delete(fid);
    syncSelectAllStates(currentDetailData);
    renderDetailBulkBar(currentDetailData);
  }
});

document.getElementById("series-detail-view").addEventListener("click", async (e) => {
  const tabBtn = e.target.closest("button[data-detail-tab]");
  if (tabBtn && currentDetailData) {
    activeDetailFilesTab = tabBtn.dataset.detailTab;
    e.currentTarget.querySelectorAll("button[data-detail-tab]").forEach((b) => {
      const isAct = b.dataset.detailTab === activeDetailFilesTab;
      b.classList.toggle("active", isAct);
      b.setAttribute("aria-selected", String(isAct));
    });
    e.currentTarget.querySelectorAll("[data-detail-tabpanel]").forEach((p) => {
      p.classList.toggle("hidden", p.dataset.detailTabpanel !== activeDetailFilesTab);
    });
    renderDetailBulkBar(currentDetailData);
    return;
  }
  const btn = e.target.closest("button[data-detail-action], button[data-action]");
  if (!btn) return;
  if (btn.dataset.action === "grab" && currentDetailSeriesId) {
    btn.disabled = true;
    try {
      await api(`/api/v1/series/${currentDetailSeriesId}/grab`, {
        method: "POST",
        body: JSON.stringify({
          guid: btn.dataset.guid,
          indexer_id: Number(btn.dataset.indexerId),
          title: btn.dataset.title,
          protocol: btn.dataset.protocol || "usenet",
        }),
      });
      showToast(`Grabbed "${btn.dataset.title}" — marked downloading.`, "success");
      await Promise.all([loadSeries(), openSeriesDetail(currentDetailSeriesId, { updateHash: false, preserveScroll: true })]);
    } catch (err) {
      showToast(`Grab failed: ${err.message}`, "error");
      btn.disabled = false;
    }
    return;
  }
  const action = btn.dataset.detailAction;
  const id = currentDetailSeriesId;
  if (action === "toggle-more-menu") {
    const popover = document.getElementById("detail-more-popover");
    if (popover) {
      const nextOpen = popover.classList.toggle("hidden") === false;
      btn.setAttribute("aria-expanded", String(nextOpen));
    }
    return;
  }
  const inMoreMenu = Boolean(btn.closest(".action-menu-popover"));
  const spinnerBtn = inMoreMenu
    ? btn.closest(".action-menu")?.querySelector(".action-menu-trigger") || btn
    : btn;
  if (inMoreMenu) closeDetailMoreMenu();
  if (action === "back") {
    closeSeriesDetail();
    return;
  }
  if (!id) return;
  if (action === "toggle-monitor") {
    await toggleSeriesMonitoring(id, btn.dataset.status, btn);
    return;
  }
  if (action === "search-missing") {
    await withButtonSpinner(btn, async () => {
      try {
        const res = await api(`/api/v1/series/${id}/search-missing`, { method: "POST" });
        const grabbed = res.grabbed || [];
        const errors = res.errors || [];
        if (errors.length) {
          showToast(`Search Missing failed: ${errors.join(" | ")}`, "error");
        } else if (grabbed.length) {
          showToast(`Grabbed: ${grabbed.join(", ")}`, "success");
        } else {
          showToast("No missing releases grabbed.", "info");
        }
        await Promise.all([
          loadSeries(),
          openSeriesDetail(id, { updateHash: false, preserveScroll: true }),
        ]);
      } catch (err) {
        showToast(`Search Missing failed: ${err.message}`, "error");
      }
    });
    return;
  }
  if (action === "edit" && currentDetailData?.series) {
    openSeriesEditModal(currentDetailData.series, spinnerBtn);
    return;
  }
  if (action === "convert-pdfs") {
    const ok = await showConfirmModal({
      title: "Convert PDFs to CBZ",
      message: "Convert all PDF files in this series to CBZ and replace the original PDFs on disk?",
      confirmText: "Convert PDFs",
      returnFocusEl: spinnerBtn,
    });
    if (!ok) return;
    await withButtonSpinner(spinnerBtn, async () => {
      try {
        const res = await api(`/api/v1/series/${id}/convert-pdfs`, { method: "POST" });
        const failed = res.failed || [];
        if (res.converted > 0) {
          showToast(
            `Converted ${res.converted} PDF(s) to CBZ${failed.length ? ` (${failed.length} failed)` : ""}.`,
            failed.length ? "warning" : "success"
          );
        } else if (failed.length) {
          showToast(`PDF conversion failed: ${failed.join(" | ")}`, "error");
        } else {
          showToast("No PDF files found to convert.", "info");
        }
        await Promise.all([
          loadSeries(),
          openSeriesDetail(id, { updateHash: false, preserveScroll: true }),
        ]);
      } catch (err) {
        showToast(`Convert PDFs failed: ${err.message}`, "error");
      }
    });
    return;
  }
  if (action === "rename-files") {
    await withButtonSpinner(spinnerBtn, () => openRenamePreviewModal(id, spinnerBtn));
    return;
  }
  if (action === "toggle-synopsis") {
    const p = btn.closest(".detail-synopsis");
    if (!p) return;
    const expanded = p.dataset.expanded === "true";
    p.dataset.expanded = String(!expanded);
    btn.setAttribute("aria-expanded", String(!expanded));
    const span = p.querySelector(".synopsis-text");
    if (span) span.textContent = expanded ? p.dataset.short : p.dataset.full;
    btn.textContent = expanded ? "Show more" : "Show less";
    return;
  }
  if (action === "refresh-metadata") {
    await withButtonSpinner(spinnerBtn, async () => {
      try {
        await api(`/api/v1/series/${id}/metadata/refresh`, { method: "POST" });
        showToast("Metadata refreshed.", "success");
        await Promise.all([loadSeries(), openSeriesDetail(id, { updateHash: false, preserveScroll: true })]);
      } catch (err) {
        showToast(`Metadata refresh failed: ${err.message}`, "error");
      }
    });
    return;
  }
  if (action === "scan") {
    await withButtonSpinner(btn, async () => {
      try {
        const res = await api(`/api/v1/series/${id}/scan`, { method: "POST" });
        showToast(
          `Scan complete: ${res.scanned_files} found, ${res.added_files} added (${res.total_volumes_owned} total).`,
          "success"
        );
        await Promise.all([loadSeries(), openSeriesDetail(id, { updateHash: false, preserveScroll: true })]);
      } catch (err) {
        showToast(`Scan failed: ${err.message}`, "error");
      }
    });
    return;
  }
  if (action === "search") {
    const title = currentDetailData?.series?.title || `Series #${id}`;
    const { requestId, signal } = openSearchModal(`${title} — Search`, "Searching Prowlarr…", btn);
    await withButtonSpinner(btn, async () => {
      try {
        const results = await api(`/api/v1/series/${id}/search`, { method: "POST", signal });
        if (requestId !== searchModalState.requestId) return;
        renderSearchModalResults(id, results, `${title} — Results`, false);
        if (!results.length) showToast("No releases found.", "info");
      } catch (err) {
        if (err.name === "AbortError" || requestId !== searchModalState.requestId) return;
        closeSearchModal();
        showToast(`Search failed: ${err.message}`, "error");
      }
    });
    return;
  }
  if (action === "search-volume") {
    const volNum = Number(btn.dataset.volumeNumber);
    const pad = String(volNum).padStart(2, "0");
    const { requestId, signal } = openSearchModal(
      `Vol. ${pad} Search`,
      `Searching Prowlarr for Vol. ${pad}…`,
      btn
    );
    await withButtonSpinner(btn, async () => {
      try {
        const results = await api(`/api/v1/series/${id}/search?volume=${volNum}`, {
          method: "POST",
          signal,
        });
        if (requestId !== searchModalState.requestId) return;
        renderSearchModalResults(id, results, `Vol. ${pad} Results`, false);
        if (!results.length) showToast(`No releases found for Vol. ${pad}.`, "info");
      } catch (err) {
        if (err.name === "AbortError" || requestId !== searchModalState.requestId) return;
        closeSearchModal();
        showToast(`Search failed: ${err.message}`, "error");
      }
    });
    return;
  }
  if (action === "remove") {
    const title = btn.dataset.title || `series #${id}`;
    const folder = btn.dataset.folder || "";
    const res = await showConfirmModal({
      title: "Remove series",
      message: `Remove "${title}" from Grimoirr tracking?`,
      confirmText: "Remove",
      danger: true,
      returnFocusEl: spinnerBtn,
      checkboxLabel: folder
        ? `Also permanently delete folder "${folder}" and all files on disk`
        : "Also permanently delete series folder and all files on disk",
    });
    if (!res.confirmed) return;
    await withButtonSpinner(spinnerBtn, async () => {
      try {
        await api(`/api/v1/series/${id}?delete_files=${res.checked ? "true" : "false"}`, {
          method: "DELETE",
        });
        showToast(
          res.checked ? `Removed "${title}" and deleted files on disk.` : `Removed "${title}".`,
          "success"
        );
        closeSeriesDetail();
        await loadSeries();
      } catch (err) {
        showToast(`Remove failed: ${err.message}`, "error");
      }
    });
    return;
  }
  if (action === "toggle-vol-monitor") {
    const volNum = Number(btn.dataset.volumeNumber);
    const nextMonitored = btn.dataset.monitored !== "true";
    btn.disabled = true;
    try {
      await api(`/api/v1/series/${id}/volumes/${volNum}/monitor`, {
        method: "PATCH",
        body: JSON.stringify({ monitored: nextMonitored }),
      });
      btn.dataset.monitored = String(nextMonitored);
      btn.setAttribute("aria-pressed", String(nextMonitored));
      btn.classList.toggle("is-monitored", nextMonitored);
      btn.innerHTML = nextMonitored ? ICONS.bookmarkOn : ICONS.bookmarkOff;
      btn.title = nextMonitored
        ? "Monitored: click to unmonitor"
        : "Unmonitored: click to monitor";
      btn.setAttribute(
        "aria-label",
        `${nextMonitored ? "Unmonitor" : "Monitor"} Volume ${volNum}`
      );
      if (currentDetailData && Array.isArray(currentDetailData.volumes)) {
        const entry = currentDetailData.volumes.find((v) => v.volume_number === volNum);
        if (entry) entry.monitored = nextMonitored;
      }
      showToast(
        `Vol. ${String(volNum).padStart(2, "0")} ${nextMonitored ? "monitored" : "unmonitored"}.`,
        "success"
      );
    } catch (err) {
      showToast(`Monitor update failed: ${err.message}`, "error");
    } finally {
      btn.disabled = false;
    }
    return;
  }
  if (action === "delete-volume") {
    const volId = Number(btn.dataset.volumeId);
    const filename = btn.dataset.filename || `volume #${volId}`;
    const ok = await showConfirmModal({
      title: "Delete volume file",
      message: `Permanently delete "${filename}" from disk and remove it from Grimoirr? This cannot be undone.`,
      confirmText: "Delete",
      danger: true,
    });
    if (!ok) {
      return;
    }
    btn.disabled = true;
    try {
      await api(`/api/v1/series/${id}/volumes/${volId}?delete_file=true`, {
        method: "DELETE",
      });
      showToast(`Deleted "${filename}".`, "success");
      await Promise.all([loadSeries(), openSeriesDetail(id, { updateHash: false, preserveScroll: true })]);
    } catch (err) {
      showToast(`Delete failed: ${err.message}`, "error");
      btn.disabled = false;
    }
    return;
  }
  if (action === "bulk-clear") {
    if (activeDetailFilesTab === "volumes") {
      selectedVolumeNumbers.clear();
      document.querySelectorAll("input[data-select-vol], #vol-select-all").forEach((cb) => {
        cb.checked = false;
      });
    } else if (activeDetailFilesTab === "singles") {
      selectedSingleIds.clear();
      document.querySelectorAll("input[data-select-single], #singles-select-all").forEach((cb) => {
        cb.checked = false;
      });
    } else {
      selectedUnnumberedIds.clear();
      document.querySelectorAll("input[data-select-unnumbered], #unnumbered-select-all").forEach((cb) => {
        cb.checked = false;
      });
    }
    if (currentDetailData) {
      syncSelectAllStates(currentDetailData);
      renderDetailBulkBar(currentDetailData);
    }
    return;
  }
  if (action === "bulk-monitor-on" || action === "bulk-monitor-off") {
    const nums = [...selectedVolumeNumbers];
    if (!nums.length) return;
    const monitored = action === "bulk-monitor-on";
    await withButtonSpinner(btn, async () => {
      try {
        for (let i = 0; i < nums.length; i += 500) {
          await api(`/api/v1/series/${id}/volumes/bulk-monitor`, {
            method: "POST",
            body: JSON.stringify({ volume_numbers: nums.slice(i, i + 500), monitored }),
          });
        }
        selectedVolumeNumbers.clear();
        showToast(
          `${monitored ? "Monitored" : "Unmonitored"} ${nums.length} volume(s).`,
          "success"
        );
        await openSeriesDetail(id, { updateHash: false, preserveScroll: true });
      } catch (err) {
        showToast(`Bulk monitor failed: ${err.message}`, "error");
      }
    });
    return;
  }
  if (action === "bulk-convert-pdfs") {
    let pdfIds = [];
    if (activeDetailFilesTab === "volumes" && currentDetailData) {
      const idSet = new Set();
      for (const v of currentDetailData.volumes || []) {
        if (selectedVolumeNumbers.has(v.volume_number) && v.files?.length) {
          for (const f of v.files) {
            if (isPdfFile(f)) idSet.add(f.id);
          }
        }
      }
      pdfIds = [...idSet];
    } else if (activeDetailFilesTab === "singles" && currentDetailData) {
      pdfIds = (currentDetailData.singles || [])
        .filter((it) => selectedSingleIds.has(it.file.id) && isPdfFile(it.file))
        .map((it) => it.file.id);
    } else if (currentDetailData) {
      pdfIds = (currentDetailData.unnumbered_files || [])
        .filter((f) => selectedUnnumberedIds.has(f.id) && isPdfFile(f))
        .map((f) => f.id);
    }
    if (!pdfIds.length) return;
    const sourceTab = activeDetailFilesTab;
    const ok = await showConfirmModal({
      title: "Convert selected PDFs",
      message: `Convert ${pdfIds.length} selected PDF file(s) to CBZ and replace the original PDFs on disk?`,
      confirmText: `Convert (${pdfIds.length})`,
    });
    if (!ok) return;
    await withButtonSpinner(btn, async () => {
      try {
        let converted = 0;
        const failed = [];
        for (let i = 0; i < pdfIds.length; i += 500) {
          const res = await api(`/api/v1/series/${id}/convert-pdfs`, {
            method: "POST",
            body: JSON.stringify({ volume_ids: pdfIds.slice(i, i + 500) }),
          });
          converted += res.converted || 0;
          if (res.failed?.length) failed.push(...res.failed);
        }
        if (sourceTab === "volumes") selectedVolumeNumbers.clear();
        else if (sourceTab === "singles") selectedSingleIds.clear();
        else selectedUnnumberedIds.clear();
        if (converted > 0) {
          showToast(
            `Converted ${converted} PDF(s) to CBZ${failed.length ? ` (${failed.length} failed)` : ""}.`,
            failed.length ? "warning" : "success"
          );
        } else if (failed.length) {
          showToast(`PDF conversion failed: ${failed.join(" | ")}`, "error");
        } else {
          showToast("No PDF files found to convert.", "info");
        }
        await Promise.all([
          loadSeries(),
          openSeriesDetail(id, { updateHash: false, preserveScroll: true }),
        ]);
      } catch (err) {
        showToast(`Convert PDFs failed: ${err.message}`, "error");
      }
    });
    return;
  }
  if (action === "bulk-delete-volumes" || action === "bulk-delete-singles" || action === "bulk-delete-unnumbered") {
    let ids = [];
    if (action === "bulk-delete-volumes" && currentDetailData) {
      const idSet = new Set();
      for (const v of currentDetailData.volumes || []) {
        if (selectedVolumeNumbers.has(v.volume_number) && v.files?.length) {
          for (const f of v.files) idSet.add(f.id);
        }
      }
      ids = [...idSet];
    } else if (action === "bulk-delete-singles") {
      ids = [...selectedSingleIds];
    } else {
      ids = [...selectedUnnumberedIds];
    }
    if (!ids.length) return;
    const ok = await showConfirmModal({
      title: "Delete selected files",
      message: `Permanently delete ${ids.length} selected file(s) from disk and remove them from Grimoirr? This cannot be undone.`,
      confirmText: `Delete (${ids.length})`,
      danger: true,
    });
    if (!ok) return;
    await withButtonSpinner(btn, async () => {
      try {
        let totalDeleted = 0;
        for (let i = 0; i < ids.length; i += 500) {
          const res = await api(`/api/v1/series/${id}/volumes/bulk-delete`, {
            method: "POST",
            body: JSON.stringify({ volume_ids: ids.slice(i, i + 500), delete_file: true }),
          });
          totalDeleted += res.deleted || 0;
        }
        if (action === "bulk-delete-volumes") selectedVolumeNumbers.clear();
        else if (action === "bulk-delete-singles") selectedSingleIds.clear();
        else selectedUnnumberedIds.clear();
        showToast(`Deleted ${totalDeleted} file(s).`, "success");
        await Promise.all([
          loadSeries(),
          openSeriesDetail(id, { updateHash: false, preserveScroll: true }),
        ]);
      } catch (err) {
        showToast(`Bulk delete failed: ${err.message}`, "error");
      }
    });
  }
});

window.addEventListener("hashchange", syncRouteFromHash);

// Series Edit Modal
let seriesEditModalState = { id: null, prevFocus: null };
const seriesEditModalEl = document.getElementById("series-edit-modal");
const seriesEditModalForm = document.getElementById("series-edit-modal-form");

function closeSeriesEditModal() {
  if (seriesEditModalEl?.open) seriesEditModalEl.close();
  const prev = seriesEditModalState.prevFocus;
  seriesEditModalState = { id: null, prevFocus: null };
  if (prev && typeof prev.focus === "function" && prev.isConnected) prev.focus();
}

function openSeriesEditModal(series, triggerBtn = null) {
  if (!seriesEditModalEl || !seriesEditModalForm) return;
  seriesEditModalState = { id: series.id, prevFocus: triggerBtn || document.activeElement };
  document.getElementById("series-edit-modal-title").textContent = `Edit — ${series.title}`;
  const compatible = profilesCache.filter((p) => p.media_type === series.media_type);
  const sel = document.getElementById("sem-profile");
  sel.innerHTML = compatible
    .map(
      (p) =>
        `<option value="${escapeHtml(p.id)}"${p.id === series.profile_id ? " selected" : ""}>${escapeHtml(p.name)}</option>`
    )
    .join("");
  document.getElementById("sem-folder").value = series.folder_name || "";
  if (!seriesEditModalEl.open) seriesEditModalEl.showModal();
}

if (seriesEditModalEl) {
  document.getElementById("series-edit-modal-cancel")?.addEventListener("click", closeSeriesEditModal);
  seriesEditModalEl.addEventListener("cancel", (ev) => {
    ev.preventDefault();
    closeSeriesEditModal();
  });
  seriesEditModalEl.addEventListener("click", (ev) => {
    if (ev.target === seriesEditModalEl) closeSeriesEditModal();
  });
}

seriesEditModalForm?.addEventListener("submit", async (e) => {
  e.preventDefault();
  const id = seriesEditModalState.id;
  if (!id) return;
  const submitBtn = document.getElementById("series-edit-modal-save");
  if (submitBtn) submitBtn.disabled = true;
  const payload = {
    profile_id: document.getElementById("sem-profile").value,
    folder_name: document.getElementById("sem-folder").value.trim() || null,
  };
  try {
    await api(`/api/v1/series/${id}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    });
    showToast("Series updated.", "success");
    closeSeriesEditModal();
    await loadSeries();
    if (currentDetailSeriesId === id) {
      await openSeriesDetail(id, { updateHash: false, preserveScroll: true });
    }
  } catch (err) {
    showToast(`Update failed: ${err.message}`, "error");
  } finally {
    if (submitBtn) submitBtn.disabled = false;
  }
});

// Blocklist delete & history refresh
document.getElementById("blocklist-list").addEventListener("click", async (e) => {
  const btn = e.target.closest("button[data-action='unblock']");
  if (!btn) return;
  const id = Number(btn.dataset.id);
  btn.disabled = true;
  try {
    await api(`/api/v1/blocklist/${id}`, { method: "DELETE" });
    showToast("Removed blocklist entry.", "success");
    await loadBlocklist();
  } catch (err) {
    showToast(`Failed to delete entry: ${err.message}`, "error");
    btn.disabled = false;
  }
});
document.getElementById("refresh-history-imports-btn")?.addEventListener("click", (e) => {
  withButtonSpinner(e.currentTarget, loadImportHistory);
});
document.getElementById("refresh-history-blocklist-btn")?.addEventListener("click", (e) => {
  withButtonSpinner(e.currentTarget, loadBlocklist);
});

// Add Series search-first page
document.getElementById("toggle-add-btn").addEventListener("click", () => {
  openAddSeriesView();
});
const addSeriesView = document.getElementById("add-series-view");
addSeriesView.addEventListener("click", (e) => {
  const typeChip = e.target.closest("button[data-add-type]");
  if (typeChip) {
    addSearchType = typeChip.dataset.addType;
    addSearchResults = [];
    addSeriesView.querySelectorAll("button[data-add-type]").forEach((c) => {
      const active = c.dataset.addType === addSearchType;
      c.classList.toggle("active", active);
      c.setAttribute("aria-pressed", String(active));
    });
    const input = document.getElementById("add-search-input");
    if (input) {
      input.placeholder = `Search ${addSearchType === "manga" ? "AniList" : "ComicVine"} by title…`;
      input.focus();
    }
    const resEl = document.getElementById("add-search-results");
    if (resEl) {
      resEl.innerHTML = `<div class="card empty-state"><p class="muted">Search by title above to browse results from ${addSearchType === "manga" ? "AniList" : "ComicVine"}.</p></div>`;
    }
    const mtEl = document.getElementById("manual-series-type");
    if (mtEl) {
      mtEl.value = addSearchType;
      syncProfileOptionsForType();
    }
    return;
  }
  const manualToggle = e.target.closest("#toggle-manual-add-btn");
  if (manualToggle) {
    const mf = document.getElementById("manual-add-form");
    if (mf) {
      const hidden = mf.classList.toggle("hidden");
      manualToggle.setAttribute("aria-expanded", String(!hidden));
    }
    return;
  }
  const btn = e.target.closest("button[data-add-action]");
  if (!btn) return;
  const action = btn.dataset.addAction;
  if (action === "back") {
    closeSeriesDetail();
    return;
  }
  if (action === "cancel-manual") {
    const mf = document.getElementById("manual-add-form");
    const mt = document.getElementById("toggle-manual-add-btn");
    if (mf) mf.classList.add("hidden");
    if (mt) mt.setAttribute("aria-expanded", "false");
    return;
  }
  if (action === "open-existing") {
    openSeriesDetail(Number(btn.dataset.seriesId));
    return;
  }
  if (action === "toggle-config") {
    const form = addSeriesView.querySelector(`form[data-add-result-form="${btn.dataset.idx}"]`);
    if (form) form.classList.toggle("hidden");
    return;
  }
  if (action === "cancel-config") {
    const form = addSeriesView.querySelector(`form[data-add-result-form="${btn.dataset.idx}"]`);
    if (form) form.classList.add("hidden");
  }
});
addSeriesView.addEventListener("change", (e) => {
  if (e.target.id === "manual-series-type") {
    syncProfileOptionsForType();
  }
});
addSeriesView.addEventListener("submit", async (e) => {
  if (e.target.id === "add-search-form") {
    e.preventDefault();
    const query = document.getElementById("add-search-input").value.trim();
    if (!query) return;
    const submitBtn = document.getElementById("add-search-submit");
    const resEl = document.getElementById("add-search-results");
    if (resEl) resEl.innerHTML = `<div class="card"><div class="loading-row">${ICONS.spinner}<span>Searching ${addSearchType === "manga" ? "AniList" : "ComicVine"}…</span></div></div>`;
    await withButtonSpinner(submitBtn, async () => {
      try {
        addSearchResults = await api(
          `/api/v1/metadata/search?query=${encodeURIComponent(query)}&media_type=${encodeURIComponent(addSearchType)}`
        );
        renderAddSearchResults();
      } catch (err) {
        showToast(`Search failed: ${err.message}`, "error");
        if (resEl) {
          resEl.innerHTML = `<div class="card empty-state"><p class="status-bad">${escapeHtml(err.message)}</p></div>`;
        }
      }
    });
    return;
  }
  if (e.target.id === "manual-add-form") {
    e.preventDefault();
    const title = document.getElementById("manual-series-title").value.trim();
    const mediaType = document.getElementById("manual-series-type").value;
    const profileId = document.getElementById("manual-series-profile").value;
    const statusVal = document.getElementById("manual-series-status").value;
    const folderVal = document.getElementById("manual-series-folder").value.trim();
    if (!title || !profileId) return;
    const btn = document.getElementById("manual-save-btn");
    if (btn) btn.disabled = true;
    try {
      const created = await api("/api/v1/series", {
        method: "POST",
        body: JSON.stringify({
          title,
          media_type: mediaType,
          profile_id: profileId,
          status: statusVal,
          folder_name: folderVal || null,
        }),
      });
      showToast(`Added "${title}".`, "success");
      await loadSeries();
      openSeriesDetail(created.id);
    } catch (err) {
      showToast(`Failed to add series: ${err.message}`, "error");
      if (btn) btn.disabled = false;
    }
    return;
  }
  const resultForm = e.target.closest("form[data-add-result-form]");
  if (!resultForm) return;
  e.preventDefault();
  const idx = Number(resultForm.dataset.addResultForm);
  const m = addSearchResults[idx];
  if (!m) return;
  const submitBtn = resultForm.querySelector('button[type="submit"]');
  if (submitBtn) submitBtn.disabled = true;
  try {
    await api("/api/v1/series", {
      method: "POST",
      body: JSON.stringify({
        title: m.title,
        media_type: m.media_type,
        profile_id: resultForm.elements.profile_id.value,
        status: resultForm.elements.status.value,
        folder_name: resultForm.elements.folder_name.value.trim() || null,
        external_provider: m.provider,
        external_id: m.external_id,
        cover_url: m.cover_url || null,
        total_volumes: m.volume_count || null,
        synopsis: m.synopsis || null,
        authors: m.authors || null,
        publisher: m.publisher || null,
        start_year: m.start_year || m.year || null,
        end_year: m.end_year || null,
        publication_status: m.publication_status || m.status || null,
        genres: m.genres || null,
      }),
    });
    showToast(`Added "${m.title}".`, "success");
    await loadSeries();
    renderAddSearchResults();
  } catch (err) {
    showToast(`Failed to add series: ${err.message}`, "error");
    if (submitBtn) submitBtn.disabled = false;
  }
});

// Profiles CRUD Modal (create & edit)
let profileModalState = { mode: "create", id: null, prevFocus: null };
const profileModalEl = document.getElementById("profile-modal");
const profileModalForm = document.getElementById("profile-modal-form");
const toggleProfileBtn = document.getElementById("toggle-profile-btn");

function hideProfileModalHelp() {
  for (const id of ["pm-singles-help", "pm-lang-help"]) {
    const helpBox = document.getElementById(id);
    if (helpBox) helpBox.classList.add("hidden");
    const helpBtn = profileModalForm?.querySelector(`[data-help-toggle="${id}"]`);
    if (helpBtn) helpBtn.setAttribute("aria-expanded", "false");
  }
}

function closeProfileModal() {
  hideProfileModalHelp();
  if (profileModalEl?.open) profileModalEl.close();
  const prev = profileModalState.prevFocus;
  profileModalState = { mode: "create", id: null, prevFocus: null };
  if (prev && typeof prev.focus === "function" && prev.isConnected) prev.focus();
}

function openProfileModal(profile = null, triggerBtn = null) {
  if (!profileModalEl || !profileModalForm) return;
  hideProfileModalHelp();
  const isEdit = profile !== null;
  profileModalState = {
    mode: isEdit ? "edit" : "create",
    id: isEdit ? profile.id : null,
    prevFocus: triggerBtn || document.activeElement,
  };
  const idWrap = document.getElementById("pm-id-wrap");
  const typeWrap = document.getElementById("pm-type-wrap");
  const idInput = document.getElementById("pm-id");
  const typeSelect = document.getElementById("pm-type");
  const titleEl = document.getElementById("profile-modal-title");
  const saveSpan = document.querySelector("#profile-modal-save span");

  if (isEdit) {
    titleEl.textContent = `Edit Profile — ${profile.name}`;
    if (saveSpan) saveSpan.textContent = "Save Changes";
    idWrap.classList.add("hidden");
    typeWrap.classList.add("hidden");
    idInput.disabled = true;
    typeSelect.disabled = true;
    idInput.value = profile.id;
    typeSelect.value = profile.media_type;
    document.getElementById("pm-name").value = profile.name;
    document.getElementById("pm-upgrade").value = profile.upgrade_mode;
    document.getElementById("pm-lang").value = profile.preferred_language || "en";
    document.getElementById("pm-min-size-mb").value = Math.round((Number(profile.min_size_bytes) || 0) / 1e6);
    document.getElementById("pm-seeders").value = profile.min_seeders ?? 1;
    document.getElementById("pm-usenet").value = profile.usenet_bonus ?? 200;
    document.getElementById("pm-digital").value = profile.digital_bonus ?? 150;
    document.getElementById("pm-singles-policy").value =
      profile.singles_policy || (profile.allow_singles ? "manual" : "off");
    document.getElementById("pm-custom-formats").value = JSON.stringify(
      profile.custom_formats || [],
      null,
      2
    );
  } else {
    titleEl.textContent = "Create Quality Profile";
    if (saveSpan) saveSpan.textContent = "Create Profile";
    idWrap.classList.remove("hidden");
    typeWrap.classList.remove("hidden");
    idInput.disabled = false;
    typeSelect.disabled = false;
    profileModalForm.reset();
    document.getElementById("pm-lang").value = "en";
    document.getElementById("pm-min-size-mb").value = 1;
    document.getElementById("pm-seeders").value = 1;
    document.getElementById("pm-usenet").value = 200;
    document.getElementById("pm-digital").value = 150;
    document.getElementById("pm-singles-policy").value = "off";
    document.getElementById("pm-custom-formats").value = "[]";
  }
  if (!profileModalEl.open) profileModalEl.showModal();
}

toggleProfileBtn?.addEventListener("click", () => openProfileModal(null, toggleProfileBtn));
if (profileModalEl) {
  document.getElementById("profile-modal-cancel")?.addEventListener("click", closeProfileModal);
  profileModalEl.addEventListener("cancel", (ev) => {
    ev.preventDefault();
    closeProfileModal();
  });
  profileModalEl.addEventListener("click", (ev) => {
    if (ev.target === profileModalEl) closeProfileModal();
  });
}

profileModalForm?.addEventListener("submit", async (e) => {
  e.preventDefault();
  let customFormats = [];
  try {
    customFormats = JSON.parse(document.getElementById("pm-custom-formats").value || "[]");
    if (!Array.isArray(customFormats)) throw new Error("Custom formats must be a JSON array.");
  } catch (err) {
    showToast(`Invalid custom formats JSON: ${err.message}`, "error");
    return;
  }
  const submitBtn = document.getElementById("profile-modal-save");
  if (submitBtn) submitBtn.disabled = true;
  const isEdit = profileModalState.mode === "edit" && profileModalState.id;
  try {
    const common = {
      name: document.getElementById("pm-name").value.trim(),
      upgrade_mode: document.getElementById("pm-upgrade").value,
      preferred_language: document.getElementById("pm-lang").value.trim() || "en",
      min_size_bytes: Math.round((Number(document.getElementById("pm-min-size-mb").value) || 0) * 1e6),
      min_seeders: Number(document.getElementById("pm-seeders").value) || 0,
      usenet_bonus: Number(document.getElementById("pm-usenet").value) || 0,
      digital_bonus: Number(document.getElementById("pm-digital").value) || 0,
      singles_policy: document.getElementById("pm-singles-policy").value,
      custom_formats: customFormats,
    };
    if (isEdit) {
      await api(`/api/v1/profiles/${encodeURIComponent(profileModalState.id)}`, {
        method: "PUT",
        body: JSON.stringify(common),
      });
      showToast(`Updated profile "${profileModalState.id}".`, "success");
    } else {
      await api("/api/v1/profiles", {
        method: "POST",
        body: JSON.stringify({
          id: document.getElementById("pm-id").value.trim(),
          media_type: document.getElementById("pm-type").value,
          ...common,
        }),
      });
      showToast("Created quality profile.", "success");
    }
    closeProfileModal();
    await loadProfiles();
  } catch (err) {
    showToast(`${isEdit ? "Update" : "Create"} profile failed: ${err.message}`, "error");
  } finally {
    if (submitBtn) submitBtn.disabled = false;
  }
});

document.getElementById("profiles-list").addEventListener("click", async (e) => {
  const btn = e.target.closest("button[data-profile-action]");
  if (!btn) return;
  const action = btn.dataset.profileAction;
  const pid = btn.dataset.id;
  if (action === "edit") {
    const profile = profilesCache.find((p) => p.id === pid);
    if (profile) openProfileModal(profile, btn);
    return;
  }
  if (action === "delete") {
    const ok = await showConfirmModal({
      title: "Delete quality profile",
      message: `Delete profile "${pid}"?`,
      confirmText: "Delete",
      danger: true,
    });
    if (!ok) return;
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

// Help info toggles (i) buttons
document.addEventListener("click", (e) => {
  const btn = e.target.closest("button[data-help-toggle]");
  if (!btn) return;
  const target = document.getElementById(btn.dataset.helpToggle);
  if (!target) return;
  const isHidden = target.classList.toggle("hidden");
  btn.setAttribute("aria-expanded", String(!isHidden));
});

// Scoring preview (with optional expected_title)
const scoreProtocolEl = document.getElementById("score-protocol");
const scoreSeedersEl = document.getElementById("score-seeders");
function syncScoreSeedersState() {
  if (scoreSeedersEl && scoreProtocolEl) {
    scoreSeedersEl.disabled = scoreProtocolEl.value !== "torrent";
  }
}
if (scoreProtocolEl) {
  scoreProtocolEl.addEventListener("change", syncScoreSeedersState);
  syncScoreSeedersState();
}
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
  const expectedTitle = document.getElementById("score-expected-title").value.trim() || null;
  const btn = e.currentTarget;
  btn.disabled = true;
  try {
    const results = await api("/api/v1/scoring/preview", {
      method: "POST",
      body: JSON.stringify({
        profile_id: scoreProfileId,
        expected_title: expectedTitle,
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
          <td>${escapeHtml(labelTier(r.parsed.edition_tier))}</td>
          <td>${r.parsed.volumes?.length ? escapeHtml(r.parsed.volumes.join(", ")) : "—"}</td>
          <td>${escapeHtml(labelFormat(r.parsed.archive_format))}</td>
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

// Visibility-aware periodic status refresh (avoid polling MergerFS paths)
let pollTick = 0;
setInterval(() => {
  if (document.hidden) return;
  pollTick += 1;
  loadSchedulerStatus();
  if (activeTab === "downloads") {
    const hasActive = Boolean(document.querySelector("#downloads-list table tbody tr"));
    if (hasActive || pollTick % 3 === 0) loadDownloadsSection();
  }
}, 20000);

document.getElementById("logout-btn").addEventListener("click", async () => {
  try {
    await fetch("/api/v1/auth/logout", {
      method: "POST",
      headers: { "X-Requested-With": "fetch" },
    });
  } finally {
    window.location.href = "/login";
  }
});

async function loadAuthStatus() {
  try {
    const data = await api("/api/v1/auth/status");
    const btn = document.getElementById("logout-btn");
    if (data.enabled) btn.classList.remove("hidden");
  } catch {
    // ignore
  }
}

(async () => {
  await Promise.allSettled([loadHealth(), loadAuthStatus(), loadSchedulerStatus(), loadProfiles()]);
  await loadSeries();
  syncRouteFromHash();
})();
