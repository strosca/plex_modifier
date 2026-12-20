"use strict";

/* ================================================================== Helfer */
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

async function api(path, body) {
  const opts = body === undefined ? {} : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) };
  const r = await fetch(path, opts);
  let data = {};
  try { data = await r.json(); } catch (_) { /* leer */ }
  if (!r.ok) throw new Error(data.error || `${r.status} ${r.statusText}`);
  return data;
}

const fmtSize = (b) => {
  if (!b) return "–";
  const u = ["B", "KB", "MB", "GB", "TB"];
  let i = 0;
  while (b >= 1024 && i < u.length - 1) { b /= 1024; i++; }
  return `${b.toFixed(i >= 3 ? (b < 10 ? 2 : 1) : 0)} ${u[i]}`;
};
const fmtDur = (s) => {
  if (!s) return "";
  const h = Math.floor(s / 3600), m = Math.round((s % 3600) / 60);
  return h ? `${h} h ${String(m).padStart(2, "0")} min` : `${m} min`;
};
const fmtDate = (t) => new Date(t * 1000).toLocaleString("de-DE", { dateStyle: "medium", timeStyle: "short" });
const hue = (s) => { let h = 0; for (const c of String(s)) h = (h * 31 + c.charCodeAt(0)) % 360; return h; };
const debounce = (fn, ms) => { let t; return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); }; };

const I = {
  warn: '<svg viewBox="0 0 24 24"><path d="M12 9v4M12 17h.01"/></svg>',
  err: '<svg viewBox="0 0 24 24"><path d="M12 7v6M12 17h.01"/></svg>',
  search: '<svg viewBox="0 0 24 24"><circle cx="11" cy="11" r="7"/><path d="M20 20l-3.5-3.5"/></svg>',
  grid: '<svg viewBox="0 0 24 24"><rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/><rect x="3" y="14" width="7" height="7" rx="1.5"/><rect x="14" y="14" width="7" height="7" rx="1.5"/></svg>',
  list: '<svg viewBox="0 0 24 24"><path d="M8 6h13M8 12h13M8 18h13M3 6h.01M3 12h.01M3 18h.01"/></svg>',
  close: '<svg viewBox="0 0 24 24"><path d="M18 6L6 18M6 6l12 12"/></svg>',
  back: '<svg viewBox="0 0 24 24"><path d="M15 18l-6-6 6-6"/></svg>',
  wand: '<svg viewBox="0 0 24 24"><path d="M4 20l9-9M14 4l1.5 3L19 8.5 15.5 10 14 13l-1.5-3L9 8.5 12.5 7z"/></svg>',
  edit: '<svg viewBox="0 0 24 24"><path d="M12 20h9M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4z"/></svg>',
  trash: '<svg viewBox="0 0 24 24"><path d="M3 6h18M8 6V4h8v2M19 6l-1 14H6L5 6"/></svg>',
  check: '<svg viewBox="0 0 24 24"><path d="M20 6L9 17l-5-5"/></svg>',
  undo: '<svg viewBox="0 0 24 24"><path d="M9 14L4 9l5-5"/><path d="M4 9h11a5 5 0 0 1 0 10h-3"/></svg>',
  ext: '<svg viewBox="0 0 24 24"><path d="M14 4h6v6M20 4l-9 9M19 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V6a1 1 0 0 1 1-1h5"/></svg>',
  up: '<svg viewBox="0 0 24 24"><path d="M12 16V4M7 9l5-5 5 5M4 20h16"/></svg>',
  down: '<svg viewBox="0 0 24 24"><path d="M12 4v12M7 11l5 5 5-5M4 20h16"/></svg>',
  film: '<svg viewBox="0 0 24 24"><rect x="3" y="3" width="18" height="18" rx="2"/><path d="M7 3v18M17 3v18M3 8h4M3 16h4M17 8h4M17 16h4"/></svg>',
};

const ISSUE_LABEL = {
  loose_file: "Kein eigener Ordner", shared_folder: "Mehrere Filme im Ordner", folder_format: "Ordnername",
  no_year: "Jahr fehlt", unclear: "Titel unklar", release_junk: "Release-Tags", file_mismatch: "Dateiname",
  sub_mismatch: "Untertitel", duplicate: "Duplikat", nested: "Verschachtelt", junk_files: "Junk-Dateien",
  versions: "Mehrere Versionen", location: "Falscher Ort", own_folder: "Eigener Ordner", extras_dir: "Extras-Ordner", stereo_tag: "3D für Kodi nicht erkennbar", stereo_kind: "3D-Anordnung unbekannt", id_mismatch: "ID passt nicht", mediathek: "MediathekView-Name", episode: "Serienfolge?",
};
const ISSUE_SEV = {
  loose_file: "error", shared_folder: "error", folder_format: "error", no_year: "error", unclear: "error",
  release_junk: "warn", file_mismatch: "warn", sub_mismatch: "warn", duplicate: "warn", id_mismatch: "warn",
  location: "warn", own_folder: "warn", extras_dir: "info", stereo_tag: "warn", stereo_kind: "info", nested: "info", junk_files: "info", versions: "info", mediathek: "warn", episode: "warn",
};
const STATUS_RANK = { error: 0, warn: 1, info: 2, ok: 3 };
const RES_RANK = { "2160p": 5, "1080p": 4, "720p": 3, "576p": 2, SD: 1 };

/* ================================================================== State */
const S = {
  view: (location.hash || "#library").slice(1),
  items: [], byId: {}, stats: {}, dups: [], empty: [], caps: {}, status: {},
  version: -1, q: "", filter: "all", pfilter: "all",
  sort: localStorage.getItem("pm.sort") || "title",
  layout: localStorage.getItem("pm.layout") || "grid",
  rsrc: localStorage.getItem("pm.rsrc") || "imdb",   // Bewertungsquelle für Filter/Sortierung: imdb | rt
  rmin: "",                                          // Mindestbewertung ("" = alle)
  drawerId: null,
};

/* Bewertungen: Filterstufen je Quelle */
const RATING_STEPS = {
  imdb: [["5", "IMDb ≥ 5"], ["6", "IMDb ≥ 6"], ["7", "IMDb ≥ 7"], ["7.5", "IMDb ≥ 7,5"], ["8", "IMDb ≥ 8"], ["8.5", "IMDb ≥ 8,5"]],
  rt: [["50", "RT ≥ 50 %"], ["60", "RT ≥ 60 % (frisch)"], ["75", "RT ≥ 75 %"], ["90", "RT ≥ 90 %"]],
};
const ratingOf = (it, src = S.rsrc) => (src === "rt" ? it.rt : it.imdb);
const fmtVotes = (n) => !n ? "" : n >= 1e6 ? `${(n / 1e6).toFixed(1).replace(".", ",")} Mio. Stimmen`
  : n >= 1e3 ? `${Math.round(n / 1e3)} Tsd. Stimmen` : `${n} Stimmen`;

/* Plaketten: beide Werte, die im Filter gewählte Quelle hervorgehoben */
function ratingPills(it) {
  const out = [];
  if (it.imdb != null) out.push(`<span class="rp imdb ${S.rsrc === "imdb" ? "on" : ""}" title="IMDb ${String(it.imdb).replace(".", ",")}${it.imdb_votes ? " · " + fmtVotes(it.imdb_votes) : ""}"><b>IMDb</b>${it.imdb.toFixed(1).replace(".", ",")}</span>`);
  if (it.rt != null) out.push(`<span class="rp rt ${it.rt >= 60 ? "fresh" : "rotten"} ${S.rsrc === "rt" ? "on" : ""}" title="Rotten Tomatoes: ${it.rt} % ${it.rt >= 60 ? "frisch" : "faul"}"><b>${it.rt >= 60 ? "🍅" : "🥀"}</b>${it.rt} %</span>`);
  return out.join("");
}
if (!["library", "problems", "duplicates", "history"].includes(S.view)) S.view = "library";


async function loadState() {
  const d = await api("/api/state");
  S.items = d.items; S.byId = Object.fromEntries(d.items.map((i) => [i.id, i]));
  S.stats = d.stats; S.dups = d.duplicates; S.empty = d.empty_dirs; S.caps = d.capabilities;
  S.status = d.status; S.version = d.version; S.media = d.media || {}; S.renames = d.renames || null; S.folders = d.folders || [];
  render();
}

async function poll() {
  try {
    const d = await api("/api/status");
    S.status = d.status; S.media = d.media || {};
    renderProgress();
    if (d.version !== S.version) {
      const keepScroll = window.scrollY;
      await loadState();
      window.scrollTo(0, keepScroll);
    }
  } catch (_) { /* Server kurz weg */ }
}

/* ================================================================== Rendering */
function render() {
  $$("#tabs button").forEach((b) => b.classList.toggle("active", b.dataset.view === S.view));
  $("#libs").textContent = (S.caps.version ? `v${S.caps.version}  ·  ` : "") + ((S.stats.libraries || []).join("  ·  ") || "Keine Bibliothek gefunden");
  $("#c-library").textContent = S.stats.movies ?? "";
  $("#c-problems").textContent = S.stats.needs_fix || "";
  $("#c-duplicates").textContent = S.stats.duplicates || "";
  renderStats();
  renderFolderAlerts();
  renderProgress();
  const main = $("#main");
  if (S.view === "library") renderLibrary(main);
  else if (S.view === "problems") renderProblems(main);
  else if (S.view === "duplicates") renderDuplicates(main);
  else if (S.view === "history") renderHistory(main);
}

/* Aktuelle Phase für den Ladebalken: Ordner einlesen > Mediainfos > TMDB */
function currentPhase() {
  const st = S.status, md = S.media || {};
  if (st.scanning) {
    if (st.message === "Auswerten") return { label: "Bibliothek auswerten …", done: null, total: null };
    return { label: "Ordner einlesen", done: st.progress, total: st.total, unit: "Einträge" };
  }
  if (md.pending) return { label: "Mediainfos lesen (Auflösung, Laufzeit)", done: md.total - md.pending, total: md.total, unit: "Dateien" };
  if (st.enriching) return { label: "Abgleich mit TMDB (Jahr, Poster)", done: st.enrich_done || 0, total: st.enrich_total || 0, unit: "Filme" };
  if (st.ratings) return { label: "Bewertungen laden (IMDb, Rotten Tomatoes)", done: st.ratings_done || 0, total: st.ratings_total || 0, unit: "Filme" };
  return null;
}

function renderProgress() {
  const ph = currentPhase();
  const bar = $("#scanbar");
  bar.classList.toggle("on", !!ph);
  if (ph) {
    const known = ph.total != null && ph.total > 0;
    const pct = known ? Math.min(100, Math.round((ph.done / ph.total) * 100)) : 0;
    $("#sb-label").textContent = ph.label;
    $("#sb-count").textContent = known ? `${ph.done} / ${ph.total} ${ph.unit}` : "";
    $("#sb-pct").textContent = known ? `${pct} %` : "";
    const fill = $("#sb-fill");
    fill.classList.toggle("indet", !known);
    fill.style.width = known ? `${pct}%` : "";
  }
  const btn = $("#btn-scan span");
  if (btn) btn.textContent = S.status.scanning ? "Scanne …" : "Scannen";
  if (S.status.error && S.status.error !== S._lastErr) { S._lastErr = S.status.error; toast(S.status.error, "err"); }
  if (S.status.ratings_note && S.status.ratings_note !== S._lastNote) { S._lastNote = S.status.ratings_note; toast(S.status.ratings_note); }
}

/* Filmordner: abgezogene oder nicht eingehängte Platten deutlich melden */
function folderState(f) {
  const last = f.before ? `, zuletzt ${f.before} Filme` : "";
  if (f.state === "missing") return `nicht erreichbar${last}`;
  if (f.state === "empty") return `leer${last} – Platte nicht eingehängt?`;
  return "";
}
function renderFolderAlerts() {
  const bad = (S.folders || []).filter((f) => f.state !== "ok");
  $("#folder-alerts").innerHTML = bad.map((f) => `<div class="alert warn"><b>${esc(f.path)}</b> ist ${esc(folderState(f))}. Die Filme von dort fehlen gerade in allen Listen. Platte anschließen und neu scannen.</div>`).join("");
}
/* Bei mehreren Filmordnern dazuschreiben, wo ein Film liegt */
const onDisk = (it) => (S.folders || []).length > 1 ? `<span class="tag disk" title="${esc(it.library)}">💾 ${esc(it.library)}</span>` : "";

function renderStats() {
  const st = S.stats;
  const okPct = st.movies ? Math.round((st.ok / st.movies) * 100) : 0;
  $("#stats").innerHTML = `
    <div class="stat"><div class="v">${st.movies ?? "–"}</div><div class="l">Filme</div></div>
    <div class="stat"><div class="v">${fmtSize(st.size)}</div><div class="l">Gesamtgröße</div></div>
    <div class="stat ok clickable" data-go="library" data-filter="ok"><div class="v">${okPct}%</div><div class="l">Kodi-konform</div><div class="bar" style="width:${okPct}%"></div></div>
    <div class="stat err clickable" data-go="problems" data-pf="error"><div class="v">${st.errors ?? 0}</div><div class="l">Fehler</div></div>
    <div class="stat warn clickable" data-go="problems" data-pf="warn"><div class="v">${st.warnings ?? 0}</div><div class="l">Warnungen</div></div>
    <div class="stat clickable" data-go="duplicates"><div class="v">${st.duplicates ?? 0}</div><div class="l">Duplikat-Gruppen</div></div>`;
  $$("#stats .clickable").forEach((el) => el.onclick = () => {
    if (el.dataset.filter) S.filter = el.dataset.filter;
    if (el.dataset.pf) S.pfilter = el.dataset.pf;
    go(el.dataset.go);
  });
}

function go(view) { S.view = view; location.hash = view; render(); window.scrollTo(0, 0); }

function posterHTML(it, cls = "poster", withBadges = false) {
  const title = it.title || it.parsed_title || it.primary;
  let img = "";
  if (it.local_poster) img = `/api/poster/${it.id}`;
  else if (it.poster) img = it.poster;
  const badge = withBadges && (it.status === "error" || it.status === "warn")
    ? `<div class="badge-status ${it.status}" title="${esc(it.issues.map((c) => ISSUE_LABEL[c]).join(", "))}">${it.status === "error" ? I.err : I.warn}</div>` : "";
  const res = withBadges && it.resolution ? `<div class="res ${it.resolution === "2160p" ? "uhd" : ""}">${it.resolution === "2160p" ? "4K" : esc(it.resolution)}</div>` : "";
  return `<div class="${cls}" style="--h:${hue(title)}">
    <div class="ph" style="--h:${hue(title)}">${esc(title)}${it.year ? `<small>${it.year}</small>` : ""}</div>
    ${img ? `<img loading="lazy" src="${esc(img)}" alt="" onload="this.classList.add('loaded')" onerror="this.remove()">` : ""}
    ${badge}${withBadges && it.stereo ? `<div class="res s3d" title="${esc(it.stereo)}">${it.stereo === "2D + 3D" ? "2D+3D" : "3D"}</div>` : ""}${res}</div>`;
}

/* 3D-Film: überall gleich gekennzeichnet */
const tag3d = (it) => it.stereo ? `<span class="tag s3d">${esc(it.stereo)}</span>` : "";

function issueTags(codes, onlySevere = false) {
  return codes.filter((c) => !onlySevere || ISSUE_SEV[c] !== "info")
    .map((c) => `<span class="tag ${ISSUE_SEV[c] || ""}">${esc(ISSUE_LABEL[c] || c)}</span>`).join("");
}

/* ---------------- Bibliothek */
function filteredItems() {
  const q = S.q.trim().toLowerCase();
  let list = S.items.filter((it) => {
    if (q && !`${it.title} ${it.parsed_title} ${it.year} ${it.dir} ${it.primary}`.toLowerCase().includes(q)) return false;
    switch (S.filter) {
      case "problems": return it.needs_fix;
      case "ok": return !it.needs_fix;
      case "uhd": return it.resolution === "2160p";
      case "3d": return !!it.stereo;
      case "dup": return it.issues.includes("duplicate");
      default: break;
    }
    if (S.rmin) { const r = ratingOf(it); if (r == null || r < +S.rmin) return false; }
    return true;
  });
  const by = {
    title: (a, b) => (a.title || "").localeCompare(b.title || "", "de", { sensitivity: "base" }),
    year: (a, b) => (b.year || 0) - (a.year || 0),
    size: (a, b) => b.size - a.size,
    added: (a, b) => b.added - a.added,
    status: (a, b) => STATUS_RANK[a.status] - STATUS_RANK[b.status],
    resolution: (a, b) => (RES_RANK[b.resolution] || 0) - (RES_RANK[a.resolution] || 0),
    rating: (a, b) => (ratingOf(b) ?? -1) - (ratingOf(a) ?? -1)
      || (S.rsrc === "imdb" ? (b.imdb_votes || 0) - (a.imdb_votes || 0) : 0),
  }[S.sort] || (() => 0);
  return list.sort((a, b) => by(a, b) || (a.title || "").localeCompare(b.title || "", "de"));
}

function libraryToolbar() {
  const chips = [["all", "Alle"], ["problems", "Mit Problemen"], ["ok", "Konform"], ["uhd", "4K"], ["dup", "Duplikate"]];
  if (S.items.some((i) => i.stereo)) chips.splice(4, 0, ["3d", "3D"]);
  else if (S.filter === "3d") S.filter = "all";
  return `<div class="toolbar">
    <div class="search">${I.search}<input id="q" placeholder="Filme durchsuchen …  ( / )" value="${esc(S.q)}"></div>
    <div class="chips">${chips.map(([k, l]) => `<button class="chip ${S.filter === k ? "active" : ""}" data-f="${k}">${l}</button>`).join("")}</div>
    ${S.caps.ratings ? `<div class="rfilter" title="Nach Bewertung filtern – die gewählte Quelle gilt auch für die Sortierung">
      <div class="seg rsrc">${[["imdb", "IMDb"], ["rt", "RT"]].map(([k, l]) => `<button data-r="${k}" class="${S.rsrc === k ? "active" : ""}">${l}</button>`).join("")}</div>
      <select id="rmin"><option value="">Alle Bewertungen</option>${RATING_STEPS[S.rsrc].map(([v, l]) => `<option value="${v}" ${S.rmin === v ? "selected" : ""}>${l}</option>`).join("")}</select>
    </div>` : `<button class="chip" id="r-setup" title="Bewertungen über die OMDb-API einrichten">★ IMDb / RT einrichten</button>`}
    <div class="spacer"></div>
    <select id="sort">
      ${[["title", "Titel A–Z"], ["year", "Jahr (neueste)"], ["added", "Zuletzt hinzugefügt"], ["size", "Größe"], ["resolution", "Auflösung"], ["status", "Status"], ["rating", `Bewertung (${S.rsrc === "rt" ? "RT" : "IMDb"})`]]
        .map(([k, l]) => `<option value="${k}" ${S.sort === k ? "selected" : ""}>${l}</option>`).join("")}
    </select>
    <div class="seg">
      <button data-l="grid" class="${S.layout === "grid" ? "active" : ""}" title="Poster">${I.grid}</button>
      <button data-l="table" class="${S.layout === "table" ? "active" : ""}" title="Liste">${I.list}</button>
    </div>
  </div>`;
}

function renderLibrary(main) {
  if (!main.querySelector("#lib-results")) {
    main.innerHTML = libraryToolbar() + `<div id="lib-results"></div>`;
    const q = $("#q", main);
    q.oninput = debounce(() => { S.q = q.value; renderLibraryResults(); }, 120);
    $$(".chip", main).forEach((c) => c.onclick = () => { S.filter = c.dataset.f; main.innerHTML = ""; renderLibrary(main); });
    $("#sort", main).onchange = (e) => { S.sort = e.target.value; localStorage.setItem("pm.sort", S.sort); renderLibraryResults(); };
    $$(".seg button[data-l]", main).forEach((b) => b.onclick = () => {
      S.layout = b.dataset.l; localStorage.setItem("pm.layout", S.layout); main.innerHTML = ""; renderLibrary(main);
    });
    $$(".rsrc button", main).forEach((b) => b.onclick = () => {
      if (S.rsrc === b.dataset.r) return;
      S.rsrc = b.dataset.r; S.rmin = ""; localStorage.setItem("pm.rsrc", S.rsrc); main.innerHTML = ""; renderLibrary(main);
    });
    const rmin = $("#rmin", main);
    if (rmin) rmin.onchange = () => { S.rmin = rmin.value; renderLibraryResults(); };
    const rs = $("#r-setup", main);
    if (rs) rs.onclick = () => openSettings();
  }
  renderLibraryResults();
}

function renderLibraryResults() {
  const box = $("#lib-results");
  if (!box) return;
  const list = filteredItems();
  if (!S.items.length) {
    box.innerHTML = S.status.scanning
      ? `<div class="empty-state"><div class="big">🎞️</div><h3>Bibliothek wird eingelesen …</h3><p>Einen Moment.</p></div>`
      : S.folders.length
      ? `<div class="empty-state"><div class="big">📂</div><h3>Keine Filme gefunden</h3><p>Stimmt der Filmordner in den <a href="#" onclick="openSettings();return false">Einstellungen</a>?</p></div>`
      : `<div class="empty-state"><div class="big">📂</div><h3>Wo liegen deine Filme?</h3><p>Füge einen oder mehrere Ordner hinzu, auch auf verschiedenen Platten.<br>Dabei wird noch nichts umbenannt.</p><button class="btn primary" onclick="openSettings(true)">Filmordner hinzufügen</button> <button class="btn" onclick="openTour()">Wie funktioniert das?</button></div>`;
    return;
  }
  if (!list.length) {
    const noRatings = S.rmin && !S.items.some((i) => ratingOf(i) != null);
    box.innerHTML = `<div class="empty-state"><h3>Keine Treffer</h3><p>${noRatings
      ? (S.status.ratings ? "Bewertungen werden gerade geladen …" : "Noch keine Bewertungen vorhanden – sie werden nach dem TMDB-Abgleich geladen.")
      : "Filter oder Suche anpassen."}</p></div>`;
    return;
  }
  if (S.layout === "grid") {
    box.innerHTML = `<div class="grid">${list.map((it) => `
      <div class="card" data-id="${it.id}">
        ${posterHTML(it, "poster", true)}
        <div class="t" title="${esc(it.title)}">${esc(it.title || it.primary)}</div>
        <div class="s"><span>${it.year || "–"}</span><span>·</span><span>${fmtSize(it.size)}</span>${it.edition ? `<span>·</span><span>${esc(it.edition)}</span>` : ""}</div>
        ${it.imdb != null || it.rt != null ? `<div class="rps">${ratingPills(it)}</div>` : ""}
      </div>`).join("")}</div>`;
  } else {
    box.innerHTML = `<div class="table-wrap"><table>
      <thead><tr><th></th><th>Titel</th><th>Jahr</th><th class="hide-m">Auflösung</th><th class="hide-m">Laufzeit</th><th class="${S.rsrc === "imdb" ? "" : "hide-m"}">IMDb</th><th class="${S.rsrc === "rt" ? "" : "hide-m"}">RT</th><th>Größe</th><th class="hide-m">Pfad</th><th class="hide-m">Probleme</th></tr></thead>
      <tbody>${list.map((it) => `<tr data-id="${it.id}">
        <td><span class="sdot ${it.status}"></span></td>
        <td><b>${esc(it.title || it.primary)}</b> ${tag3d(it)}${it.edition ? ` <span class="dim">· ${esc(it.edition)}</span>` : ""}</td>
        <td>${it.year || '<span class="dim">–</span>'}</td>
        <td class="hide-m">${esc(it.resolution || "")}${it.hdr ? ' <span class="tag">HDR</span>' : ""}</td>
        <td class="dim hide-m">${fmtDur(it.duration)}</td>
        <td class="${S.rsrc === "imdb" ? "" : "hide-m"}">${it.imdb != null ? `<span class="rp imdb ${S.rsrc === "imdb" ? "on" : ""}"><b>IMDb</b>${it.imdb.toFixed(1).replace(".", ",")}</span>` : '<span class="dim">–</span>'}</td>
        <td class="${S.rsrc === "rt" ? "" : "hide-m"}">${it.rt != null ? `<span class="rp rt ${it.rt >= 60 ? "fresh" : "rotten"} ${S.rsrc === "rt" ? "on" : ""}"><b>${it.rt >= 60 ? "🍅" : "🥀"}</b>${it.rt} %</span>` : '<span class="dim">–</span>'}</td>
        <td>${fmtSize(it.size)}</td>
        <td class="path hide-m" title="${esc(it.dir ? it.dir + "/" + it.primary : it.primary)}">${esc(it.dir ? it.dir + "/" + it.primary : it.primary)}</td>
        <td class="hide-m"><div class="tags">${issueTags(it.issues, true)}</div></td></tr>`).join("")}</tbody></table></div>`;
  }
  $$("[data-id]", box).forEach((el) => el.onclick = () => openDetail(el.dataset.id));
}

/* ---------------- Probleme */
function renderProblems(main) {
  const fix = S.items.filter((i) => i.needs_fix);
  const fromList = fix.filter((i) => i.suggestion && i.suggestion.source === "list");
  const disputed = fromList.filter(isDisputed);
  if ((S.pfilter === "list" && !S.renames) || (S.pfilter === "dispute" && !disputed.length)) S.pfilter = "all";
  const match = { all: () => true, unclear: (i) => !i.suggestion, list: (i) => fromList.includes(i), dispute: isDisputed };
  const shown = fix.filter(match[S.pfilter] || ((i) => i.status === S.pfilter))
    .sort((a, b) => STATUS_RANK[a.status] - STATUS_RANK[b.status] || (a.title || "").localeCompare(b.title || "", "de"));
  const info = S.items.filter((i) => !i.needs_fix && i.status === "info");
  const ready = fix.filter((i) => i.suggestion && i.suggestion.auto_ok && !i.suggestion.conflict).length;
  const chips = [["all", `Alle (${fix.length})`], ["error", "Fehler"], ["warn", "Warnungen"], ["unclear", `Unklar (${fix.filter((i) => !i.suggestion).length})`]];

  if (S.renames) chips.push(["list", `Aus Liste (${fromList.length})`]);
  if (disputed.length) chips.push(["dispute", `Widerspruch (${disputed.length})`]);

  let html = `<div class="toolbar">
    <div class="chips">${chips.map(([k, l]) => `<button class="chip ${S.pfilter === k ? "active" : ""}" data-pf="${k}">${l}</button>`).join("")}</div>
    <div class="spacer"></div>
    ${ready ? `<button class="btn primary" id="pf-auto">${I.wand}<span>${ready} automatisch korrigieren …</span></button>` : ""}
  </div>`;

  if (!fix.length) {
    html += `<div class="empty-state"><div class="big">✨</div><h3>Alles passt für Kodi</h3><p>Keine Benennungsprobleme gefunden.</p></div>`;
  } else {
    html += `<div class="plist">${shown.map(problemRow).join("") || '<div class="empty-state">Nichts in dieser Kategorie.</div>'}</div>`;
  }

  if (S.empty.length) {
    html += `<div class="section-h"><h2>Leere Ordner</h2><span class="count">${S.empty.length}</span><div class="spacer"></div>
      <button class="btn small danger" id="empty-trash">${I.trash} Ausgewählte in Papierkorb</button></div>
      <div class="table-wrap"><table class="af-table ed-table"><tbody>${S.empty.map((e) => `<tr>
        <td class="cb"><input type="checkbox" class="ecb" value="${e.id}" ${e.has_extras ? "" : "checked"}></td>
        <td class="mono">${esc(e.rel)}</td><td class="dim">${e.files} Datei(en)${e.has_extras ? " · Extras-Ordner" : ""}</td><td class="dim">${fmtSize(e.size)}</td></tr>`).join("")}
      </tbody></table></div>`;
  }
  if (info.length) {
    html += `<div class="section-h"><h2>Hinweise</h2><span class="count">${info.length}</span><span class="muted">Kodi kommt damit klar – optional aufräumen.</span></div>
      <div class="plist">${info.map(problemRow).join("")}</div>`;
  }
  main.innerHTML = html;
  const chipRow = $(".chips", main), act = $(".chip.active", chipRow);   // am Handy scrollt die Filterzeile seitlich
  if (act) chipRow.scrollLeft = act.offsetLeft - chipRow.offsetLeft - 40;
  $$("[data-pf]", main).forEach((c) => c.onclick = () => { S.pfilter = c.dataset.pf; renderProblems(main); });
  const af = $("#pf-auto", main); if (af) af.onclick = () => openAutofix();
  const et = $("#empty-trash", main);
  if (et) et.onclick = async () => {
    const ids = $$(".ecb:checked", main).map((c) => c.value);
    if (!ids.length) return;
    try {
      const r = await api("/api/trash-empty-dirs", { ids });
      toast(`${r.count} leere Ordner in den Papierkorb verschoben`, "ok");
      await loadState();
    } catch (e) { toast(e.message, "err"); }
  };
  $$(".prow", main).forEach((row) => {
    const id = row.dataset.id;
    row.querySelector(".p-open").onclick = () => openDetail(id);
    row.querySelector(".p-edit").onclick = () => openIdentify(id);
    const q = row.querySelector(".p-quick");
    if (q) q.onclick = () => quickApply(id, q);
    row.querySelectorAll(".p-src").forEach((b) => b.onclick = () => quickApply(id, b, b.dataset.src === "tmdb"));
    row.querySelectorAll(".p-pick").forEach((b) => b.onclick = () => pickMatch(id, b));
    row.querySelector(".p-trash").onclick = () => trashItem(id);
  });
}

/* Importierte Liste und TMDB nennen verschiedene Filme */
const isDisputed = (it) => !!(it.suggestion && it.suggestion.tmdb_state === "dispute");

/* Begründung eines Vorschlags: Quelle, Sicherheit, Jahr, Laufzeit */
function whyTags(sg) {
  if (sg.source === "list") {
    const st = { ok: ["ok", "TMDB bestätigt"], dispute: ["warn", "TMDB widerspricht"], none: ["", "TMDB: kein klarer Treffer"], pending: ["", "TMDB-Abgleich läuft"] }[sg.tmdb_state];
    return `<span class="tag info" title="${esc(`${sg.list_via} in der importierten Liste: ${sg.list_old}`)}">Aus Liste</span>`
      + (st ? `<span class="tag ${st[0]}">${st[1]}</span>` : "")
      + (sg.list_runtime === "same" ? `<span class="tag ok">⏱ Laufzeit passt</span>`
        : sg.list_runtime === "other" ? `<span class="tag warn">⏱ Datei ${sg.file_minutes} / Liste ${sg.list_minutes} min</span>` : "");
  }
  if (sg.source !== "tmdb") return `<span class="tag">aus dem Dateinamen</span>`;
  const out = [`<span class="tag ${sg.confidence >= 0.9 ? "ok" : "warn"}">TMDB ${Math.round(sg.confidence * 100)} %</span>`];
  out.push(sg.year_from_name ? `<span class="tag ok">Jahr aus Name bestätigt</span>` : `<span class="tag">Jahr von TMDB</span>`);
  if (sg.file_minutes && sg.tmdb_runtime) {
    const diff = Math.abs(sg.file_minutes - sg.tmdb_runtime);
    out.push(`<span class="tag ${diff <= 5 ? "ok" : diff <= 12 ? "warn" : "error"}">⏱ Datei ${sg.file_minutes} / TMDB ${sg.tmdb_runtime} min</span>`);
  } else if (!sg.year_from_name) {
    out.push(`<span class="tag warn">Laufzeit nicht geprüft</span>`);
  }
  return out.join("");
}

/* Liste gegen TMDB: beide nebeneinander zur Wahl, nichts ist vorausgewählt */
function disputePicker(s) {
  const a = s.alt;
  const file = s.file_minutes ? ` Deine Datei: ${s.file_minutes} min.` : "";
  return `<span class="note warn">Liste und TMDB nennen verschiedene Filme.${file}</span>
    <span class="srcpick">
      <button class="btn small p-src" data-src="list"><small>Liste${s.list_minutes ? ` · ${s.list_minutes} min` : ""}</small>${esc(s.show)}</button>
      <button class="btn small p-src" data-src="tmdb"><small>TMDB ${Math.round(a.confidence * 100)} %${a.tmdb_runtime ? ` · ${a.tmdb_runtime} min` : ""}</small>${esc(a.show)}</button>
    </span>`;
}

function problemRow(it) {
  const cur = it.dir ? `${it.dir}/${it.primary}` : it.primary;
  const s = it.suggestion;
  return `<div class="prow" data-id="${it.id}">
    ${posterHTML(it, "mini-poster")}
    <div style="min-width:0">
      <div class="title"><a href="#" class="p-open" onclick="return false" style="color:inherit;text-decoration:none">${esc(it.title || it.primary)}</a>
        ${it.year ? `<span class="dim">${it.year}</span>` : ""}<div class="tags">${tag3d(it)}${issueTags(it.issues)}${onDisk(it)}</div></div>
      <div class="rename"><span class="from">${esc(cur)}</span>
        ${s && s.conflict ? `<span class="note warn">„${esc(s.show)}“ existiert bereits – vermutlich ein Duplikat. <a href="#duplicates">Duplikate prüfen</a></span>`
          : !it.needs_fix && it.issues.includes("stereo_kind") ? `<span class="note">Der Name ist in Ordnung. Unter „Anpassen“ kannst du die Bildanordnung wählen, dann schaltet Kodi von selbst auf 3D.</span>`
          : s && it.needs_fix && isDisputed(it) ? disputePicker(s)
          : s ? `<span class="to">${esc(s.show)}</span><span class="tags" style="margin-top:4px">${whyTags(s)}</span>`
          : it.ambiguous ? ambiguousPicker(it)
          : `<span class="note">Kein sicherer Vorschlag – bitte identifizieren.</span>`}</div>
    </div>
    <div class="acts">
      ${s && !s.conflict && it.needs_fix && !isDisputed(it) ? `<button class="btn small p-quick" title="${s.source === "list" ? "Aus der importierten Liste" : s.source === "tmdb" ? `TMDB-Treffer (${Math.round(s.confidence * 100)} %)` : "Aus dem Dateinamen abgeleitet"}">${I.check} Übernehmen</button>` : ""}
      <button class="btn small ${s ? "ghost" : "primary"} p-edit">${I.edit} ${s ? "Anpassen" : "Identifizieren"}</button>
      <button class="btn small danger icon p-trash" title="In den Papierkorb (rückgängig machbar)" aria-label="In den Papierkorb">${I.trash}</button>
    </div></div>`;
}

/* Warum fehlt die Laufzeit? (null = sie ist bekannt) */
function durationProblem(it) {
  if (it.duration) return null;
  switch (it.media_state) {
    case "none": return "ffmpeg/ffprobe ist nicht installiert – Laufzeit kann nicht gelesen werden";
    case "pending": return "Laufzeit wird noch gelesen …";
    case "error": return "Laufzeit konnte nicht gelesen werden" + (it.media_msg ? ` (ffprobe: ${it.media_msg})` : "");
    case "noduration": return "Datei enthält keine Laufzeit" + (it.media_msg ? ` (${it.media_msg})` : "");
    default: return "Laufzeit unbekannt";
  }
}

/* Gleichnamige Filme (z.B. 101 Dalmatiner 1961/1996): direkt in der Zeile wählen */
function ambiguousPicker(it) {
  const fileMin = it.duration ? Math.round(it.duration / 60) : null;
  const btns = it.ambiguous.map((a, i) => {
    let cls = "", rt = "";
    if (a.runtime) {
      rt = ` · ${a.runtime} min`;
      if (fileMin) { const d = Math.abs(fileMin - a.runtime); cls = d <= 5 ? "ok" : d <= 12 ? "" : "dim"; }
    }
    return `<button class="btn small p-pick ${cls === "ok" ? "primary" : ""}" data-i="${i}" title="${esc(a.original_title || "")}"
      style="${cls === "dim" ? "opacity:.6" : ""}">${esc(a.title)} (${a.year || "?"})${rt}</button>`;
  }).join("");
  return `<span class="note warn">Gleichnamige Filme – welcher ist es?${fileMin ? ` Deine Datei: ${fileMin} min.` : ` <span style="opacity:.85">⚠ ${esc(durationProblem(it))}</span>`}</span>
    <span style="display:flex;gap:6px;flex-wrap:wrap;margin-top:6px;font-family:Inter,system-ui,sans-serif">${btns}</span>`;
}

async function pickMatch(id, btn) {
  const it = S.byId[id];
  const a = it.ambiguous[+btn.dataset.i];
  btn.disabled = true;
  try {
    const r = await api("/api/apply", { id, title: a.title, year: a.year, tmdb_id: a.id, original_title: a.original_title, trash_junk: false });
    if (r.errors && r.errors.length) toast(r.errors.join(" · "), "err");
    else toast(`Umbenannt in „${a.title} (${a.year})“`, "ok", r.batch ? { label: "Rückgängig", fn: () => undo(r.batch) } : null);
    await loadState();
  } catch (e) { toast(e.message, "err"); btn.disabled = false; }
}

async function quickApply(id, btn, useAlt = false) {
  const it = S.byId[id];
  const s = it && it.suggestion && (useAlt ? it.suggestion.alt : it.suggestion);
  if (!s) return;
  btn.disabled = true;
  try {
    const r = await api("/api/apply", { id, title: s.title, year: s.year, edition: s.edition, tmdb_id: s.tmdb_id, imdb_id: s.imdb_id, original_title: s.original_title, trash_junk: false });
    if (r.errors && r.errors.length) toast(r.errors.join(" · "), "err");
    else toast(`Umbenannt in „${s.show}“`, "ok", r.batch ? { label: "Rückgängig", fn: () => undo(r.batch) } : null);
    await loadState();
  } catch (e) { toast(e.message, "err"); btn.disabled = false; }
}

/* ---------------- Duplikate */
const fmtMbit = (b) => (b / 1e6).toFixed(1).replace(".", ",") + " Mbit/s";
const qualityWarnings = (q) => ((q && q.warnings) || []).map((w) => `<div class="alert warn">${esc(w)}</div>`).join("");

function renderDuplicates(main) {
  if (!S.dups.length) {
    main.innerHTML = `<div class="empty-state"><div class="big">🎯</div><h3>Keine Duplikate</h3><p>Jeder Film ist nur einmal vorhanden.${S.caps.tmdb ? "" : "<br>Tipp: Mit TMDB-Key werden auch unterschiedlich benannte Duplikate erkannt."}</p></div>`;
    return;
  }
  main.innerHTML = `<p class="muted" style="margin:16px 0">Gleicher Film (gleicher TMDB-Treffer bzw. Titel + Jahr + Edition) oder identische Dateigröße. Die vermutlich beste Version ist grün markiert – bewertet nach Auflösung, Videobitrate und Codec, bei Gleichstand nach HDR und Ton.</p>` +
    S.dups.map((g) => {
      const its = g.items.map((id) => S.byId[id]).filter(Boolean);
      if (!its.length) return "";
      const q = g.quality || {};
      const best = S.byId[q.best];
      return `<div class="dgroup"><h3>${esc(its[0].title)} ${its[0].year ? `<span class="dim">(${its[0].year})</span>` : ""}
        <span class="tag ${g.kind === "size" ? "warn" : ""}">${g.kind === "size" ? "identische Dateigröße" : `${its.length} Kopien`}</span></h3>
        ${q.reason ? `<p class="muted dreason">${esc(q.reason)}</p>` : ""}${qualityWarnings(q)}
        <div class="dcols">${its.map((it) => `<div class="dcol ${it === best ? "best" : ""}" data-id="${it.id}">
          ${posterHTML(it, "mini-poster")}
          <div style="min-width:0">
            <div style="font-weight:650">${esc(it.title)} ${it === best ? `<span class="tag ok">${q.provisional ? "vorläufig beste" : "beste"}</span>` : ""}</div>
            <dl class="kv">${S.folders.length > 1 ? `<dt>Platte</dt><dd class="mono">${esc(it.library)}</dd>` : ""}<dt>Pfad</dt><dd class="mono">${esc(it.dir ? it.dir + "/" : "")}${esc(it.primary)}</dd>
              <dt>Größe</dt><dd>${fmtSize(it.size)}</dd>
              <dt>Auflösung</dt><dd>${esc(it.resolution || "?")}${it.hdr ? " · HDR" : ""}${it.stereo ? " · " + esc(it.stereo) : ""}</dd>
              ${(q.ratings || {})[it.id] ? `<dt>Videobitrate</dt><dd>ca. ${fmtMbit(q.ratings[it.id].video_bitrate)}${it.vcodec ? ` · ${esc(it.vcodec)}` : ""}</dd>` : ""}
              ${it.duration ? `<dt>Laufzeit</dt><dd>${fmtDur(it.duration)}</dd>` : ""}
              ${it.edition ? `<dt>Edition</dt><dd>${esc(it.edition)}</dd>` : ""}
              <dt>Dateien</dt><dd>${it.files}</dd></dl>
            <div style="display:flex;gap:6px"><button class="btn small d-open">Details</button>
              <button class="btn small danger d-trash">${I.trash} Papierkorb</button></div>
          </div></div>`).join("")}</div></div>`;
    }).join("");
  $$(".dcol", main).forEach((el) => {
    el.querySelector(".d-open").onclick = () => openDetail(el.dataset.id);
    el.querySelector(".d-trash").onclick = () => trashItem(el.dataset.id);
  });
}

async function trashItem(id) {
  const it = S.byId[id];
  if (!confirm(`„${it.title}“ (${S.folders.length > 1 ? it.library + ": " : ""}${it.dir || it.primary}, ${fmtSize(it.size)}) in den Papierkorb verschieben?\n\nDer Papierkorb liegt in der Bibliothek (.kodimod-trash) und wird von Kodi ausgelassen. Rückgängig machen ist möglich.`)) return;
  try {
    const r = await api("/api/trash-item", { id });
    toast("In den Papierkorb verschoben", "ok", r.batch ? { label: "Rückgängig", fn: () => undo(r.batch) } : null);
    closeDrawer();
    await loadState();
  } catch (e) { toast(e.message, "err"); }
}

/* ---------------- Umbenennungsliste (rename.json) */
async function exportRenames() {
  let d;
  try { d = await api("/api/renames/export"); } catch (e) { toast(e.message, "err"); return; }
  if (!d.entries.length) { toast("Im Verlauf stehen noch keine Umbenennungen", "err"); return; }
  const file = new File([JSON.stringify(d, null, 1)], "rename.json", { type: "application/json" });
  // iPhone/iPad: Teilen-Menü (Dateien, AirDrop, Nachrichten); sonst normaler Download
  if (matchMedia("(pointer: coarse)").matches && navigator.canShare && navigator.canShare({ files: [file] })) {
    try { await navigator.share({ files: [file] }); return; } catch (e) { if (e.name === "AbortError") return; }
  }
  const a = document.createElement("a");
  a.href = URL.createObjectURL(file); a.download = file.name;
  document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(a.href), 60000);
  toast(`${d.entries.length} Umbenennung(en) exportiert`, "ok");
}

function importRenames() {
  const inp = document.createElement("input");
  inp.type = "file"; inp.accept = ".json,application/json"; inp.hidden = true;
  inp.onchange = async () => {
    const f = inp.files[0]; inp.remove();
    if (!f) return;
    try {
      let data;
      try { data = JSON.parse(await f.text()); } catch (_) { throw new Error("Die Datei ist kein gültiges JSON."); }
      const r = await api("/api/renames/import", { name: f.name, data });
      toast(`${r.entries} Filme in der Liste, ${r.matched} davon hier erkannt` + (r.disputed ? `, ${r.disputed} mit Widerspruch zu TMDB` : "")
        + (r.skipped ? ` (${r.skipped} unbrauchbare Einträge ausgelassen)` : ""), r.matched ? "ok" : "");
      await loadState();
      if (r.matched) showFromList(); else renderRenames();
    } catch (e) { toast(e.message, "err"); }
  };
  document.body.appendChild(inp); inp.click();
}

async function clearRenames() {
  if (!confirm("Importierte Liste entfernen?\n\nBereits umbenannte Filme bleiben umbenannt, nur die Vorschläge aus der Liste verschwinden.")) return;
  try { await api("/api/renames/clear", {}); await loadState(); renderRenames(); toast("Liste entfernt", "ok"); } catch (e) { toast(e.message, "err"); }
}

function showFromList() { closeModal(); S.pfilter = "list"; go("problems"); }

/* Bereich in den Einstellungen; wird einzeln neu gezeichnet, damit andere Eingaben dort erhalten bleiben */
function renderRenames() {
  const box = $("#s-renames"); if (!box) return;
  const r = S.renames;
  box.innerHTML = `<label>Umbenennungsliste</label>
    <div class="rlist">
      <div><div><b>Weitergeben</b><div class="muted">Deine bisherigen Umbenennungen als rename.json. Enthält nur Namen, keine Pfade.</div></div>
        <div class="acts"><button class="btn small" id="rn-export">${I.down} Exportieren</button></div></div>
      ${r ? `<div><div><b>Importiert: ${esc(r.name)}</b><div class="muted">${fmtDate(r.imported)} · ${r.entries} Filme · ${r.matched} offene hier erkannt${r.disputed ? ` · ${r.disputed} mit Widerspruch zu TMDB` : ""}</div></div>
        <div class="acts">${r.matched ? `<button class="btn small" id="rn-show">Anzeigen</button>` : ""}<button class="btn small ghost" id="rn-import">Ersetzen</button><button class="btn small danger" id="rn-clear">Entfernen</button></div></div>`
      : `<div><div><b>Importieren</b><div class="muted">rename.json von jemandem, der dieselben Filme schon benannt hat. Du bekommst nur Vorschläge, umbenannt wird noch nichts.</div></div>
        <div class="acts"><button class="btn small" id="rn-import">${I.up} Importieren</button></div></div>`}
    </div>`;
  $("#rn-export").onclick = exportRenames;
  $("#rn-import").onclick = importRenames;
  if ($("#rn-show")) $("#rn-show").onclick = showFromList;
  if ($("#rn-clear")) $("#rn-clear").onclick = clearRenames;
}

/* ---------------- Verlauf */
async function renderHistory(main) {
  main.innerHTML = `<div class="empty-state">Lade …</div>`;
  let hist, trash;
  try { [hist, trash] = await Promise.all([api("/api/history"), api("/api/trash")]); } catch (e) { main.innerHTML = `<div class="alert err">${esc(e.message)}</div>`; return; }
  const tsize = trash.trash.reduce((a, t) => a + t.size, 0);
  const tfiles = trash.trash.reduce((a, t) => a + t.files, 0);
  let html = `<div class="section-h"><h2>Papierkorb</h2><span class="muted">${tfiles} Datei(en) · ${fmtSize(tsize)}</span><div class="spacer"></div>
    ${S.caps.kodi ? `<button class="btn small" id="kodi-refresh">Kodi aktualisieren</button>` : ""}
    <button class="btn small danger" id="trash-empty" ${tfiles ? "" : "disabled"}>${I.trash} Endgültig leeren</button></div>`;
  html += `<div class="section-h"><h2>Änderungsverlauf</h2></div>`;
  if (!hist.history.length) html += `<div class="empty-state"><h3>Noch keine Änderungen</h3></div>`;
  html += `<div class="plist">${hist.history.map((b) => `<div class="dgroup" style="margin:0">
    <div style="display:flex;gap:12px;align-items:center">
      <div><div style="font-weight:650">${esc(b.label)}</div><div class="dim" style="font-size:12px">${fmtDate(b.time)} · ${b.ops.length} Aktion(en)${b.errors.length ? ` · <span style="color:var(--err)">${b.errors.length} Fehler</span>` : ""}</div></div>
      <div class="spacer"></div>
      ${b.undone ? '<span class="tag">rückgängig gemacht</span>' : b.ops.length ? `<button class="btn small" data-undo="${b.id}">${I.undo} Rückgängig</button>` : ""}
      <button class="btn small ghost" data-toggle>Details</button>
    </div>
    <div class="plan" style="display:none">${b.ops.map(opHTML).join("")}${b.errors.map((e) => `<div class="alert err">${esc(e)}</div>`).join("")}</div>
  </div>`).join("")}</div>`;
  main.innerHTML = html;
  $$("[data-toggle]", main).forEach((b) => b.onclick = () => { const p = b.closest(".dgroup").querySelector(".plan"); p.style.display = p.style.display === "none" ? "" : "none"; });
  $$("[data-undo]", main).forEach((b) => b.onclick = async () => { b.disabled = true; await undo(b.dataset.undo); renderHistory(main); });
  const te = $("#trash-empty", main);
  if (te) te.onclick = async () => {
    const v = prompt(`Papierkorb (${fmtSize(tsize)}) endgültig löschen? Das kann NICHT rückgängig gemacht werden.\n\nZum Bestätigen LEEREN eingeben:`);
    if (v !== "LEEREN") return;
    try { const r = await api("/api/trash/empty", { confirm: "LEEREN" }); toast(`${fmtSize(r.freed)} freigegeben`, "ok"); renderHistory(main); } catch (e) { toast(e.message, "err"); }
  };
  const pr = $("#kodi-refresh", main);
  if (pr) pr.onclick = kodiRefresh;
}

function opHTML(o) {
  const rel = (p) => p ? p.replace(/\\/g, "/") : "";
  const short = (p) => { const parts = rel(p).split("/"); return parts.slice(-2).join("/"); };
  const label = { move: "verschieben", mkdir: "neu", trash: "papierkorb", rmdir: "entfernt", rmdir_if_empty: "aufräumen" }[o.op] || o.op;
  if (o.op === "move") return `<div class="op"><span class="k move">${label}</span><div><div class="from">${esc(o.src_rel || short(o.src))}</div><div class="to">${esc(o.dst_rel || short(o.dst))}</div></div></div>`;
  if (o.op === "trash") return `<div class="op"><span class="k trash">${label}</span><div class="from">${esc(o.src_rel || short(o.src))}</div></div>`;
  if (o.op === "rmdir_if_empty") return `<div class="op"><span class="k rmdir_if_empty">${label}</span><div class="dim">${esc(o.path_rel || short(o.path))} (falls leer)</div></div>`;
  return `<div class="op"><span class="k ${o.op}">${label}</span><div class="to">${esc(o.path_rel || short(o.path))}</div></div>`;
}

async function undo(batch) {
  try {
    const r = await api("/api/undo", { batch });
    if (r.errors && r.errors.length) toast("Teilweise rückgängig: " + r.errors.join(" · "), "err");
    else toast("Rückgängig gemacht", "ok");
    await loadState();
  } catch (e) { toast(e.message, "err"); }
}

async function kodiRefresh() {
  try { await api("/api/kodi/refresh", {}); toast("Kodi liest die Bibliothek neu ein", "ok"); } catch (e) { toast(e.message, "err"); }
}

/* ================================================================== Detail-Drawer */
async function openDetail(id) {
  S.drawerId = id;
  $("#drawer-body").innerHTML = `<div class="d-hero"><div class="mini-poster shimmer"></div></div>`;
  $("#drawer").classList.add("on"); $("#scrim").classList.add("on"); syncLock();
  let d;
  try { d = await api(`/api/item/${id}`); } catch (e) { $("#drawer-body").innerHTML = `<div class="d-body"><div class="alert err">${esc(e.message)}</div></div>`; return; }
  const m = d.match || {};
  const s = d.suggestion;
  const quick = s && !s.conflict && d.needs_fix && !isDisputed(d);
  const files = [];
  const icon = (k) => `<span class="k">${k}</span>`;
  files.push(`<div>${icon("📁")}<b>${esc(d.dir || "(Bibliothekswurzel)")}</b></div>`);
  d.file_list.forEach((f) => files.push(`<div>${icon("🎬")}${esc(f.name)}<span class="sz">${fmtSize(f.size)}</span></div>`));
  d.subs.forEach((n) => files.push(`<div>${icon("💬")}${esc(n)}</div>`));
  [...d.images, ...d.folder_files].forEach((n) => files.push(`<div>${icon("🖼")}<span class="dim">${esc(n)}</span></div>`));
  d.nfos.forEach((n) => files.push(`<div>${icon("📄")}<span class="dim">${esc(n)}</span></div>`));
  d.extras_dirs.forEach((n) => files.push(`<div>${icon("📁")}<span class="dim">${esc(n)}/ (Extras)</span></div>`));
  d.junk.forEach((n) => files.push(`<div>${icon("🗑")}<span style="color:var(--err)">${esc(n)}</span></div>`));

  const dprob = durationProblem(d);
  const tech = (dprob ? `<div class="alert ${d.media_state === "pending" ? "info" : "warn"}" style="margin-bottom:8px">${esc(dprob)}</div>` : "")
    + d.file_list.filter((f) => f.media && !f.media.error).map((f) => {
    const md = f.media;
    const audio = (md.audio || []).map((a) => `${a.lang || "?"} ${a.codec || ""}${a.ch ? " " + a.ch + "ch" : ""}`).join(", ");
    return `<dl class="kv">${d.file_list.length > 1 ? `<dt>Datei</dt><dd class="mono">${esc(f.name)}</dd>` : ""}
      <dt>Video</dt><dd>${md.width || "?"}×${md.height || "?"} · ${esc(md.vcodec || "?")}${md.hdr ? " · HDR" : ""}</dd>
      ${f.stereo ? `<dt>3D</dt><dd>${esc(f.stereo)}${f.stereo === "3D MVC" ? " – braucht ein Abspielgerät, das Blu-ray 3D dekodieren kann" : ""}</dd>` : ""}
      <dt>Laufzeit</dt><dd>${fmtDur(md.duration)}</dd>
      ${md.bitrate ? `<dt>Bitrate</dt><dd>${(md.bitrate / 1e6).toFixed(1)} Mbit/s</dd>` : ""}
      ${audio ? `<dt>Audio</dt><dd>${esc(audio)}</dd>` : ""}
      ${md.subs && md.subs.length ? `<dt>Untertitel</dt><dd>${esc(md.subs.join(", "))}</dd>` : ""}
      ${md.title ? `<dt>Eingebetteter Titel</dt><dd>${esc(md.title)}</dd>` : ""}</dl>`;
  }).join("");

  $("#drawer-body").innerHTML = `
    <div class="d-hero">
      ${m.backdrop ? `<div class="bg" style="background-image:url('${esc(m.backdrop)}')"></div>` : ""}
      <button class="btn icon ghost d-close" id="d-close">${I.close}</button>
      ${posterHTML(d, "mini-poster")}
      <div class="info">
        <h2>${esc(d.title || d.primary)}</h2>
        <div class="muted">${[d.year, d.edition, d.stereo, fmtDur(d.duration), d.resolution, fmtSize(d.size)].filter(Boolean).map(esc).join("  ·  ")}</div>
        ${d.imdb != null || d.rt != null ? `<div class="d-ratings">
          ${d.imdb != null ? `<a class="rp big imdb" href="https://www.imdb.com/title/${esc(d.imdb_id)}/" target="_blank" rel="noopener"><b>IMDb</b>${d.imdb.toFixed(1).replace(".", ",")}<small>${fmtVotes(d.imdb_votes)}</small></a>` : ""}
          ${d.rt != null ? `<a class="rp big rt ${d.rt >= 60 ? "fresh" : "rotten"}" href="https://www.rottentomatoes.com/search?search=${encodeURIComponent((m.original_title || d.title || ""))}" target="_blank" rel="noopener"><b>${d.rt >= 60 ? "🍅" : "🥀"}</b>${d.rt} %<small>Rotten Tomatoes</small></a>` : ""}
          ${d.metascore != null ? `<span class="rp big meta ${d.metascore >= 61 ? "good" : d.metascore >= 40 ? "mid" : "bad"}"><b>${d.metascore}</b><small>Metascore</small></span>` : ""}
        </div>` : ""}
        ${m.id ? `<div style="margin-top:8px;display:flex;gap:6px;flex-wrap:wrap">${m.vote ? `<span class="tag">TMDB ★ ${Number(m.vote).toFixed(1)}</span>` : ""}
          <a class="tag" href="https://www.themoviedb.org/movie/${m.id}" target="_blank" rel="noopener">TMDB ${I.ext}</a>
          ${m.original_title && m.original_title !== m.title ? `<span class="tag">${esc(m.original_title)}</span>` : ""}</div>` : ""}
      </div>
    </div>
    <div class="d-body">
      ${m.overview ? `<p class="overview">${esc(m.overview)}</p>` : ""}
      ${d.file_parse && d.file_parse.mediathek ? `<div class="alert info"><b>Aus MediathekView</b> · Thema: ${esc(d.file_parse.mediathek.thema)}${d.mt_info && d.mt_info.Sender ? ` · ${esc(d.mt_info.Sender)}` : ""}
        ${!m.overview && d.mt_info && d.mt_info.Beschreibung ? `<div class="dim" style="margin-top:6px">${esc(d.mt_info.Beschreibung)}</div>` : ""}</div>` : ""}
      <div style="display:flex;gap:8px;flex-wrap:wrap;margin-top:14px">
        ${quick ? `<button class="btn primary" id="d-quick">${I.check} Vorschlag übernehmen</button>` : ""}
        <button class="btn ${quick ? "" : "primary"}" id="d-ident">${I.edit} Identifizieren &amp; umbenennen</button>
        <button class="btn danger" id="d-trash">${I.trash}</button>
      </div>
      ${s && s.conflict ? `<div class="alert warn">${esc(s.conflict)} (${esc(s.show)})</div>` : ""}
      ${s && !s.conflict && d.needs_fix && !quick ? `<div class="d-sec"><h4>Vorschlag</h4>${disputePicker(s)}</div>` : ""}
      ${quick ? `<div class="d-sec"><h4>Vorschlag</h4><div class="preview-name"><span class="lbl">${s.source === "list" ? `aus der importierten Liste${s.tmdb_state === "ok" ? " · TMDB bestätigt" : ""}` : s.source === "tmdb" ? `TMDB-Treffer · ${Math.round(s.confidence * 100)} % sicher` : "aus dem Namen abgeleitet"}</span>${esc(s.show)}</div></div>` : ""}
      <div class="d-sec"><h4>Status</h4>
        ${d.issues_full.length ? d.issues_full.map((i) => `<div class="issue"><span class="sdot ${i.severity === "info" ? "ok" : i.severity}"></span><div>${esc(i.text)}</div></div>`).join("")
          : `<div class="issue"><span class="sdot ok"></span><div>Passt zum gewählten Format.</div></div>`}
      </div>
      <div class="d-sec"><h4>Dateien</h4><div class="filelist">${files.join("")}</div><div class="dim mono" style="margin-top:6px;font-size:11px;overflow-wrap:anywhere">${esc(d.dir_abs)}</div></div>
      ${tech ? `<div class="d-sec"><h4>Technik</h4>${tech}</div>` : ""}
      ${d.duplicates.length ? `<div class="d-sec"><h4>Weitere Kopien</h4>${d.quality && d.quality.reason ? `<div class="alert info"><b>${d.quality.best === d.id ? "Diese Kopie ist die beste." : "Eine andere Kopie ist besser."}</b> ${esc(d.quality.reason)}</div>` : ""}${qualityWarnings(d.quality)}${d.duplicates.map((x) => `<div class="issue" style="cursor:pointer" data-dup="${x.id}"><span class="sdot ${d.quality && d.quality.best === x.id ? "ok" : "warn"}"></span><div><b>${esc(x.title)}</b>${d.quality && d.quality.best === x.id ? ' <span class="tag ok">beste</span>' : ""} <span class="dim">· ${fmtSize(x.size)} · ${esc(x.resolution || "")}</span><div class="mono dim">${esc(x.dir || x.primary)}</div></div></div>`).join("")}</div>` : ""}
    </div>`;
  $("#d-close").onclick = closeDrawer;
  $("#d-ident").onclick = () => openIdentify(id);
  $("#d-trash").onclick = () => trashItem(id);
  const q = $("#d-quick");
  if (q) q.onclick = async () => { await quickApply(id, q); closeDrawer(); };
  $$("#drawer-body .p-src").forEach((b) => b.onclick = async () => { await quickApply(id, b, b.dataset.src === "tmdb"); closeDrawer(); });
  $$("[data-dup]").forEach((el) => el.onclick = () => openDetail(el.dataset.dup));
}

function closeDrawer() { S.drawerId = null; $("#drawer").classList.remove("on"); $("#scrim").classList.remove("on"); syncLock(); }

/* Hintergrund sperren, solange ein Overlay offen ist (sonst scrollt iOS die Seite dahinter mit) */
function syncLock() {
  const open = $("#drawer").classList.contains("on") || $("#modal").classList.contains("on") || !!$(".lightbox");
  document.documentElement.classList.toggle("lock", open);
}

/* ================================================================== Modal */
function openModal(html, narrow = false) {
  TOUR = null;
  const box = $("#modal-box");
  box.className = "modal" + (narrow ? " narrow" : "");
  box.innerHTML = html;
  $("#modal").classList.add("on"); syncLock();
  $$("[data-close]", box).forEach((b) => b.onclick = closeModal);
}
function closeModal() {
  TOUR = null;
  // „Anpassen“ aus dem Auto-Fix heraus: beim Schließen zurück zur Liste (mit Häkchen & Position)
  const back = ID && AF_RETURN ? AF_RETURN : null;
  $("#modal").classList.remove("on"); ID = null;
  if (back) { openAutofix(back); return; }
  AF_RETURN = null;
  syncLock();
}
$("#modal").addEventListener("mousedown", (e) => { if (e.target.id === "modal") closeModal(); });

/* ---------------- Identifizieren & umbenennen */
let ID = null;
let AF_RETURN = null; // Stand der Auto-Fix-Liste, solange daraus ein Film angepasst wird

async function openIdentify(id) {
  closeDrawer();
  let d;
  try { d = await api(`/api/item/${id}`); } catch (e) { toast(e.message, "err"); return; }
  const s = d.suggestion || {};
  const m = d.match || {};
  const p = d.parsed || {};
  const list = s.source === "list";   // TMDB-Treffer dann nur übernehmen, wenn er denselben Film meint
  ID = {
    d, sel: m.id && (!list || s.tmdb_id === m.id) ? m : null, results: [],
    stereo: null, stereo0: d.stereo === "2D + 3D" ? null : d.stereo || "none",   // null = gemischt bzw. nichts geändert
    title: s.title || p.title || "", year: s.year || p.year || "", edition: s.edition || p.edition || "",
    tmdb_id: s.tmdb_id || (list ? null : m.id || p.tmdb) || null, imdb_id: s.imdb_id || (list ? null : m.imdb_id || p.imdb) || null,
    original_title: s.original_title || null,
    idTag: (await settingsCache()).folder_id_tag || "none", trashJunk: true, titleVariant: "local",
  };
  const cur = d.dir ? `${d.dir}/${d.primary}` : d.primary;

  const hints = [];
  const addHint = (label, title, year) => { if (title && !hints.some((h) => h.title === title)) hints.push({ label, title, year }); };
  const mt = d.file_parse && d.file_parse.mediathek;
  if (list) addHint("Liste", s.title, s.year);
  if (d.mt_info && d.mt_info.Titel) addHint("Infodatei", d.mt_info.Titel, null);
  if (mt) mt.candidates.forEach((c, i) => addHint(i ? "Variante" : "Mediathek", c, null));
  (d.parsed.alt_titles || []).forEach((c) => addHint("Variante", c, null));
  if (d.folder_parse) addHint("Ordner", d.folder_parse.title, d.folder_parse.year);
  if (d.file_parse) addHint("Datei", d.file_parse.title, d.file_parse.year);
  if (d.embedded_title) addHint("Eingebettet", d.embedded_title, null);
  if (m.title) addHint("TMDB", m.title, m.year);
  if (m.original_title) addHint("Original", m.original_title, m.year);

  const st3d = (await settingsCache()).stereo_labels || {};
  const fracs = [0.12, 0.32, 0.55, 0.78];
  openModal(`
    <div class="m-head">${AF_RETURN ? `<button class="btn small ghost" data-close title="Zurück zur Auto-Fix-Liste" style="flex:none">${I.back} Auto-Fix</button>` : ""}<div style="min-width:0"><h3>Film identifizieren &amp; umbenennen</h3><div class="sub" title="${esc(cur)}">${esc(cur)}</div></div>
      <div class="spacer"></div><button class="btn icon ghost" data-close>${I.close}</button></div>
    <div class="m-body"><div class="idgrid">
      <div>
        <label>Hinweise aus Namen &amp; Datei</label>
        <div class="hints">${hints.map((h, i) => `<button class="hint" data-hint="${i}" title="Als Suche verwenden"><b>${esc(h.label)}</b>${esc(h.title)}${h.year ? ` (${h.year})` : ""}</button>`).join("") || '<span class="dim">keine</span>'}</div>
        ${isDisputed(d) ? `<div class="alert warn" style="margin-top:10px">Liste und TMDB nennen verschiedene Filme. Liste: <b>${esc(s.show)}</b>, TMDB: <b>${esc(s.alt.show)}</b>. Eingetragen ist der Vorschlag aus der Liste.</div>` : ""}
        ${mt ? `<div class="alert info" style="margin-top:10px"><b>MediathekView</b> · Thema: ${esc(mt.thema)}${d.mt_info && d.mt_info.Sender ? ` · ${esc(d.mt_info.Sender)}` : ""}
          ${d.parsed.truncated ? "<br>Der Titel ist evtl. abgeschnitten – die Suche berücksichtigt Präfix-Treffer und die Laufzeit." : ""}
          ${d.mt_info && d.mt_info.Beschreibung ? `<div class="dim" style="margin-top:6px;font-size:12px">${esc(d.mt_info.Beschreibung.slice(0, 300))}…</div>` : ""}</div>` : ""}
        <div class="hints" style="margin-top:8px">
          ${d.duration ? `<span class="tag">⏱ ${fmtDur(d.duration)}</span>` : `<span class="tag warn" title="${esc(durationProblem(d))}">⏱ ?</span>`}
          ${d.resolution ? `<span class="tag">${esc(d.resolution)}</span>` : ""}
          <span class="tag">${fmtSize(d.size)}</span>
          ${d.file_list.length > 1 ? `<span class="tag">${d.file_list.length} Dateien</span>` : ""}
        </div>
        ${S.caps.ffmpeg ? `<div class="sep"></div><label>Szenen aus dem Film</label>
          <div class="frames">${fracs.map((f) => `<div class="fr shimmer" data-f="${f}" title="Stelle im Film – antippen, um dorthin zu springen"><img src="/api/thumb/${d.id}?f=${f}" alt="" onload="this.classList.add('loaded');this.parentNode.classList.remove('shimmer')" onerror="this.parentNode.classList.remove('shimmer');this.remove()"><span>${filmPos(d, f)}</span></div>`).join("")}</div>
          <div class="scrub">
            <div class="scrub-view" id="sc-view" title="Antippen zum Vergrößern"><img id="sc-img" alt=""><div class="sc-hint">Regler ziehen, um durch den Film zu spulen</div><span id="sc-time"></span></div>
            <input type="range" id="sc-range" min="0.5" max="99.5" step="0.5" value="50" aria-label="Position im Film">
          </div>
          <div class="help">Bei 3D siehst du hier die Anordnung: zwei Bilder nebeneinander (SBS) oder übereinander (TAB). Zeitangabe = Stelle im Film. Bild oben antippen springt dorthin; großes Bild antippen vergrößert es.</div>` :
          `<div class="sep"></div><div class="help">Tipp: Mit <code>ffmpeg</code> zeigt dieses Fenster Standbilder aus dem Film. Installieren mit <code>${esc(S.caps.ffmpeg_hint)}</code>, danach das Programm neu starten.</div>`}
        <div class="sep"></div>
        <label>Aktuelle Dateien</label>
        <div class="filelist">${d.file_list.map((f) => `<div>${esc(f.name)}<span class="sz">${fmtSize(f.size)}</span></div>`).join("")}${d.subs.map((n) => `<div class="dim">${esc(n)}</div>`).join("")}</div>
      </div>
      <div>
        ${S.caps.tmdb ? `<label>Online suchen (TMDB)</label>
          <div class="searchrow"><input id="id-q" placeholder="Titel" value="${esc(ID.title)}"><input id="id-y" placeholder="Jahr" value="${esc(ID.year || "")}"><button class="btn" id="id-search">${I.search} Suchen</button></div>
          <div class="results" id="id-results"></div>` :
          `<div class="alert info">Für die Online-Suche mit Postern einen kostenlosen <a href="https://www.themoviedb.org/settings/api" target="_blank" rel="noopener">TMDB-API-Key</a> in den <a href="#" onclick="openSettings();return false">Einstellungen</a> hinterlegen. Titel und Jahr lassen sich auch manuell eintragen.</div>`}
        <div class="sep"></div>
        <div class="form-grid">
          <div><label>Titel</label><input id="id-title" value="${esc(ID.title)}"></div>
          <div><label>Jahr</label><input id="id-year" inputmode="numeric" value="${esc(ID.year || "")}"></div>
          <div class="full" id="id-variant"></div>
          <div><label>Edition (optional)</label><input id="id-edition" list="editions" value="${esc(ID.edition || "")}" placeholder="z.B. Director's Cut">
            <datalist id="editions">${["Director's Cut", "Extended", "Unrated", "Uncut", "Theatrical", "Final Cut", "Remastered", "IMAX", "Special Edition", "Collector's Edition"].map((e) => `<option value="${e}">`).join("")}</datalist></div>
          ${ID.stereo0 ? `<div class="full"><label>3D</label><select id="id-3d"><option value="none">kein 3D</option>${Object.entries(st3d).map(([k, t]) => `<option value="${k}">${k} (${t})</option>`).join("")}</select></div>` : ""}
          <div ${S.caps.id_in_name ? "" : "hidden"}><label>ID im Namen</label><select id="id-tag"><option value="none">keine</option><option value="tmdb">TMDB</option><option value="imdb">IMDb</option></select></div>
          ${d.junk.length ? `<div class="full"><label style="display:flex;gap:8px;align-items:center;color:var(--text);font-weight:500"><input type="checkbox" id="id-junk" checked> ${d.junk.length} Junk-Datei(en) in den Papierkorb (${esc(d.junk.slice(0, 3).join(", "))}${d.junk.length > 3 ? " …" : ""})</label></div>` : ""}
        </div>
        <div id="id-preview" style="margin-top:16px"></div>
      </div>
    </div></div>
    <div class="m-foot"><span class="dim" style="font-size:12.5px">Alle Änderungen lassen sich im Verlauf rückgängig machen.</span><div class="spacer"></div>
      <button class="btn ghost" data-close>Abbrechen</button>
      ${S.caps.tmdb ? `<button class="btn" id="id-matchonly" title="Nur den TMDB-Treffer merken (Poster/Duplikate), nichts umbenennen" disabled>Nur zuordnen</button>` : ""}
      <button class="btn primary" id="id-apply" disabled>${I.check} Umbenennen</button></div>`);

  $("#id-tag").value = ID.idTag;
  $$("[data-hint]").forEach((b) => b.onclick = () => {
    const h = hints[+b.dataset.hint];
    if ($("#id-q")) { $("#id-q").value = h.title; $("#id-y").value = h.year || ""; doSearch(); }
    else { $("#id-title").value = h.title; if (h.year) $("#id-year").value = h.year; syncForm(); }
  });
  setupScrubber(d);
  ["id-title", "id-year", "id-edition"].forEach((k) => $("#" + k).oninput = syncForm);
  $("#id-tag").onchange = syncForm;
  if ($("#id-3d")) {
    $("#id-3d").value = ID.stereo0;
    $("#id-3d").onchange = () => { ID.stereo = $("#id-3d").value; syncForm(); };
  }
  if ($("#id-junk")) $("#id-junk").onchange = syncForm;
  if ($("#id-search")) {
    $("#id-search").onclick = doSearch;
    $("#id-q").onkeydown = $("#id-y").onkeydown = (e) => { if (e.key === "Enter") doSearch(); };
  }
  $("#id-apply").onclick = applyIdentify;
  if ($("#id-matchonly")) $("#id-matchonly").onclick = matchOnly;
  renderVariant();
  syncForm();
  if (S.caps.tmdb && ID.title) doSearch();
}

let _settingsCache = null;
async function settingsCache() {
  if (!_settingsCache) { try { const r = await api("/api/settings"); _settingsCache = { ...r.settings, stereo_labels: r.stereo_labels }; } catch (_) { _settingsCache = {}; } }
  return _settingsCache;
}

async function doSearch() {
  if (!ID) return;
  const q = $("#id-q").value.trim(), y = $("#id-y").value.trim();
  const box = $("#id-results");
  if (!q) return;
  box.innerHTML = [1, 2, 3].map(() => `<div class="result"><div class="mini-poster shimmer"></div><div><div class="shimmer" style="height:14px;width:60%;border-radius:4px"></div></div></div>`).join("");
  try {
    const r = await api(`/api/tmdb/search?q=${encodeURIComponent(q)}&year=${encodeURIComponent(y)}`);
    ID.results = r.results;
    renderResults();
    // Laufzeiten der Top-Treffer nachladen, um sie mit der Datei zu vergleichen
    if (ID.d.duration) {
      r.results.slice(0, 6).forEach(async (res) => {
        try { const det = await api(`/api/tmdb/movie/${res.id}`); res.runtime = det.runtime; res.imdb_id = det.imdb_id; if (ID && ID.results === r.results) renderResults(); } catch (_) { }
      });
    }
  } catch (e) { box.innerHTML = `<div class="alert err">${esc(e.message)}</div>`; }
}

function runtimeBadge(runtimeMin) {
  if (!runtimeMin || !ID.d.duration) return "";
  const fileMin = ID.d.duration / 60;
  const diff = Math.abs(fileMin - runtimeMin);
  const cls = diff <= 4 ? "ok" : diff <= 12 ? "warn" : "error";
  const txt = diff <= 4 ? "Laufzeit passt" : `Laufzeit ±${Math.round(diff)} min`;
  return `<span class="tag ${cls}" title="Datei: ${Math.round(fileMin)} min · TMDB: ${runtimeMin} min">⏱ ${txt}</span>`;
}

function renderResults() {
  const box = $("#id-results");
  if (!box) return;
  if (!ID.results.length) { box.innerHTML = `<div class="dim" style="padding:8px">Keine Treffer – anderen Suchbegriff oder ohne Jahr probieren.</div>`; return; }
  box.innerHTML = ID.results.map((r, i) => `<div class="result ${ID.sel && ID.sel.id === r.id ? "sel" : ""}" data-r="${i}">
    ${posterHTML({ id: "x", title: r.title, year: r.year, poster: r.poster, issues: [] }, "mini-poster")}
    <div style="min-width:0"><div class="rt">${esc(r.title)} <span class="dim">${r.year || ""}</span></div>
      ${r.original_title && r.original_title !== r.title ? `<div class="ro">${esc(r.original_title)}</div>` : ""}
      <div class="tags" style="margin-top:4px">${runtimeBadge(r.runtime)}${r.vote ? `<span class="tag">★ ${Number(r.vote).toFixed(1)}</span>` : ""}</div>
      <div class="ov">${esc(r.overview)}</div></div></div>`).join("");
  $$("[data-r]", box).forEach((el) => el.onclick = () => selectResult(ID.results[+el.dataset.r]));
}

async function selectResult(r) {
  ID.sel = r;
  renderResults();
  try {
    const det = await api(`/api/tmdb/movie/${r.id}`);
    Object.assign(r, { runtime: det.runtime, imdb_id: det.imdb_id });
    ID.sel = Object.assign({}, r, det);
  } catch (_) { }
  const st = await settingsCache();
  ID.titleVariant = st.title_language === "original" ? "original" : "local";
  ID.original_title = ID.sel.original_title || null;
  ID.tmdb_id = r.id; ID.imdb_id = ID.sel.imdb_id || null;
  $("#id-title").value = ID.titleVariant === "original" ? (ID.sel.original_title || ID.sel.title) : ID.sel.title;
  if (ID.sel.year) $("#id-year").value = ID.sel.year;
  renderVariant();
  renderResults();
  syncForm();
}

function renderVariant() {
  const box = $("#id-variant");
  const sel = ID.sel;
  if (!sel || !sel.original_title || sel.original_title === sel.title) { box.innerHTML = ""; return; }
  box.innerHTML = `<label>Titel-Variante</label><div class="radio-row">
    <label><input type="radio" name="tv" value="local" ${ID.titleVariant === "local" ? "checked" : ""}><span>${esc(sel.title)}</span></label>
    <label><input type="radio" name="tv" value="original" ${ID.titleVariant === "original" ? "checked" : ""}><span>${esc(sel.original_title)} (Original)</span></label></div>`;
  $$("input[name=tv]", box).forEach((r) => r.onchange = () => {
    ID.titleVariant = r.value;
    $("#id-title").value = r.value === "original" ? sel.original_title : sel.title;
    syncForm();
  });
}

function formBody() {
  return {
    id: ID.d.id, stereo: ID.stereo, title: $("#id-title").value, year: $("#id-year").value, edition: $("#id-edition").value,
    tmdb_id: ID.tmdb_id, imdb_id: ID.imdb_id, original_title: ID.original_title, id_tag: $("#id-tag").value,
    trash_junk: $("#id-junk") ? $("#id-junk").checked : false,
  };
}

const syncForm = debounce(async () => {
  if (!ID) return;
  // Manuell geänderter Titel/Jahr, der nicht zum TMDB-Treffer passt -> IDs behalten nur bei Treffer
  const box = $("#id-preview");
  const apply = $("#id-apply");
  const mo = $("#id-matchonly");
  if (mo) mo.disabled = !ID.tmdb_id;
  const body = formBody();
  if (!body.title.trim() || !body.year) {
    box.innerHTML = `<div class="alert warn">Titel und Erscheinungsjahr angeben – Kodi braucht beides zur sicheren Zuordnung.</div>`;
    apply.disabled = true; return;
  }
  try {
    const plan = await api("/api/plan", body);
    ID.plan = plan;
    box.innerHTML = `<div class="preview-name"><span class="lbl">Neuer Name</span>${esc(plan.name)}${esc((ID.d.primary.match(/\.[^.]+$/) || [""])[0])}</div>
      ${plan.noop ? `<div class="alert info">Bereits korrekt benannt – keine Änderungen nötig.</div>` :
        `<div class="plan">${plan.ops.map(opHTML).join("")}</div>`}
      ${plan.warnings.map((w) => `<div class="alert warn">${esc(w)}</div>`).join("")}`;
    // nur die 3D-Angabe geändert, Name passt schon: trotzdem speichern können
    const only3d = plan.noop && ID.stereo;
    apply.disabled = plan.noop && !only3d;
    apply.innerHTML = `${I.check} ${only3d ? "3D-Angabe speichern" : "Umbenennen"}`;
  } catch (e) {
    box.innerHTML = `<div class="alert err">${esc(e.message)}</div>`;
    apply.disabled = true;
  }
}, 220);

/* Stelle im Film als Zeit ("0:16:20"), ohne bekannte Laufzeit als Prozent */
function fmtClock(sec) {
  sec = Math.max(0, Math.round(sec));
  const h = Math.floor(sec / 3600), m = Math.floor(sec / 60) % 60, s = sec % 60;
  return `${h}:${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
}
function filmPos(d, f) { return d.duration ? fmtClock(d.duration * f) : `${Math.round(f * 100)} %`; }

function showLightbox(src) {
  const lb = document.createElement("div"); lb.className = "lightbox"; lb.innerHTML = `<img src="${src}">`;
  lb.onclick = () => lb.remove(); document.body.appendChild(lb);
}

/* Durch den Film spulen: Regler -> Standbild an der Stelle (nur das zuletzt gewählte wird geladen) */
function setupScrubber(d) {
  const range = $("#sc-range"), view = $("#sc-view"), img = $("#sc-img"), time = $("#sc-time");
  if (!range) return;
  let ctrl = null, url = null;
  const label = () => {
    const f = range.value / 100;
    time.textContent = d.duration ? `${fmtClock(d.duration * f)} / ${fmtClock(d.duration)}` : `${(+range.value).toFixed(1)} %`;
  };
  const load = debounce(async () => {
    if (ctrl) ctrl.abort();
    ctrl = new AbortController();
    view.classList.add("loading");
    try {
      const r = await fetch(`/api/thumb/${d.id}?f=${(range.value / 100).toFixed(3)}&w=960`, { signal: ctrl.signal });
      if (!r.ok) throw new Error();
      const blob = await r.blob();
      if (url) URL.revokeObjectURL(url);
      url = URL.createObjectURL(blob);
      img.src = url;
      view.classList.add("has");
      view.classList.remove("loading");
    } catch (e) {
      if (e.name !== "AbortError") view.classList.remove("loading");
    }
  }, 160);
  range.oninput = () => { label(); load(); };
  label();
  $$(".frames .fr").forEach((fr) => fr.onclick = () => {
    range.value = (+fr.dataset.f * 100).toFixed(1);
    label(); load();
    view.scrollIntoView({ block: "nearest", behavior: "smooth" });
  });
  view.onclick = () => { if (view.classList.contains("has")) showLightbox(img.src); };
}

async function applyIdentify() {
  const btn = $("#id-apply");
  btn.disabled = true;
  btn.innerHTML = "Wird umbenannt …";
  try {
    const r = await api("/api/apply", formBody());
    const folder = ID.plan && ID.plan.name.split("/").pop();
    closeModal();
    if (r.errors && r.errors.length) toast(r.errors.join(" · "), "err");
    else if (r.noop) toast("3D-Angabe gespeichert", "ok");
    else toast(`Umbenannt in „${folder}“`, "ok", r.batch ? { label: "Rückgängig", fn: () => undo(r.batch) } : null);
    await loadState();
  } catch (e) { toast(e.message, "err"); btn.disabled = false; btn.innerHTML = `${I.check} Umbenennen`; }
}

async function matchOnly() {
  try {
    await api("/api/match", { id: ID.d.id, tmdb_id: ID.tmdb_id });
    closeModal();
    toast("TMDB-Treffer zugeordnet", "ok");
    await loadState();
  } catch (e) { toast(e.message, "err"); }
}

/* ---------------- Auto-Fix */
async function openAutofix(restore = null) {
  AF_RETURN = null;
  if (!restore) openModal(`<div class="m-head"><h3>Auto-Fix</h3><div class="spacer"></div><button class="btn icon ghost" data-close>${I.close}</button></div>
    <div class="m-body"><div class="empty-state">Berechne Vorschläge …</div></div>`);
  let props;
  try { props = (await api("/api/autofix")).proposals; } catch (e) { toast(e.message, "err"); closeModal(); return; }
  // vorherige Auswahl übernehmen; neue Einträge bekommen den Standard
  const wasChecked = (p) => restore && p.id in restore.checked ? restore.checked[p.id] : p.status === "ready";
  const stLabel = { ready: ["ok", "bereit"], check: ["warn", "prüfen"], conflict: ["error", "Konflikt"], manual: ["", "manuell"] };
  const actionable = props.filter((p) => p.status === "ready" || p.status === "check");
  openModal(`
    <div class="m-head"><div><h3>Auto-Fix</h3><div class="sub" style="font-family:inherit">${actionable.length} Film(e) automatisch korrigierbar · ${props.length - actionable.length} brauchen Handarbeit</div></div>
      <div class="spacer"></div><button class="btn icon ghost" data-close>${I.close}</button></div>
    <div class="m-body">
      ${!props.length ? `<div class="empty-state"><div class="big">✨</div><h3>Nichts zu tun</h3></div>` : `
      <div class="toolbar" style="margin-top:0">
        <button class="btn small" id="af-all">Alle sicheren</button><button class="btn small ghost" id="af-none">Keine</button>
        <div class="spacer"></div>
        <label style="display:flex;gap:8px;align-items:center;margin:0;color:var(--text);font-weight:500"><input type="checkbox" id="af-junk" ${restore && restore.junk ? "checked" : ""}> Junk-Dateien in Papierkorb</label>
      </div>
      <div class="table-wrap"><table class="af-table"><tbody>${props.map((p) => `<tr>
        <td class="cb">${p.status === "ready" || p.status === "check" ? `<input type="checkbox" class="afcb" value="${p.id}" ${wasChecked(p) ? "checked" : ""}>` : ""}</td>
        <td style="width:90px"><span class="tag ${stLabel[p.status][0]}">${stLabel[p.status][1]}</span></td>
        <td><div class="rename" style="margin:0"><span class="from">${esc(p.from)}</span>${p.to ? `<span class="to">${esc(p.to)}</span>` : ""}</div>
          ${p.reason ? `<div class="dim" style="font-size:12px;margin-top:3px">${esc(p.reason)}</div>` : ""}
          ${p.suggestion ? `<div class="tags" style="margin-top:4px">${whyTags(p.suggestion)}</div>` : ""}</td>
        <td style="width:110px;text-align:right"><button class="btn small ghost" data-edit="${p.id}">${I.edit} Anpassen</button></td></tr>`).join("")}</tbody></table></div>`}
    </div>
    <div class="m-foot"><span class="dim" style="font-size:12.5px">Vorhandene Dateien werden nie überschrieben. Alles ist rückgängig machbar.</span><div class="spacer"></div>
      <button class="btn ghost" data-close>Abbrechen</button>
      <button class="btn primary" id="af-apply" ${actionable.length ? "" : "disabled"}>${I.wand} <span id="af-n"></span></button></div>`);
  const upd = () => { const n = $$(".afcb:checked").length; $("#af-n").textContent = `${n} Film(e) umbenennen`; $("#af-apply").disabled = !n; };
  $$(".afcb").forEach((c) => c.onchange = upd);
  if ($("#af-all")) $("#af-all").onclick = () => { $$(".afcb").forEach((c) => c.checked = props.find((p) => p.id === c.value).status === "ready"); upd(); };
  if ($("#af-none")) $("#af-none").onclick = () => { $$(".afcb").forEach((c) => c.checked = false); upd(); };
  $$("[data-edit]").forEach((b) => b.onclick = () => {
    const checked = {};
    $$(".afcb").forEach((c) => { checked[c.value] = c.checked; });
    AF_RETURN = { checked, junk: !!($("#af-junk") && $("#af-junk").checked),
                  scroll: $(".m-body").scrollTop, edited: b.dataset.edit };
    openIdentify(b.dataset.edit);
  });
  upd();
  if (restore) {
    // an die alte Stelle zurück – bzw. zum angepassten Film, falls er noch in der Liste ist
    const row = $(`[data-edit="${restore.edited}"]`);
    if (row) row.closest("tr").scrollIntoView({ block: "center" });
    else $(".m-body").scrollTop = restore.scroll;
  }
  $("#af-apply").onclick = async () => {
    const ids = $$(".afcb:checked").map((c) => c.value);
    const btn = $("#af-apply"); btn.disabled = true; btn.textContent = "Wird umbenannt …";
    try {
      const r = await api("/api/autofix", { ids, trash_junk: $("#af-junk") && $("#af-junk").checked });
      closeModal();
      if (r.errors && r.errors.length) toast(`${r.count} umbenannt, ${r.errors.length} Fehler: ${r.errors.slice(0, 2).join(" · ")}`, "err");
      else toast(`${r.count} Film(e) umbenannt`, "ok", r.batch ? { label: "Rückgängig", fn: () => undo(r.batch) } : null);
      await loadState();
    } catch (e) { toast(e.message, "err"); btn.disabled = false; upd(); }
  };
}

/* ---------------- Kurze Einführung: das Konzept in fünf Karten */
function tourSteps() {
  const own = S.caps.own_folder !== false;
  return [
    ["Worum geht es?", `<p>Kodi erkennt einen Film an seinem Namen. Heißt die Datei kryptisch, fehlen Poster und Beschreibung, oder es erscheint der falsche Film.</p>
      <div class="tourbox rename"><span class="from">titanic.german.1080p.x264-abc.mkv</span><span class="to">Titanic (1997)/Titanic (1997).mkv</span></div>
      <p>Dieses Programm findet solche Dateien und schlägt saubere Namen vor. Am Film selbst ändert es nichts, nur an Name und Ordner.</p>`],
    ["1. Filme einlesen", `<p>In den Einstellungen wählst du deine <b>Filmordner</b>, gern auf mehreren Platten. Das Einlesen schaut nur nach und benennt nichts um.</p>
      <p>Trag dort auch einen kostenlosen <b>TMDB-Key</b> ein. Damit schlägt das Programm Filme in einer Online-Datenbank nach und findet Titel, Jahr und Poster viel zuverlässiger.</p>`],
    ["2. Vorschläge prüfen", `<p>Unter <b>Probleme</b> steht alles, was noch nicht passt, mit einem Vorschlag und dem Grund dafür:</p>
      <div class="tourbox tags"><span class="tag ok">TMDB 97 %</span><span class="tag ok">Jahr aus Name bestätigt</span><span class="tag info">Aus Liste</span><span class="tag warn">Laufzeit nicht geprüft</span></div>
      <p><b>Übernehmen</b> benennt um, mit <b>Anpassen</b> suchst du den richtigen Film selbst. <b>Auto-Fix</b> erledigt alle sicheren Fälle auf einmal und zeigt vorher, was passiert.</p>
      <p><b>3D-Filme</b> behalten ihre Kennzeichnung, z.B. „3D HSBS“. Daran erkennt Kodi sie. Ist die Anordnung unklar, wählst du sie unter Anpassen.</p>
      <p class="muted">Hat dir jemand eine <b>rename.json</b> gegeben? In den Einstellungen importieren, dann kommen seine Namen als Vorschlag „Aus Liste“ dazu.</p>`],
    ["3. Nichts geht verloren", `<p>Jede Änderung steht im <b>Verlauf</b> und lässt sich dort rückgängig machen. Vorhandene Dateien werden nie überschrieben.</p>
      <p>Unter <b>Duplikate</b> siehst du Filme, die du doppelt hast, auch auf verschiedenen Platten. Was du dort entfernst, landet erst im Papierkorb. Endgültig weg ist es nur, wenn du ihn im Verlauf leerst.</p>`],
    ["4. Ab in Kodi", `<p>Räum am besten auf, <b>bevor</b> du die Filme in Kodi einliest. Für Kodi ist ein umbenannter Film ein neuer Film, der „Gesehen“-Status geht dabei verloren.</p>
      <p>Füge dann in Kodi dieselben Ordner als Filmquelle hinzu und schalte die Option „Movies are in separate folders that match the movie title“ <b>${own ? "ein" : "aus"}</b>.</p>
      <div class="alert info"><b>Tipp für den Anfang:</b> Probier es mit ein paar kopierten Filmen in einem Testordner aus.</div>`],
  ];
}

let TOUR = null;   // aktuelle Karte, solange die Einführung offen ist
function openTour(n = 0) {
  closeDrawer();
  const steps = tourSteps(), last = n === steps.length - 1;
  const fresh = !(S.folders || []).length;
  openModal(`
    <div class="m-head"><h3>${steps[n][0]}</h3><div class="spacer"></div><button class="btn icon ghost" data-close aria-label="Einführung schließen">${I.close}</button></div>
    <div class="m-body tour">${steps[n][1]}</div>
    <div class="m-foot"><div class="tourdots" aria-label="Karte ${n + 1} von ${steps.length}">${steps.map((_, i) => `<i class="${i === n ? "on" : ""}"></i>`).join("")}</div><div class="spacer"></div>
      ${n ? `<button class="btn ghost" id="tour-back">Zurück</button>` : ""}
      <button class="btn primary" id="tour-next">${!last ? "Weiter" : fresh ? "Filmordner wählen" : "Los geht’s"}</button></div>`, true);
  TOUR = n;
  if (n) $("#tour-back").onclick = () => openTour(n - 1);
  $("#tour-next").onclick = () => {
    if (!last) { openTour(n + 1); return; }
    closeModal();
    if (fresh) openSettings(true); else go("problems");
  };
}

/* ---------------- Filmordner, auch auf mehreren Platten */
const FOLDERS = { list: [], changed: false };

function setupFolders(list, pick) {
  FOLDERS.list = list.slice(); FOLDERS.changed = false;
  renderFolders();
  if (pick) browseFolders("");
}

function renderFolders() {
  const box = $("#s-folders"); if (!box) return;
  box.innerHTML = `<label>Filmordner</label>
    <div class="laybox folders">
      ${FOLDERS.list.map((f, i) => {
        const bad = folderState(f);
        const info = bad || [f.movies ? `${f.movies} Filme` : FOLDERS.changed ? "wird nach dem Speichern eingelesen" : "keine Filme", f.total ? `${fmtSize(f.free)} von ${fmtSize(f.total)} frei` : ""].filter(Boolean).join(" · ");
        return `<div class="folder"><span class="sdot ${bad ? "error" : f.writable === false ? "warn" : "ok"}"></span><div><div class="mono">${esc(f.path)}</div><small class="${bad ? "bad" : ""}">${esc(info)}</small>${!bad && f.writable === false ? '<small class="bad">Kein Schreibrecht, umbenennen geht hier nicht</small>' : ""}</div>
          <button class="btn icon ghost" data-frm="${i}" title="Aus der Liste nehmen" aria-label="${esc(f.path)} aus der Liste nehmen">${I.close}</button></div>`;
      }).join("") || `<div class="muted" style="padding:6px 0">Noch kein Ordner. Mehrere Platten sind kein Problem, Duplikate werden über alle hinweg gefunden.</div>`}
      <div id="f-pick"></div>
      <button class="btn small" id="f-add">＋ Ordner hinzufügen</button>
    </div>`;
  $$("[data-frm]").forEach((b) => b.onclick = () => { FOLDERS.list.splice(+b.dataset.frm, 1); FOLDERS.changed = true; renderFolders(); });
  $("#f-add").onclick = () => browseFolders("");
}

async function browseFolders(path) {
  const box = $("#f-pick"); if (!box) return;
  let r;
  try { r = await api(`/api/folders/browse?path=${encodeURIComponent(path)}`); } catch (e) { toast(e.message, "err"); return; }
  if (!$("#f-pick")) return;
  $("#f-add").hidden = true;
  box.innerHTML = `<div class="picker">
    <div class="searchrow pickrow"><input id="f-path" class="mono" value="${esc(r.path)}" placeholder="${esc(S.caps.example_path || "")}" spellcheck="false" autocapitalize="off" autocorrect="off" aria-label="Ordnerpfad"><button class="btn primary" id="f-take">Diesen nehmen</button></div>
    <div class="picklist">
      ${r.parent !== null ? `<button data-go="${esc(r.parent)}">↩ zurück</button>` : ""}
      ${r.dirs.map((d) => `<button data-go="${esc(d.path)}">📁 ${esc(d.name)}</button>`).join("") || '<div class="muted" style="padding:8px 10px">Keine Unterordner</div>'}
    </div>
    <button class="btn small ghost" id="f-cancel">Abbrechen</button></div>`;
  $$("[data-go]", box).forEach((b) => b.onclick = () => browseFolders(b.dataset.go));
  $("#f-cancel").onclick = () => renderFolders();
  const take = async () => {
    try {
      const c = await api("/api/folders/check", { path: $("#f-path").value, existing: FOLDERS.list.map((f) => f.path) });
      FOLDERS.list.push(...c.folders); FOLDERS.changed = true;
      renderFolders();
      toast(c.note || "Hinzugefügt – jetzt unten speichern", c.note ? "" : "ok");
    } catch (e) { toast(e.message, "err"); }
  };
  $("#f-take").onclick = take;
  $("#f-path").onkeydown = (e) => { if (e.key === "Enter") take(); };
}

/* ---------------- Ablageformat mit Vorschau */
function layoutValues() {
  return { layout: $("input[name=lay]:checked").value, layout_custom: $("#s-layout_custom").value.trim() };
}

function setupLayout(d) {
  const s = d.settings, cur = [...d.layouts.map((l) => l.key), "custom"].includes(s.layout) ? s.layout : "standard";
  const opt = (key, label, desc) => `<label class="layopt"><input type="radio" name="lay" value="${key}" ${cur === key ? "checked" : ""}><span><b>${esc(label)}</b><small>${esc(desc)}</small></span></label>`;
  $("#s-layout").innerHTML = `<label>Ablageformat</label>
    <div class="laybox">
      ${d.layouts.map((l) => opt(l.key, l.label, l.desc)).join("")}${opt("custom", "Eigenes Format", "Ordner und Dateinamen selbst zusammensetzen.")}
      <div id="lay-custom">
        <input id="s-layout_custom" class="mono" value="${esc(s.layout_custom || d.layouts[0].format)}" spellcheck="false" autocapitalize="off" autocorrect="off" aria-label="Eigenes Format">
        <div class="hints">${Object.entries(d.layout_fields).map(([k, t]) => `<button class="hint" data-ph="${k}" title="${esc(t)}">{${k}}</button>`).join("")}</div>
        <div class="help"><b>/</b> trennt Ordner, das letzte Stück ist der Dateiname ohne Endung. Was in <b>&lt; &gt;</b> steht, fällt weg, wenn der Film die Angabe nicht hat, z.B. <code>&lt; - {edition}&gt;</code>.</div>
      </div>
      <div id="lay-preview"></div>
    </div>`;
  const inp = $("#s-layout_custom");
  let run = 0;
  const preview = debounce(async () => {
    const box = $("#lay-preview"); if (!box) return;
    const v = layoutValues(), my = ++run;
    let r;
    try { r = await api("/api/layout/preview", { layout: v.layout, custom: v.layout_custom, id_tag: $("#s-folder_id_tag").value }); } catch (e) { r = { ok: false, error: e.message }; }
    if (my !== run || !$("#lay-preview")) return;   // es wurde schon weitergetippt
    if (!r.ok) { box.innerHTML = `<div class="alert err">${esc(r.error)}</div>`; return; }
    $("#s-idbox").hidden = !r.has_id;
    const change = r.movies - r.fit;
    box.innerHTML = `<div class="preview-name laytree"><span class="lbl">So sieht es aus</span>${layoutTree(r.samples)}</div>
      ${r.mine.length ? `<div class="laymine"><span class="lbl">Aus deiner Bibliothek</span>${r.mine.map((m) => `<div class="rename"><span class="from">${esc(m.from)}</span><span class="to">${esc(m.to)}</span></div>`).join("")}</div>` : ""}
      <div class="help">${r.movies ? `${change ? `<b>${change} von ${r.movies}</b> Filmen passen noch nicht zu diesem Format.` : "Alle Filme passen schon zu diesem Format."} Beim Speichern wird nichts umbenannt, sie erscheinen unter „Probleme“.<br>` : ""}
        In Kodi bei der Filmquelle die Option „Movies are in separate folders that match the movie title“ <b>${r.own_folder ? "einschalten" : "ausschalten"}</b>.</div>`;
  }, 200);
  const upd = () => { $("#lay-custom").hidden = layoutValues().layout !== "custom"; preview(); };
  $$("input[name=lay]").forEach((x) => x.onchange = upd);
  inp.oninput = preview;
  $("#s-folder_id_tag").onchange = preview;
  $$("[data-ph]").forEach((b) => b.onclick = () => {
    const opt = ["edition", "id", "aufloesung", "3d"].includes(b.dataset.ph);   // hat nicht jeder Film
    const t = opt ? `<${["edition", "3d"].includes(b.dataset.ph) ? " - " : " "}{${b.dataset.ph}}>` : `{${b.dataset.ph}}`;
    inp.setRangeText(t, inp.selectionStart, inp.selectionEnd, "end"); inp.focus(); preview();
  });
  upd();
}

/* Pfade als eingerückten Baum zeichnen, gleiche Ordner nur einmal */
function layoutTree(paths) {
  const seen = new Set(), out = [];
  paths.forEach((p) => p.split("/").forEach((seg, i, all) => {
    const key = all.slice(0, i + 1).join("/"); if (seen.has(key)) return; seen.add(key);
    out.push(`<div style="padding-left:${i * 16}px">${i < all.length - 1 ? "📁" : seg.endsWith(".srt") ? "💬" : "🎬"} ${esc(seg)}</div>`);
  }));
  return out.join("");
}

/* ---------------- Einstellungen */
async function openSettings(addFolder = false) {
  closeDrawer();
  let d;
  try { d = await api("/api/settings"); } catch (e) { toast(e.message, "err"); return; }
  const s = d.settings, c = d.capabilities;
  const yes = (v, l) => `<span class="tag ${v ? "ok" : ""}">${v ? "✓" : "✗"} ${l}</span>`;
  openModal(`
    <div class="m-head"><h3>Einstellungen</h3><div class="spacer"></div><button class="btn icon ghost" data-close>${I.close}</button></div>
    <div class="m-body">
      <div id="s-folders"></div>
      <div class="tags" style="margin-bottom:18px">${yes(c.ffprobe, "ffprobe")}${yes(c.ffmpeg, "ffmpeg")}${yes(c.tmdb, "TMDB")}${yes(c.kodi, "Kodi")}<span class="tag">v${esc(c.version)}</span></div>
      <div style="display:flex;gap:12px;align-items:center;margin:-6px 0 20px;padding:12px 14px;border:1px solid var(--line);border-radius:12px;background:var(--panel)">
        <div style="flex:1;font-size:12.5px" class="muted">Nach einem Update: alle Filme mit der aktuellen Logik neu bewerten (TMDB-Zuordnungen &amp; Cache verwerfen, Mediainfos bleiben).</div>
        <button class="btn small" id="s-full">${I.undo} Alles neu abgleichen</button></div>
      <div id="s-layout"></div>
      <div id="s-renames"></div>
      <div class="settings-grid">
        <div class="full"><label>TMDB API-Key oder Read-Access-Token</label><input id="s-tmdb_api_key" type="password" value="${esc(s.tmdb_api_key)}" placeholder="kostenlos auf themoviedb.org">
          <div class="help">Für Online-Suche, Poster, Duplikat-Erkennung über verschiedene Schreibweisen. <a href="https://www.themoviedb.org/settings/api" target="_blank" rel="noopener">Key beantragen</a></div></div>
        <div class="full"><label>OMDb API-Key (für IMDb- und Rotten-Tomatoes-Bewertungen)</label><input id="s-omdb_api_key" type="password" value="${esc(s.omdb_api_key || "")}" placeholder="optional · kostenlos auf omdbapi.com">
          <div class="help">TMDB liefert diese Bewertungen nicht. Der kostenlose Key erlaubt 1000 Abfragen pro Tag; Bewertungen werden 30 Tage gespeichert. <a href="https://www.omdbapi.com/apikey.aspx" target="_blank" rel="noopener">Key beantragen</a> (Typ „FREE“, kommt per E-Mail – dort den Link zum Aktivieren anklicken).</div>
          <div class="omdb-state" id="s-omdb-state"><span class="muted">Status wird geladen …</span></div></div>
        <div><label>TMDB-Sprache</label><select id="s-tmdb_language">${["de-DE", "de-AT", "de-CH", "en-US", "en-GB", "fr-FR", "es-ES", "it-IT"].map((l) => `<option ${s.tmdb_language === l ? "selected" : ""}>${l}</option>`).join("")}</select></div>
        <div><label>Titel für Ordnernamen</label><select id="s-title_language">
          <option value="local" ${s.title_language === "local" ? "selected" : ""}>TMDB-Titel (Sprache oben)</option>
          <option value="original" ${s.title_language === "original" ? "selected" : ""}>Originaltitel</option>
          <option value="parsed" ${s.title_language === "parsed" ? "selected" : ""}>Wie im Dateinamen</option></select></div>
        <div id="s-idbox"><label>ID im Namen</label><select id="s-folder_id_tag">
          <option value="none" ${s.folder_id_tag === "none" ? "selected" : ""}>keine</option>
          <option value="tmdb" ${s.folder_id_tag === "tmdb" ? "selected" : ""}>{tmdb=…} (ab Kodi 21)</option>
          <option value="imdb" ${s.folder_id_tag === "imdb" ? "selected" : ""}>{imdb=…} (ab Kodi 21)</option></select><div class="help">Damit findet Kodi auch bei gleichnamigen Filmen sicher den richtigen.</div></div>
        <div><label>ffprobe/ffmpeg nutzen</label><select id="s-use_ffprobe"><option value="1" ${s.use_ffprobe ? "selected" : ""}>ja</option><option value="0" ${s.use_ffprobe ? "" : "selected"}>nein</option></select><div class="help">Änderung wirkt nach Neustart.</div></div>
        <div class="full"><label>Kodi-Adresse (optional)</label><div class="searchrow kodirow"><input id="s-kodi_url" value="${esc(s.kodi_url)}" placeholder="http://192.168.1.20:8080" inputmode="url" autocapitalize="off"><button class="btn" id="s-kodi-check">Testen</button></div>
          <div class="help" id="s-kodi-state">Nach Umbenennungen liest Kodi dann von selbst neu ein. Dafür muss Kodi laufen und unter Einstellungen → Dienste → Steuerung die Steuerung über HTTP erlaubt sein.</div></div>
        <div><label>Kodi-Benutzer</label><input id="s-kodi_user" value="${esc(s.kodi_user)}" autocomplete="off" autocapitalize="off" placeholder="kodi"></div>
        <div><label>Kodi-Passwort</label><input id="s-kodi_password" type="password" value="${esc(s.kodi_password)}" autocomplete="new-password"></div>
        <div class="full"><label>Alte Einträge in Kodi</label><select id="s-kodi_clean"><option value="" ${s.kodi_clean ? "" : "selected"}>behalten, nur neu einlesen</option><option value="1" ${s.kodi_clean ? "selected" : ""}>vorher Bibliothek bereinigen</option></select>
          <div class="help">Für Kodi ist ein umbenannter Film ein neuer Film: „Gesehen“-Status und Fortsetzungspunkt gehen dabei verloren. Bereinigen entfernt die Einträge zu Pfaden, die es nicht mehr gibt. Dabei müssen alle Laufwerke verbunden sein.</div></div>
        <div><label>Login-Benutzer (optional)</label><input id="s-auth_user" value="${esc(s.auth_user)}" autocomplete="off"></div>
        <div><label>Login-Passwort</label><input id="s-auth_password" type="password" value="${esc(s.auth_password)}" autocomplete="new-password"></div>
        <div><label>Port</label><input id="s-port" value="${esc(s.port)}"><div class="help">Wirkt nach Neustart; belegt → nächster freier.</div></div>
        <div><label>Datenverzeichnis</label><input value="${esc(d.data_dir)}" disabled></div>
      </div>
    </div>
    <div class="m-foot"><div class="spacer"></div><button class="btn ghost" data-close>Abbrechen</button><button class="btn primary" id="s-save">Speichern</button></div>`, true);
  renderRenames();
  setupFolders(d.folders, addFolder === true);
  setupLayout(d);
  $("#s-kodi-check").onclick = async () => {
    const b = $("#s-kodi-check"), st = $("#s-kodi-state");
    b.disabled = true; st.textContent = "Verbinde …";
    try {
      const r = await api("/api/kodi/check", { url: $("#s-kodi_url").value, user: $("#s-kodi_user").value, password: $("#s-kodi_password").value });
      st.innerHTML = r.ok ? `<span class="good">✓ Verbunden mit ${esc(r.version)}</span>` : `<span class="bad">✗ ${esc(r.error)}</span>`;
    } catch (e) { st.innerHTML = `<span class="bad">✗ ${esc(e.message)}</span>`; }
    b.disabled = false;
  };
  const omdbState = (r, msg) => {
    const el = $("#s-omdb-state"); if (!el) return;
    let txt, cls;
    if (!r.enabled) { txt = "Kein Key eingetragen"; cls = "muted"; }
    else if (msg && r.ok === false) { txt = "✗ " + msg; cls = "bad"; }
    else if (r.error) { txt = "✗ " + r.error; cls = "bad"; }
    else { txt = (msg ? "✓ " + msg + " · " : r.running ? "⏳ lädt … · " : "✓ ") + `${r.with_ratings} von ${r.candidates} sicher erkannten Filmen haben Bewertungen`; cls = "good"; }
    el.innerHTML = `<span class="${cls}">${esc(txt)}</span>${r.enabled ? ' <button class="btn small ghost" id="s-omdb-check">Key jetzt prüfen</button>' : ""}`;
    const b = $("#s-omdb-check");
    if (b) b.onclick = async () => {
      b.disabled = true; b.textContent = "prüfe …";
      try { const x = await api("/api/ratings/check", {}); omdbState(x, x.message); if (x.ok) loadState(); }
      catch (e) { toast(e.message, "err"); b.disabled = false; b.textContent = "Key jetzt prüfen"; }
    };
  };
  api("/api/ratings").then((r) => omdbState(r)).catch(() => {});
  $("#s-full").onclick = async () => {
    if (!confirm("Alles auf null setzen?\n\nTMDB-Treffer, Laufzeiten und Vorschaubilder werden verworfen und komplett neu ermittelt – wie beim allerersten Start. Deine Dateien bleiben unverändert.")) return;
    try {
      await api("/api/scan", { full: true });
      closeModal();
      S.status.scanning = true; S.status.progress = 0; S.status.total = 0; renderProgress();
      toast("Kompletter Neu-Abgleich gestartet", "ok");
    } catch (e) { toast(e.message, "err"); }
  };
  $("#s-save").onclick = async () => {
    const keys = ["tmdb_api_key", "omdb_api_key", "tmdb_language", "title_language", "folder_id_tag", "kodi_url", "kodi_user", "kodi_password", "auth_user", "auth_password", "port"];
    const out = {};
    keys.forEach((k) => out[k] = $("#s-" + k).value);
    Object.assign(out, layoutValues());
    if (FOLDERS.changed) out.libraries = FOLDERS.list.map((f) => f.path);
    out.kodi_clean = $("#s-kodi_clean").value === "1";
    out.use_ffprobe = $("#s-use_ffprobe").value === "1";
    try {
      const prevOmdb = (_settingsCache || s).omdb_api_key;
      await api("/api/settings", { settings: out });
      _settingsCache = null;
      closeModal();
      toast("Gespeichert", "ok");
      if (out.omdb_api_key && out.omdb_api_key !== prevOmdb) {
        // neuen OMDb-Key gleich testen, damit ein Fehler sofort sichtbar ist
        api("/api/ratings/check", {}).then((x) => toast(x.ok ? "OMDb-Key funktioniert – Bewertungen werden geladen" : x.message, x.ok ? "ok" : "err")).catch(() => {});
      }
      await loadState();
    } catch (e) { toast(e.message, "err"); }
  };
}

/* ================================================================== Toasts */
function toast(msg, type = "", action = null) {
  const el = document.createElement("div");
  el.className = `toast ${type}`;
  el.innerHTML = `<span class="sdot ${type === "err" ? "error" : type === "ok" ? "ok" : "warn"}"></span><span>${esc(msg)}</span>`;
  if (action) {
    const b = document.createElement("button");
    b.className = "btn small"; b.innerHTML = `${I.undo} ${esc(action.label)}`;
    b.onclick = () => { el.remove(); action.fn(); };
    el.appendChild(b);
  }
  $("#toasts").appendChild(el);
  setTimeout(() => el.remove(), action ? 9000 : 4500);
}

/* ================================================================== Init */
$$("#tabs button").forEach((b) => b.onclick = () => go(b.dataset.view));
$("#btn-scan").onclick = async () => { try { await api("/api/scan", {}); S.status.scanning = true; S.status.progress = 0; S.status.total = 0; renderProgress(); } catch (e) { toast(e.message, "err"); } };
$("#btn-autofix").onclick = () => openAutofix();
$("#btn-settings").onclick = () => openSettings();
$("#btn-tour").onclick = () => openTour();
$("#scrim").onclick = closeDrawer;
function handleHash() {
  const h = location.hash.slice(1);
  const m = h.match(/^(item|identify)=([0-9a-f]{12})$/);
  if (m) { (m[1] === "item" ? openDetail : openIdentify)(m[2]); return; }
  if (h === "autofix") { openAutofix(); return; }
  if (h === "settings") { openSettings(); return; }
  if (h && h !== S.view && ["library", "problems", "duplicates", "history"].includes(h)) go(h);
}
window.addEventListener("hashchange", handleHash);
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") { if ($(".lightbox")) $(".lightbox").remove(); else if ($("#modal").classList.contains("on")) closeModal(); else closeDrawer(); }
  if (TOUR !== null && e.key === "ArrowRight" && TOUR < tourSteps().length - 1) openTour(TOUR + 1);
  else if (TOUR !== null && e.key === "ArrowLeft" && TOUR > 0) openTour(TOUR - 1);
  if (e.key === "/" && !/INPUT|TEXTAREA|SELECT/.test(document.activeElement.tagName)) { const q = $("#q"); if (q) { e.preventDefault(); q.focus(); } }
});

loadState().then(() => { if (/^#(item=|identify=|autofix$|settings$)/.test(location.hash)) handleHash(); }).catch((e) => toast(e.message, "err"));
(function pollLoop() {
  // während eines Scans häufiger nachfragen, damit der Balken flüssig läuft
  const busy = !!currentPhase();
  setTimeout(async () => { await poll(); pollLoop(); }, busy ? 700 : 2500);
})();
