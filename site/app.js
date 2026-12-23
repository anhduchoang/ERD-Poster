/* Educational Research Digest Studio
 * Reads and writes data/library.json in your GitHub repository.
 * With no token it runs in preview mode: edits stay in this browser and can be exported.
 * © 2026 Anh-Duc Hoang (A.-D. Hoang)
 */
"use strict";

const LS = { token: "erd_token", repo: "erd_repo", branch: "erd_branch", local: "erd_local_library" };
const MIN_WORDS = 200, MAX_WORDS = 400;
const TAKEN = new Set(["picked", "drafted", "approved", "scheduled", "posted", "rejected"]);
const OA = "https://api.openalex.org";

const state = { lib: null, sha: null, journals: [], weekKey: null, mode: "preview", dataBase: "" };

/* ---------- small helpers ---------- */
const $ = (sel, el = document) => el.querySelector(sel);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const words = (t) => (String(t || "").match(/[\p{L}\p{N}’'-]+/gu) || []).length;
const normDoi = (d) => {
  if (!d) return null;
  d = String(d).trim().toLowerCase().replace(/^(https?:\/\/)?(dx\.)?doi\.org\//, "").replace(/^doi:\s*/, "");
  return d.startsWith("10.") ? d : null;
};
const nowIso = () => new Date().toISOString().replace(/\.\d+Z$/, "+00:00");
function toast(msg, ms = 2600) {
  const t = $("#toast"); t.textContent = msg; t.hidden = false;
  clearTimeout(toast._t); toast._t = setTimeout(() => (t.hidden = true), ms);
}
/* Ask by making the button wait for a second click; works where dialogs are blocked. */
function askTwice(btn, label) {
  if (btn.dataset.armed === "1") return true;
  btn.dataset.armed = "1"; const old = btn.textContent; btn.textContent = label;
  setTimeout(() => { btn.dataset.armed = ""; btn.textContent = old; }, 4000);
  return false;
}
const netMsg = (e) => (/fetch|network|load failed/i.test(e.message) ? "Could not reach OpenAlex from here. This works on the published Studio site; check your connection." : e.message);
function fmtDate(iso) {
  if (!iso) return "no date";
  const d = new Date(iso);
  return d.toLocaleString(undefined, { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", timeZone: "Asia/Ho_Chi_Minh" });
}
// Local Vietnam time <-> <input type=datetime-local>
function toLocalInput(iso) {
  if (!iso) return "";
  const d = new Date(new Date(iso).getTime() + 7 * 3600e3);
  return d.toISOString().slice(0, 16);
}
const fromLocalInput = (v) => (v ? `${v}:00+07:00` : null);
function isoWeek(d) {
  const t = new Date(Date.UTC(d.getFullYear(), d.getMonth(), d.getDate()));
  const day = t.getUTCDay() || 7; t.setUTCDate(t.getUTCDate() + 4 - day);
  const y0 = new Date(Date.UTC(t.getUTCFullYear(), 0, 1));
  return `${t.getUTCFullYear()}-W${String(Math.ceil(((t - y0) / 864e5 + 1) / 7)).padStart(2, "0")}`;
}
function b64ToUtf8(b64) { return new TextDecoder().decode(Uint8Array.from(atob(b64.replace(/\n/g, "")), (c) => c.charCodeAt(0))); }
function utf8ToB64(str) { const bytes = new TextEncoder().encode(str); let bin = ""; bytes.forEach((b) => (bin += String.fromCharCode(b))); return btoa(bin); }

/* ---------- GitHub storage ---------- */
// On GitHub Pages (owner.github.io/repo/) the repository is known from the address.
const pagesRepo = () => { const m = location.hostname.match(/^([^.]+)\.github\.io$/); const seg = location.pathname.split("/").filter(Boolean)[0]; return m && seg ? `${m[1]}/${seg}` : ""; };
const cfg = () => ({ token: localStorage.getItem(LS.token), repo: localStorage.getItem(LS.repo) || pagesRepo(), branch: localStorage.getItem(LS.branch) || "main" });
async function gh(path, opts = {}) {
  const { token } = cfg();
  const r = await fetch(`https://api.github.com${path}`, {
    ...opts,
    headers: { Accept: "application/vnd.github+json", Authorization: `Bearer ${token}`, "X-GitHub-Api-Version": "2022-11-28", ...(opts.headers || {}) },
  });
  if (!r.ok) { const e = new Error(`GitHub ${r.status}: ${(await r.text()).slice(0, 200)}`); e.status = r.status; throw e; }
  return r.status === 204 ? null : r.json();
}
/* On your Mac the Studio is served by `erd serve`, which also saves. */
async function api(path, body) {
  const r = await fetch(path, body === undefined ? { cache: "no-store" } : { method: "POST", headers: { "Content-Type": "application/json", "X-ERD": "1" }, body: JSON.stringify(body) });
  const data = await r.json().catch(() => ({}));
  if (!r.ok) { const e = new Error(`Studio ${r.status}`); e.status = r.status; e.data = data; throw e; }
  return data;
}
async function loadLibrary() {
  try {
    const ping = await api("/api/ping");
    if (ping.mode === "local") { state.mode = "local"; state.local = ping; state.lib = await api("/api/library"); state.base = state.lib.updated; return; }
  } catch (_) { /* not on the Mac server */ }
  const c = cfg();
  if (c.token && c.repo) {
    try {
      const f = await gh(`/repos/${c.repo}/contents/data/library.json?ref=${c.branch}`);
      state.lib = JSON.parse(b64ToUtf8(f.content)); state.sha = f.sha; state.mode = "github";
      return;
    } catch (e) { banner(`Could not read the repository (${esc(e.message)}). Showing the published copy.`); }
  }
  state.mode = "preview";
  const local = localStorage.getItem(LS.local);
  for (const base of ["", "../"]) {
    try {
      const r = await fetch(`${base}data/library.json`, { cache: "no-store" });
      if (r.ok) { state.dataBase = base; state.lib = local ? JSON.parse(local) : await r.json(); break; }
    } catch (_) { /* try next */ }
  }
  if (!state.lib) state.lib = local ? JSON.parse(local) : { papers: {}, weeks: {}, log: [] };
}
/* Apply a change and save it. In GitHub mode a conflict re-reads the file and applies the change again. */
async function mutate(message, fn) {
  fn(state.lib);
  state.lib.updated = nowIso();
  if (state.mode === "local") {
    for (let attempt = 0; attempt < 3; attempt++) {
      try {
        const res = await api("/api/library", { base: state.base, lib: state.lib });
        state.lib.updated = state.base = res.updated; toast(`Saved: ${message}`); renderAll(); return;
      } catch (e) {
        if (e.status === 409) { state.lib = e.data.lib; state.base = state.lib.updated; fn(state.lib); continue; }
        toast(`Not saved: ${e.message}. Is the Studio still running?`, 6000); return;
      }
    }
    toast("Not saved after 3 tries; reload the page and try again.", 6000); return;
  }
  if (state.mode !== "github") {
    localStorage.setItem(LS.local, JSON.stringify(state.lib));
    toast("Saved in this browser (preview mode)");
    renderAll(); return;
  }
  const c = cfg();
  for (let attempt = 0; attempt < 3; attempt++) {
    try {
      const body = { message: `Studio: ${message}`, content: utf8ToB64(JSON.stringify(state.lib, null, 1) + "\n"), sha: state.sha, branch: c.branch };
      const res = await gh(`/repos/${c.repo}/contents/data/library.json`, { method: "PUT", body: JSON.stringify(body) });
      state.sha = res.content.sha; toast(`Saved: ${message}`); renderAll(); return;
    } catch (e) {
      if (e.status === 409 || e.status === 422) { // someone else (an Action) changed the file: reload and re-apply
        const f = await gh(`/repos/${c.repo}/contents/data/library.json?ref=${c.branch}`);
        state.lib = JSON.parse(b64ToUtf8(f.content)); state.sha = f.sha; fn(state.lib); continue;
      }
      toast(`Not saved: ${e.message}`, 6000); return;
    }
  }
  toast("Not saved after 3 tries; reload the page and try again.", 6000);
}
async function dispatch(workflow) {
  if (state.mode === "local") {
    const job = workflow.replace(".yml", "").replace("drafts", "draft");
    try { await api(`/api/run/${job}`, {}); toast("Started. Results appear here in a few minutes; reload to see them.", 4500); }
    catch (e) { toast(`Could not start: ${e.message}`, 5000); }
    return;
  }
  const c = cfg();
  if (state.mode !== "github") return toast("Connect your repository in Settings first.");
  try { await gh(`/repos/${c.repo}/actions/workflows/${workflow}/dispatches`, { method: "POST", body: JSON.stringify({ ref: c.branch }) }); toast(`Started ${workflow}. Results appear in a few minutes.`, 4000); }
  catch (e) { toast(`Could not start ${workflow}: ${e.message}`, 6000); }
}
function imageUrl(p) {
  if (!p.post || !p.post.image) return "";
  return `${state.dataBase}${p.post.image}?v=${p.post.image_version || 0}`;
}
/* In GitHub mode, photos are read through the API with your token, so they show even in a private repository. */
const blobCache = {};
async function loadRepoImages(root) {
  if (state.mode !== "github") return;
  const c = cfg();
  for (const img of root.querySelectorAll("img[data-path]")) {
    const key = `${img.dataset.path}?${img.dataset.v}`;
    try {
      if (!blobCache[key]) {
        const r = await fetch(`https://api.github.com/repos/${c.repo}/contents/${img.dataset.path}?ref=${c.branch}`,
          { headers: { Authorization: `Bearer ${c.token}`, Accept: "application/vnd.github.raw+json" } });
        if (!r.ok) continue;
        blobCache[key] = URL.createObjectURL(await r.blob());
      }
      img.src = blobCache[key];
      const dl = img.parentElement.querySelector("a[download]"); if (dl) dl.href = blobCache[key];
    } catch (_) { /* leave the published copy */ }
  }
}
/* While a photo or text is being remade on GitHub, check every 20 seconds and show the result
   as soon as the Action has saved it (no page reload needed). */
let watching = null;
function watchRerenders() {
  if (watching || state.mode !== "github") return;
  const started = Date.now();
  watching = setInterval(async () => {
    const waiting = Object.values(state.lib.papers || {}).some((p) => p.post && p.post.rerender);
    if (!waiting || Date.now() - started > 10 * 60 * 1000) { clearInterval(watching); watching = null; return; }
    try {
      const c = cfg();
      const f = await gh(`/repos/${c.repo}/contents/data/library.json?ref=${c.branch}`);
      if (f.sha === state.sha) return;
      const typing = document.activeElement && ["INPUT", "TEXTAREA"].includes(document.activeElement.tagName);
      if (typing) return; // don't redraw under the cursor; try again next time
      state.lib = JSON.parse(b64ToUtf8(f.content)); state.sha = f.sha; renderAll();
    } catch (_) { /* try again next time */ }
  }, 20000);
}
function banner(html) { const b = $("#banner"); b.innerHTML = html; b.hidden = false; }

/* ---------- OpenAlex in the browser (search and DOI) ---------- */
function abstractFrom(inv) {
  if (!inv) return "";
  const pos = []; for (const [w, idx] of Object.entries(inv)) for (const i of idx) pos.push([i, w]);
  return pos.sort((a, b) => a[0] - b[0]).map((x) => x[1]).join(" ").replace(/<[^>]+>/g, "").replace(/^\s*(abstract|summary)[:.\s]+/i, "").trim();
}
function toPaper(w, source) {
  const loc = w.primary_location || {}, src = loc.source || {}, oa = w.best_oa_location || {};
  const doi = normDoi(w.doi);
  return {
    doi, openalex: (w.id || "").split("/").pop(), title: (w.title || "").replace(/<[^>]+>/g, "").trim(),
    authors: (w.authorships || []).map((a) => a.author && a.author.display_name).filter(Boolean),
    journal: src.display_name || "", issn: src.issn_l || null, year: w.publication_year, publication_date: w.publication_date,
    type: w.type, abstract: abstractFrom(w.abstract_inverted_index), oa_status: (w.open_access || {}).oa_status,
    is_oa: !!(w.open_access || {}).is_oa, license: oa.license || null, pdf_url: oa.pdf_url || null,
    landing_url: loc.landing_page_url || (doi ? `https://doi.org/${doi}` : null),
    topics: (w.topics || []).slice(0, 3).map((t) => t.display_name), keywords: (w.keywords || []).slice(0, 6).map((k) => k.display_name),
    cited_by: w.cited_by_count || 0, source, added: nowIso(),
  };
}
async function crossref(doi) {
  const r = await fetch(`https://api.crossref.org/works/${encodeURIComponent(doi)}`);
  if (!r.ok) return null;
  const m = (await r.json()).message;
  const dp = ((m.published || m.issued || {})["date-parts"] || [[null]])[0];
  return {
    doi, openalex: null, title: (m.title || [""])[0], authors: (m.author || []).map((a) => `${a.given || ""} ${a.family || ""}`.trim()),
    journal: (m["container-title"] || [""])[0], issn: (m.ISSN || [null])[0], year: dp[0], publication_date: dp.filter(Boolean).join("-"),
    type: m.type, abstract: (m.abstract || "").replace(/<[^>]+>/g, " ").replace(/\s+/g, " ").replace(/^\s*abstract\s*/i, "").trim(),
    oa_status: null, is_oa: false, license: null, pdf_url: null, landing_url: `https://doi.org/${doi}`,
    topics: [], keywords: (m.subject || []).slice(0, 6), cited_by: m["is-referenced-by-count"] || 0, source: "doi", added: nowIso(),
  };
}
async function byDoi(doi) {
  const r = await fetch(`${OA}/works/doi:${encodeURIComponent(doi)}`);
  if (r.ok) return toPaper(await r.json(), "doi");
  return crossref(doi);
}

/* ---------- shared bits ---------- */
const pid = (p) => p.doi || p.id;
const papers = () => Object.values(state.lib.papers || {});
const sharedInfo = (doi) => { const p = state.lib.papers[doi]; return p && TAKEN.has(p.status) ? p : null; };
function weekSlots(key) { return ((state.lib.weeks || {})[key] || {}).slots || []; }
function currentWeekKey() {
  const keys = Object.keys(state.lib.weeks || {}).sort();
  return state.weekKey || keys[keys.length - 1] || isoWeek(new Date());
}
function badgesHtml(p) {
  const b = [];
  if (p.source === "older") b.push(`<span class="badge old">Older classic · ${Number(p.cited_by || 0).toLocaleString()} citations</span>`);
  if (p.is_oa) b.push(`<span class="badge oa">Open access${p.license ? " · " + esc(p.license.toUpperCase()) : ""}</span>`);
  if (p.type === "review") b.push(`<span class="badge">Review</span>`);
  if (p.status) b.push(`<span class="badge st">${esc(p.status)}</span>`);
  (p.topics || []).slice(0, 2).forEach((t) => b.push(`<span class="badge">${esc(t)}</span>`));
  return `<div class="badges">${b.join("")}</div>`;
}
function paperHead(p) {
  if (p.kind === "custom") {
    const ev = p.event || {};
    return `<h3>${esc(p.title)}</h3><div class="meta">${esc(p.type_label || "Custom post")}${ev.when_text ? " · " + esc(ev.when_text) : ""}${ev.place ? " · " + esc(ev.place) : ""}
      ${ev.link ? ` · <a href="${esc(ev.link)}" target="_blank" rel="noopener">link</a>` : ""}</div><div class="badges"><span class="badge">${esc(p.type_label || "Custom")}</span>${p.status ? `<span class="badge st">${esc(p.status)}</span>` : ""}</div>`;
  }
  const authors = (p.authors || []).slice(0, 4).join(", ") + ((p.authors || []).length > 4 ? " et al." : "");
  return `<h3>${esc(p.title)}</h3><div class="meta">${esc(authors)} · <b>${esc(p.journal)}</b> · ${esc(p.publication_date || p.year)} ·
    <a href="https://doi.org/${esc(p.doi)}" target="_blank" rel="noopener">doi.org/${esc(p.doi)}</a></div>${badgesHtml(p)}`;
}
function dateSelect(id, key, value) {
  const slots = weekSlots(key);
  const opts = slots.map((s) => `<option value="${esc(s)}" ${s === value ? "selected" : ""}>${esc(fmtDate(s))}</option>`).join("");
  return `<select data-date="${esc(id)}"><option value="">Choose a day…</option>${opts}<option value="custom" ${value && !slots.includes(value) ? "selected" : ""}>Other date…</option></select>
    <input type="datetime-local" data-custom="${esc(id)}" value="${esc(toLocalInput(value))}" ${value && !slots.includes(value) ? "" : "hidden"}>`;
}
function readDate(container, id) {
  const sel = container.querySelector(`[data-date="${CSS.escape(id)}"]`);
  if (!sel) return null;
  if (sel.value === "custom") return fromLocalInput(container.querySelector(`[data-custom="${CSS.escape(id)}"]`).value);
  return sel.value || null;
}
document.addEventListener("change", (e) => {
  if (e.target.matches("select[data-date]")) {
    const c = e.target.parentElement.querySelector(`[data-custom="${CSS.escape(e.target.dataset.date)}"]`);
    if (c) c.hidden = e.target.value !== "custom";
  }
});

/* ---------- This week ---------- */
function renderWeek() {
  const el = $("#tab-week");
  const keys = Object.keys(state.lib.weeks || {}).sort().reverse();
  const key = currentWeekKey();
  const wk = (state.lib.weeks || {})[key];
  const opts = keys.map((k) => `<option ${k === key ? "selected" : ""}>${esc(k)}</option>`).join("");
  let html = `<h2>This week's picks</h2><p class="lead">Tick the papers to post this week and choose their day. Papers you leave unticked move to the backlog.</p>
    <div class="toolbar"><select id="weekSel" style="width:auto">${opts || `<option>${esc(key)}</option>`}</select>
    <button id="runScan">Run the scan now</button>
    ${wk ? `<span class="meta">Scanned ${esc(fmtDate(wk.scanned))}${wk.confirmed ? " · picks confirmed" : ""}</span>` : ""}</div>`;
  if (!wk || !wk.candidates.length) {
    html += `<div class="empty">No suggestions for ${esc(key)} yet. The scan runs every Monday at 8:00 Vietnam time, or press Run the scan now.</div>`;
    el.innerHTML = html; bindWeek(el); return;
  }
  html += wk.candidates.map((doi) => {
    const p = state.lib.papers[doi]; if (!p) return "";
    const picked = ["picked", "drafted", "approved", "scheduled", "posted"].includes(p.status);
    const locked = ["drafted", "approved", "scheduled", "posted"].includes(p.status);
    return `<div class="card pick" data-doi="${esc(doi)}">
      <input type="checkbox" ${picked || (p.status === "suggested" && p.proposed_date) ? "checked" : ""} ${locked ? "disabled" : ""}>
      <div>${paperHead(p)}<details><summary>Abstract</summary><p>${esc(p.abstract || "No abstract available.")}</p></details></div>
      <div class="side"><label>Publish on</label>${dateSelect(doi, key, p.proposed_date)}
        ${locked ? `<div class="meta" style="margin-top:6px">Already ${esc(p.status)}; change the date in Drafts.</div>` : ""}</div></div>`;
  }).join("");
  html += `<div class="toolbar"><button class="primary" id="confirmPicks">Confirm picks</button><span class="meta">Drafts appear in the Drafts tab a few minutes after you confirm.</span></div>`;
  el.innerHTML = html; bindWeek(el);
}
function bindWeek(el) {
  const sel = $("#weekSel", el); if (sel) sel.onchange = () => { state.weekKey = sel.value; renderWeek(); };
  $("#runScan", el).onclick = () => dispatch("scan.yml");
  const btn = $("#confirmPicks", el); if (!btn) return;
  btn.onclick = () => {
    const key = currentWeekKey();
    const choices = [...el.querySelectorAll(".pick")].map((card) => ({ doi: card.dataset.doi, on: card.querySelector("input[type=checkbox]").checked, date: readDate(card, card.dataset.doi) }));
    const missing = choices.filter((c) => c.on && !c.date);
    if (missing.length) return toast("Choose a day for every ticked paper.");
    mutate(`confirm picks for ${key}`, (lib) => {
      for (const c of choices) {
        const p = lib.papers[c.doi]; if (!p || ["drafted", "approved", "scheduled", "posted"].includes(p.status)) continue;
        if (c.on) { p.status = "picked"; p.proposed_date = c.date; p.week = key; }
        else if (p.status === "suggested" || p.status === "picked") { p.status = "backlog"; p.proposed_date = null; }
      }
      if (lib.weeks[key]) lib.weeks[key].confirmed = true;
    });
  };
}

/* ---------- Drafts ---------- */
function renderDrafts() {
  const el = $("#tab-drafts");
  const filter = state.draftFilter || "open";
  const list = papers().filter((p) => p.post || p.status === "picked")
    .filter((p) => filter === "all" || (filter === "open" ? ["picked", "drafted", "approved"].includes(p.status) : ["scheduled", "posted"].includes(p.status)))
    .sort((a, b) => (a.proposed_date || "9").localeCompare(b.proposed_date || "9"));
  let html = `<h2>Drafts</h2><p class="lead">Edit the text, check the photo, then approve. On the day, copy the text, download the photo, post it on Facebook yourself, then press Mark as posted.</p>
    <div class="toolbar"><select id="draftFilter" style="width:auto">
      <option value="open" ${filter === "open" ? "selected" : ""}>To finish</option>
      <option value="done" ${filter === "done" ? "selected" : ""}>Posted</option>
      <option value="all" ${filter === "all" ? "selected" : ""}>All</option></select>
      <button id="runDrafts">Build drafts now</button></div>`;
  if (!list.length) html += `<div class="empty">Nothing here yet. Confirm some picks in This week, or add a paper from Find papers.</div>`;
  html += list.map((p) => {
    if (!p.post) return `<div class="card">${paperHead(p)}<p class="meta">Picked for ${esc(fmtDate(p.proposed_date))}. The draft is being built; reload in a few minutes.</p></div>`;
    const po = p.post, n = words(po.intro), key = p.week || currentWeekKey();
    return `<div class="card" data-doi="${esc(pid(p))}"><div class="draft">
      <div class="photo-box${po.rerender ? " pending" : ""}"><img src="${esc(imageUrl(p))}" data-path="${esc(po.image || "")}" data-v="${esc(po.image_version || 0)}" alt="Post photo" loading="lazy">
        ${po.rerender ? `<div class="photo-wait">Making a new photo… it appears here by itself in about two minutes.</div>` : ""}
        <div class="meta" style="margin-top:6px">${esc(po.image_credit || "")}${po.image_source_url ? ` · <a href="${esc(po.image_source_url)}" target="_blank" rel="noopener">source</a>` : ""}</div>
        <div class="actions">
          ${p.kind === "custom" ? "" : `<button data-act="next_photo" ${po.rerender ? "disabled" : ""}>Next photo</button>`}
          <button data-act="plain" ${po.rerender ? "disabled" : ""}>${p.kind === "custom" ? "Rebuild photo" : "Plain card"}</button>
          <button data-act="upload" ${po.rerender ? "disabled" : ""}>Upload photo</button><input type="file" accept="image/*" data-upload hidden>
          <a class="btn" href="${esc(imageUrl(p))}" download="${esc((po.image || "photo.jpg").split("/").pop())}">Download photo</a></div></div>
      <div>${paperHead(p)}
        <label>Post title</label><input type="text" data-f="title" value="${esc(po.title)}">
        <label>Introduction</label><textarea data-f="intro">${esc(po.intro)}</textarea>
        <div class="wc ${p.kind === "custom" || (n >= MIN_WORDS && n <= MAX_WORDS) ? "ok" : "bad"}" data-wc>${n} words (aim for ${MIN_WORDS} to ${MAX_WORDS})</div>
        <label>Hashtags</label><input type="text" data-f="hashtags" value="${esc((po.hashtags || []).join(" "))}">
        <label>${p.kind === "custom" ? "Details line (added under the text)" : "Paper line (added under the introduction)"}</label><textarea data-f="footer" style="min-height:70px">${esc(po.footer)}</textarea>
        <div class="grid2"><div><label>Publish on</label>${dateSelect(pid(p), key, p.proposed_date)}</div>
          <div><label>Written by</label><div class="meta" style="padding-top:8px">${po.writer === "template" ? "Template from the abstract" : esc(po.writer)}</div></div></div>
        <div class="actions">
          <button class="primary" data-act="save">Save</button>
          ${p.status === "approved" ? `<button data-act="unapprove">Unapprove</button>` : (["drafted", "picked"].includes(p.status) ? `<button data-act="approve">Approve</button>` : "")}
          <button data-act="copy">Copy text</button>
          ${p.kind === "custom" ? "" : `<button data-act="rewrite">Rewrite text</button>`}
          ${p.status !== "posted" ? `<button data-act="posted">Mark as posted</button>` : ""}
          <button class="danger" data-act="drop">Remove from week</button>
        </div></div></div></div>`;
  }).join("");
  el.innerHTML = html;
  loadRepoImages(el);
  $("#draftFilter", el).onchange = (e) => { state.draftFilter = e.target.value; renderDrafts(); };
  $("#runDrafts", el).onclick = () => dispatch("drafts.yml");
  el.querySelectorAll("textarea[data-f=intro]").forEach((t) => t.addEventListener("input", () => {
    const n = words(t.value), wc = t.parentElement.querySelector("[data-wc]");
    wc.textContent = `${n} words (aim for ${MIN_WORDS} to ${MAX_WORDS})`; wc.className = `wc ${n >= MIN_WORDS && n <= MAX_WORDS ? "ok" : "bad"}`;
  }));
  el.querySelectorAll("[data-act]").forEach((b) => (b.onclick = () => draftAction(b.closest(".card"), b.dataset.act, b)));
}
/* Your own photo for a draft: it goes into the same frame, in place of the found photo. */
function uploadDraftPhoto(card, doi, apply) {
  const input = card.querySelector("[data-upload]");
  input.value = "";
  input.onchange = async () => {
    const file = input.files[0]; if (!file) return;
    if (state.mode === "preview") return toast("Connect the Studio to GitHub first, so the photo can be saved.", 5000);
    const credit = (window.prompt("Photo credit, shown small at the bottom (who took it, licence). Leave empty for none.", "") || "").trim();
    const img = new Image();
    img.onload = async () => {
      const stamp = new Date().toISOString().replace(/[-:T]/g, "").slice(0, 12);
      const path = `images/uploads/${doi.toLowerCase().replace(/[^a-z0-9]+/g, "-").slice(0, 50)}-${stamp}.jpg`;
      toast("Uploading your photo…", 3000);
      try {
        const content = await imageToJpegB64(img);
        if (state.mode === "local") await api("/api/upload", { path, content });
        else { const c = cfg(); await gh(`/repos/${c.repo}/contents/${path}`, { method: "PUT", body: JSON.stringify({ message: `Studio: your photo for ${doi}`, content, branch: c.branch }) }); }
      } catch (e) { return toast(`Photo not uploaded: ${e.message}`, 6000); }
      await mutate(`your photo for ${doi}`, (lib) => {
        const p = lib.papers[doi]; apply(p);
        Object.assign(p.post, { custom_image: path, photo_credit: credit || null, rerender: p.kind === "custom" ? "image" : "upload" });
      });
      toast("Photo uploaded. It shows in the frame here in about two minutes.", 5000); watchRerenders();
    };
    img.onerror = () => toast("That file could not be read as a picture.", 5000);
    img.src = URL.createObjectURL(file);
  };
  input.click();
}
function fullText(po) { return `${po.title}\n\n${po.intro}\n\n${po.footer}\n\n${(po.hashtags || []).join(" ")}`; }
function readDraft(card) {
  const get = (f) => card.querySelector(`[data-f=${f}]`).value.trim();
  return { title: get("title"), intro: get("intro"), footer: get("footer"), hashtags: get("hashtags").split(/\s+/).filter(Boolean).map((h) => (h.startsWith("#") ? h : `#${h}`)), date: readDate(card, card.dataset.doi) };
}
function draftAction(card, act, btn) {
  const doi = card.dataset.doi, d = readDraft(card);
  const apply = (p) => {
    const titleChanged = p.post.title !== d.title;
    Object.assign(p.post, { title: d.title, intro: d.intro, footer: d.footer, hashtags: d.hashtags, updated: nowIso() });
    if (d.date) p.proposed_date = d.date;
    if (titleChanged && !p.post.rerender) p.post.rerender = "image"; // the title is printed on the photo
  };
  switch (act) {
    case "save": return mutate(`edit ${doi}`, (lib) => apply(lib.papers[doi]));
    case "approve":
      if (!d.date) return toast("Choose a publish day first.");
      if (state.lib.papers[doi].kind !== "custom" && (words(d.intro) < MIN_WORDS || words(d.intro) > MAX_WORDS) && !askTwice(btn, `${words(d.intro)} words: click again to approve`)) return;
      return mutate(`approve ${doi}`, (lib) => { apply(lib.papers[doi]); lib.papers[doi].status = "approved"; });
    case "unapprove": return mutate(`unapprove ${doi}`, (lib) => { apply(lib.papers[doi]); lib.papers[doi].status = "drafted"; });
    case "rewrite": return mutate(`rewrite text ${doi}`, (lib) => { lib.papers[doi].post.rerender = "both"; });
    case "upload": return uploadDraftPhoto(card, doi, apply);
    case "next_photo": case "title_page": case "plain":
      return mutate(`photo (${act}) ${doi}`, (lib) => { const p = lib.papers[doi]; apply(p); if (p.kind !== "custom") { delete p.post.custom_image; delete p.post.photo_credit; } p.post.rerender = p.kind === "custom" ? "image" : act; })
        .then(() => { toast(act === "next_photo" ? "Finding another photo. It replaces this one here in about two minutes." : "Making the plain card. It shows here in about two minutes.", 5000); watchRerenders(); });
    case "copy": navigator.clipboard.writeText(fullText(d)).then(() => toast("Post text copied"), () => toast("Copying is blocked here; select the text and copy it by hand.")); return;
    case "posted": return mutate(`mark posted ${doi}`, (lib) => { const p = lib.papers[doi]; apply(p); p.status = "posted"; p.posted_at = nowIso(); });
    case "drop": if (!askTwice(btn, "Click again to move back")) return;
      return mutate(`back to backlog ${doi}`, (lib) => { const p = lib.papers[doi]; p.status = "backlog"; p.proposed_date = null; });
  }
}

/* ---------- Backlog ---------- */
function renderBacklog() {
  const el = $("#tab-backlog");
  const list = papers().filter((p) => p.status === "backlog" || p.status === "suggested" && p.week !== currentWeekKey())
    .sort((a, b) => (b.score || 0) - (a.score || 0));
  const key = currentWeekKey();
  let html = `<h2>Backlog</h2><p class="lead">Papers suggested earlier or saved from a search, not yet posted. Move one into ${esc(key)} or reject it so it never comes back.</p>`;
  if (!list.length) html += `<div class="empty">The backlog is empty.</div>`;
  html += list.map((p) => `<div class="card pick" data-doi="${esc(p.doi)}"><div></div>
    <div>${paperHead(p)}<details><summary>Abstract</summary><p>${esc(p.abstract || "No abstract available.")}</p></details></div>
    <div class="side"><label>Publish on</label>${dateSelect(p.doi, key, null)}
      <div class="actions"><button class="primary" data-act="add">Add to ${esc(key)}</button><button class="danger" data-act="reject">Reject</button></div></div></div>`).join("");
  el.innerHTML = html;
  el.querySelectorAll("[data-act]").forEach((b) => (b.onclick = () => {
    const card = b.closest(".card"), doi = card.dataset.doi;
    if (b.dataset.act === "reject" && !askTwice(b, "Click again to reject")) return;
    if (b.dataset.act === "reject") return mutate(`reject ${doi}`, (lib) => { lib.papers[doi].status = "rejected"; });
    const date = readDate(card, doi); if (!date) return toast("Choose a day first.");
    mutate(`add ${doi} to ${key}`, (lib) => { Object.assign(lib.papers[doi], { status: "picked", week: key, proposed_date: date }); });
  }));
}

/* ---------- Find papers ---------- */
function renderFind() {
  const el = $("#tab-find");
  const jopts = state.journals.map((j) => `<option value="${esc(j.issn)}">${esc(j.name)}</option>`).join("");
  el.innerHTML = `<h2>Find papers</h2><p class="lead">Search OpenAlex by keywords and journal, or paste a DOI. Results already shared or in use are marked.</p>
    <div class="card"><label>Add by DOI</label><div class="row"><input type="text" id="doiIn" placeholder="10.1016/j.tate.2026.105951 or https://doi.org/…"><button class="primary" id="doiGo">Look up</button></div><div id="doiOut"></div></div>
    <div class="card"><div class="grid4">
      <div><label>Keywords</label><input type="text" id="kw" placeholder="e.g. mathematics anxiety primary school"></div>
      <div><label>Journal</label><select id="jr"><option value="">Any journal on the list</option><option value="*">Any journal anywhere</option>${jopts}</select></div>
      <div><label>From year</label><input type="number" id="yr" min="1950" max="2100" placeholder="2020"></div>
      <div><button class="primary" id="searchGo">Search</button></div></div>
      <label style="display:inline-flex;gap:6px;align-items:center;margin-top:10px"><input type="checkbox" id="oaOnly"> Open access only</label>
      <label style="display:inline-flex;gap:6px;align-items:center;margin:10px 0 0 16px"><input type="checkbox" id="topCited"> Most cited first</label></div>
    <div id="results"></div>`;
  $("#doiGo", el).onclick = lookupDoi;
  $("#doiIn", el).onkeydown = (e) => e.key === "Enter" && lookupDoi();
  $("#searchGo", el).onclick = runSearch;
  $("#kw", el).onkeydown = (e) => e.key === "Enter" && runSearch();
}
function resultCard(p) {
  const s = sharedInfo(p.doi);
  const key = currentWeekKey();
  const warn = s ? `<div class="badges"><span class="badge warn">Already ${esc(s.status)}${s.posted_at ? " on " + esc(fmtDate(s.posted_at)) : ""}</span></div>` : "";
  return `<div class="card pick" data-doi="${esc(p.doi)}"><div></div><div>${paperHead({ ...p, status: null })}${warn}
    <details><summary>Abstract</summary><p>${esc(p.abstract || "No abstract available.")}</p></details></div>
    <div class="side"><label>Publish on</label>${dateSelect(p.doi, key, null)}
    <div class="actions"><button class="primary" data-add="week" ${s ? "disabled" : ""}>Add to ${esc(key)}</button><button data-add="backlog" ${s ? "disabled" : ""}>Add to backlog</button></div></div></div>`;
}
function bindResults(container, found) {
  container.querySelectorAll("[data-add]").forEach((b) => (b.onclick = () => {
    const card = b.closest(".card"), doi = card.dataset.doi, p = found[doi], key = currentWeekKey();
    if (b.dataset.add === "week") {
      const date = readDate(card, doi); if (!date) return toast("Choose a day first.");
      mutate(`add ${doi} to ${key}`, (lib) => { lib.papers[doi] = { ...(lib.papers[doi] || {}), ...p, status: "picked", week: key, proposed_date: date }; });
    } else mutate(`save ${doi} to backlog`, (lib) => { lib.papers[doi] = { ...(lib.papers[doi] || {}), ...p, status: "backlog" }; });
  }));
}
async function lookupDoi() {
  const out = $("#doiOut"), doi = normDoi($("#doiIn").value);
  if (!doi) { out.innerHTML = `<p class="err">That does not look like a DOI.</p>`; return; }
  out.innerHTML = `<p class="meta">Looking up ${esc(doi)}…</p>`;
  try {
    const p = await byDoi(doi);
    if (!p) { out.innerHTML = `<p class="err">Not found in OpenAlex or Crossref.</p>`; return; }
    out.innerHTML = resultCard(p); bindResults(out, { [doi]: p });
  } catch (e) { out.innerHTML = `<p class="err">${esc(netMsg(e))}</p>`; }
}
async function runSearch() {
  const box = $("#results"), kw = $("#kw").value.trim(), jr = $("#jr").value, yr = $("#yr").value;
  const f = ["type:article|review"];
  if (jr && jr !== "*") f.push(`primary_location.source.issn:${jr}`);
  else if (!jr && state.journals.length) f.push(`primary_location.source.issn:${state.journals.map((j) => j.issn).join("|")}`);
  if (yr) f.push(`from_publication_date:${yr}-01-01`);
  if ($("#oaOnly").checked) f.push("is_oa:true");
  const params = new URLSearchParams({ filter: f.join(","), per_page: "25" });
  if (kw) params.set("search", kw);
  if ($("#topCited").checked || !kw) params.set("sort", "cited_by_count:desc");
  box.innerHTML = `<p class="meta">Searching…</p>`;
  try {
    const r = await fetch(`${OA}/works?${params}`); if (!r.ok) throw new Error(`OpenAlex ${r.status}`);
    const res = (await r.json()).results.map((w) => toPaper(w, "search")).filter((p) => p.doi);
    const found = Object.fromEntries(res.map((p) => [p.doi, p]));
    box.innerHTML = res.length ? res.map(resultCard).join("") : `<div class="empty">No papers found. Try fewer or different words.</div>`;
    bindResults(box, found);
  } catch (e) { box.innerHTML = `<p class="err">${esc(netMsg(e))}</p>`; }
}

/* ---------- Shared list ---------- */
function renderShared() {
  const el = $("#tab-shared");
  const list = papers().filter((p) => p.kind !== "custom" && ["scheduled", "posted"].includes(p.status)).sort((a, b) => (b.posted_at || b.proposed_date || "").localeCompare(a.posted_at || a.proposed_date || ""));
  el.innerHTML = `<h2>Shared</h2><p class="lead">Every paper already posted. The weekly scan and the DOI box skip these automatically.</p>
    <div class="card"><label>Mark a DOI as already shared (for papers you posted outside the Studio)</label>
      <div class="row"><input type="text" id="markDoi" placeholder="10.xxxx/…"><button id="markGo">Mark as shared</button></div></div>
    ${list.length ? `<div class="card"><table><tr><th>Paper</th><th>Status</th><th>Date</th></tr>${list.map((p) =>
      `<tr><td>${esc(p.title)}<div class="meta"><a href="https://doi.org/${esc(p.doi)}" target="_blank" rel="noopener">${esc(p.doi)}</a></div></td><td>${esc(p.status)}</td><td>${esc(fmtDate(p.posted_at || p.proposed_date))}</td></tr>`).join("")}</table></div>`
      : `<div class="empty">Nothing shared yet.</div>`}`;
  $("#markGo", el).onclick = async () => {
    const doi = normDoi($("#markDoi").value); if (!doi) return toast("That does not look like a DOI.");
    let p = state.lib.papers[doi];
    if (!p) { try { p = await byDoi(doi); } catch (_) { p = null; } }
    p = p || { doi, title: doi, authors: [], journal: "" };
    mutate(`mark ${doi} as shared`, (lib) => { lib.papers[doi] = { ...p, status: "posted", posted_at: p.posted_at || nowIso(), source: p.source || "manual" }; });
  };
}

/* ---------- Settings ---------- */
function renderSettings() {
  const el = $("#tab-settings"), c = cfg();
  if (state.mode === "local") {
    const L = state.local || {};
    el.innerHTML = `<h2>Settings</h2><p class="lead">The Studio is running on your Mac. Your data stays in the EducationalResearchDigest folder in your home folder.</p>
      <div class="card"><table>
        <tr><td>Post text</td><td>${L.writer === "claude" ? (L.claude ? "Written by your Claude (Claude Code on this Mac)" : "Claude Code not found; template from the abstract") : esc(L.writer || "")}</td></tr>
        <tr><td>Weekly scan</td><td>Mondays 8:00</td></tr><tr><td>Calls for papers</td><td>1st and 15th of each month, 8:00</td></tr>
        <tr><td>Running now</td><td>${(L.running || []).length ? esc(L.running.join(", ")) : "nothing"}</td></tr></table>
        <p class="meta">Other settings are in <code>config/settings.yaml</code>.</p></div>
      <div class="card"><h3>Recent activity</h3><table>${(state.lib.log || []).slice(-15).reverse().map((l) => `<tr><td class="meta">${esc(fmtDate(l.at))}</td><td>${esc(l.msg)}</td></tr>`).join("") || "<tr><td>No activity yet.</td></tr>"}</table></div>`;
    return;
  }
  el.innerHTML = `<h2>Settings</h2><p class="lead">Connect the Studio to your repository so your edits are saved there. The token stays in this browser only.</p>
    <div class="card"><div class="grid2">
      <div><label>Repository (owner/name)</label><input type="text" id="sRepo" value="${esc(c.repo || "")}" placeholder="anhduchoang/ERD-Poster"></div>
      <div><label>Branch</label><input type="text" id="sBranch" value="${esc(c.branch)}"></div></div>
      <label>Fine-grained GitHub token (this repository only; Contents: read and write, Actions: read and write)</label>
      <input type="password" id="sToken" value="${c.token ? "••••••••" : ""}" placeholder="github_pat_…" autocomplete="off">
      <div class="actions"><button class="primary" id="sSave">Save and connect</button><button id="sForget">Forget token</button></div>
      <p class="meta">Status: ${state.mode === "github" ? "connected, edits are saved to the repository" : "preview mode, edits stay in this browser"}</p>
      <p class="meta">Post text is written by your Claude when the repository secret CLAUDE_CODE_OAUTH_TOKEN is set, and from the abstract otherwise. You post to Facebook yourself: Copy text, Download photo, then Mark as posted.</p></div>
    ${lockSettingsCard()}
    <div class="card"><h3>Preview mode tools</h3><p class="meta">Use these when testing without a token.</p>
      <div class="actions"><button id="sExport">Export library.json</button><button id="sReset">Discard browser edits</button></div></div>
    <div class="card"><h3>Recent activity</h3><table>${(state.lib.log || []).slice(-15).reverse().map((l) => `<tr><td class="meta">${esc(fmtDate(l.at))}</td><td>${esc(l.msg)}</td></tr>`).join("") || "<tr><td>No activity yet.</td></tr>"}</table></div>`;
  wireLockSettings(el);
  $("#sSave", el).onclick = () => {
    localStorage.setItem(LS.repo, $("#sRepo").value.trim()); localStorage.setItem(LS.branch, $("#sBranch").value.trim() || "main");
    const t = $("#sToken").value.trim(); if (t && !t.startsWith("•")) localStorage.setItem(LS.token, t);
    boot();
  };
  $("#sForget", el).onclick = () => { localStorage.removeItem(LS.token); boot(); };
  $("#sExport", el).onclick = () => {
    const a = document.createElement("a"); a.href = URL.createObjectURL(new Blob([JSON.stringify(state.lib, null, 1)], { type: "application/json" }));
    a.download = "library.json"; a.click();
  };
  $("#sReset", el).onclick = () => { localStorage.removeItem(LS.local); boot(); };
}

/* ---------- boot ---------- */
async function loadJournals() {
  for (const base of ["", "../"]) {
    try {
      const r = await fetch(`${base}config/journals.yaml`, { cache: "no-store" });
      if (!r.ok) continue;
      const text = await r.text();
      state.journals = [...text.matchAll(/name:\s*"([^"]+)",\s*issn:\s*"([^"]+)"/g)].map((m) => ({ name: m[1], issn: m[2] }));
      return;
    } catch (_) { /* next */ }
  }
}
function renderAll() { renderWeek(); renderDrafts(); renderBacklog(); renderShared(); renderCfp(); renderSettings(); }
async function boot() {
  $("#banner").hidden = true;
  await Promise.all([loadLibrary(), loadJournals()]);
  await loadCfp();
  if (state.mode === "local") {
    const L = state.local || {};
    const notes = [];
    if (L.writer === "claude" && !L.claude) notes.push("Claude Code was not found on this Mac, so post text is written from the abstract with the template.");
    if (notes.length) banner(esc(notes.join(" ")));
  } else if (state.mode === "preview") banner(`Preview mode: edits are kept in this browser only. Add your repository and token in <a href="#" data-goto="settings">Settings</a> to save them to GitHub.`);
  renderAll(); renderFind(); renderCustom();
  watchRerenders();
}
/* On the Mac: notice when background work finishes, and offer to refresh without losing typing. */
setInterval(async () => {
  if (state.mode !== "local") return;
  try {
    const ping = await api("/api/ping");
    state.local = ping;
    if (!ping.running.length && !state.fresh) {
      const lib = await api("/api/library");
      if (lib.updated !== state.base) { state.fresh = lib; banner(`New results are ready. <button id="refreshNow">Show them</button>`); }
    }
  } catch (_) { /* server restarting */ }
}, 15000);
document.addEventListener("click", (e) => {
  if (e.target.id === "refreshNow" && state.fresh) { state.lib = state.fresh; state.base = state.lib.updated; state.fresh = null; $("#banner").hidden = true; loadCfp().then(renderAll); return; }
  const t = e.target.closest("[data-tab],[data-goto]"); if (!t) return;
  e.preventDefault();
  const tab = t.dataset.tab || t.dataset.goto;
  document.querySelectorAll("#tabs button").forEach((b) => b.classList.toggle("active", b.dataset.tab === tab));
  document.querySelectorAll(".tab").forEach((s) => s.classList.toggle("active", s.id === `tab-${tab}`));
});
lockGate().then(boot);

/* ---------- Calls for papers ---------- */
async function loadCfp() {
  state.cfp = { calls: {}, runs: [] };
  const c = cfg();
  try {
    if (state.mode === "github") {
      const f = await gh(`/repos/${c.repo}/contents/data/cfp.json?ref=${c.branch}`);
      state.cfp = JSON.parse(b64ToUtf8(f.content)); return;
    }
    const r = await fetch(`${state.dataBase}data/cfp.json`, { cache: "no-store" });
    if (r.ok) state.cfp = await r.json();
  } catch (_) { /* no calls file yet */ }
}
function renderCfp() {
  const el = $("#tab-cfp");
  const status = (state.lib.cfp_status || {});
  const today = new Date().toISOString().slice(0, 10);
  const show = state.cfpShow || "open";
  const calls = Object.values(state.cfp.calls || {})
    .filter((c) => show === "all" || (show === "open" ? c.open && status[c.id] !== "ignored" : status[c.id] === "ignored"))
    .sort((a, b) => (a.next_deadline || "9999").localeCompare(b.next_deadline || "9999"));
  const last = (state.cfp.runs || []).slice(-1)[0];
  let html = `<h2>Calls for papers</h2><p class="lead">Calls for papers and special issues from education journals, collected on the 1st and 15th of each month. Turn any call into a post in the same frame.</p>
    <div class="toolbar"><select id="cfpShow" style="width:auto"><option value="open" ${show === "open" ? "selected" : ""}>Open calls</option><option value="ignored" ${show === "ignored" ? "selected" : ""}>Ignored</option><option value="all" ${show === "all" ? "selected" : ""}>All</option></select>
    <button id="runCfp">Run the scan now</button>${last ? `<span class="meta">Last scan ${esc(fmtDate(last.at))}: ${last.ok.length} pages read, ${last.failed.length} could not be read</span>` : `<span class="meta">No scan yet</span>`}</div>`;
  if (last && last.note) html += `<p class="meta">${esc(last.note)}</p>`;
  if (!calls.length) html += `<div class="empty">No calls to show yet.</div>`;
  html += calls.map((c) => {
    const dls = (c.deadlines || []).map((d) => `<span class="badge ${d.date < today ? "" : "warn"}" style="${d.date < today ? "text-decoration:line-through" : ""}">${esc(d.label)}: ${esc(new Date(d.date + "T00:00:00").toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" }))}</span>`).join("");
    const st = status[c.id];
    return `<div class="card" data-cfp="${esc(c.id)}"><h3>${esc(c.title)}</h3><div class="meta"><b>${esc(c.journal)}</b> · found ${esc(fmtDate(c.first_seen))}${st ? ` · <span class="badge st">${esc(st)}</span>` : ""}</div>
      <div class="badges">${dls || `<span class="badge">No deadline found on the page</span>`}</div>
      ${c.summary ? `<details><summary>From the call's page</summary><p>${esc(c.summary)}</p></details>` : ""}
      <div class="actions"><a class="btn" href="${esc(c.url)}" target="_blank" rel="noopener">Open the call</a>
        <button class="primary" data-cfpact="post">Make a post</button>
        ${st === "ignored" ? `<button data-cfpact="unignore">Show again</button>` : `<button data-cfpact="ignore">Ignore</button>`}</div></div>`;
  }).join("");
  if (last && last.failed.length) {
    html += `<div class="card"><h3>Could not check</h3><p class="meta">These pages refused or failed this time. Open them to look by hand.</p><table>${last.failed.map((f) =>
      `<tr><td>${esc(f.journal)}</td><td><a href="${esc(f.url)}" target="_blank" rel="noopener">open page</a></td><td class="meta">${f.status ? "HTTP " + esc(f.status) : "no answer"}</td></tr>`).join("")}</table></div>`;
  }
  el.innerHTML = html;
  $("#cfpShow", el).onchange = (e) => { state.cfpShow = e.target.value; renderCfp(); };
  $("#runCfp", el).onclick = () => dispatch("cfp.yml");
  el.querySelectorAll("[data-cfpact]").forEach((b) => (b.onclick = () => {
    const id = b.closest("[data-cfp]").dataset.cfp, c = state.cfp.calls[id];
    if (b.dataset.cfpact === "post") return startCustomFromCall(c);
    mutate(`${b.dataset.cfpact} call ${id}`, (lib) => { lib.cfp_status = lib.cfp_status || {}; if (b.dataset.cfpact === "ignore") lib.cfp_status[id] = "ignored"; else delete lib.cfp_status[id]; });
  }));
}
function startCustomFromCall(c) {
  const next = (c.deadlines || []).find((d) => d.date >= new Date().toISOString().slice(0, 10));
  const dl = next ? new Date(next.date + "T00:00:00").toLocaleDateString("en-GB", { day: "numeric", month: "long", year: "numeric" }) : "";
  const theme = c.title.replace(/^(call for papers|special issue)\s*[:\-–]\s*/i, "");
  state.customDraft = {
    type: "Call for papers", badge: "CALL FOR PAPERS", title: `Call for papers: ${theme}`.slice(0, 140),
    when_text: next ? `${next.label === "Deadline" ? "Deadline" : next.label + " due"} ${dl}` : "", place: c.journal, link: c.url, cfp_id: c.id,
    description: `${c.journal} invites submissions for a special issue on "${theme}".`,
  };
  document.querySelector('[data-tab="custom"]').click();
  renderCustom();
}

/* ---------- Custom post (events and calls) ---------- */
const CUSTOM_TYPES = { Event: "EVENT", Webinar: "WEBINAR", Workshop: "WORKSHOP", Conference: "CONFERENCE", "Call for papers": "CALL FOR PAPERS", Announcement: "ANNOUNCEMENT" };
function renderCustom() {
  const el = $("#tab-custom"), d = state.customDraft || { type: "Event", badge: "EVENT" };
  const key = currentWeekKey();
  el.innerHTML = `<h2>Custom post</h2><p class="lead">Announce an event, webinar or call for papers in the same crimson frame. It joins the Drafts list, where you approve it like any other post.</p>
    <div class="draft"><div><canvas id="cPrev" width="1080" height="1350" style="width:100%;border-radius:8px;border:1px solid var(--line)"></canvas>
      <label>Your own photo (optional; leave empty for the plain crimson card)</label><input type="file" id="cPhoto" accept="image/jpeg,image/png,image/webp">
      <label>Photo credit (who took it, licence)</label><input type="text" id="cCredit" value="${esc(d.photo_credit || "")}" placeholder="Photo: VCTLI"></div>
    <div class="card" style="margin:0">
      <div class="grid2"><div><label>Kind</label><select id="cType">${Object.keys(CUSTOM_TYPES).map((t) => `<option ${t === d.type ? "selected" : ""}>${esc(t)}</option>`).join("")}</select></div>
        <div><label>Label on the photo</label><input type="text" id="cBadge" value="${esc(d.badge || "EVENT")}" maxlength="24"></div></div>
      <label>Title</label><input type="text" id="cTitle" value="${esc(d.title || "")}" placeholder="Workshop: writing for international education journals">
      <div class="grid2"><div><label>When (as it should read)</label><input type="text" id="cWhen" value="${esc(d.when_text || "")}" placeholder="Saturday 16 January 2027, 9:00 to 11:30"></div>
        <div><label>Where</label><input type="text" id="cPlace" value="${esc(d.place || "")}" placeholder="Online (Zoom) or a venue"></div></div>
      <label>Link (registration or details)</label><input type="text" id="cLink" value="${esc(d.link || "")}" placeholder="https://…">
      <label>About it (a few sentences)</label><textarea id="cDesc" style="min-height:110px">${esc(d.description || "")}</textarea>
      <div class="actions"><button id="cBuild">Write the post text from these details</button></div>
      <label>Post text</label><textarea id="cText" style="min-height:200px">${esc(d.text || "")}</textarea>
      <label>Hashtags</label><input type="text" id="cTags" value="${esc(d.tags || "#EducationalResearch #ResearchDigest")}">
      <label>Publish on</label>${dateSelect("custom", key, d.date || null)}
      <div class="actions"><button class="primary" id="cSave">Add to Drafts</button><button id="cClear">Clear</button></div>
      <p class="meta">The final photo is made on GitHub with the same layout as this preview.</p></div></div>`;
  const fields = ["cType", "cBadge", "cTitle", "cWhen", "cPlace", "cLink", "cDesc", "cCredit"];
  const redraw = () => drawFrame($("#cPrev"), { title: $("#cTitle").value || "Your title here", meta: [$("#cWhen").value, $("#cPlace").value].filter(Boolean).join(" · "),
    badge: ($("#cBadge").value || "EVENT").toUpperCase(), credit: $("#cCredit").value || "Educational Research Digest", img: state.customImg });
  fields.forEach((f) => $(`#${f}`).addEventListener("input", redraw));
  $("#cType").onchange = () => { $("#cBadge").value = CUSTOM_TYPES[$("#cType").value]; redraw(); };
  $("#cPhoto").onchange = (e) => {
    const file = e.target.files[0]; if (!file) return;
    const img = new Image(); img.onload = () => { state.customImg = img; redraw(); }; img.src = URL.createObjectURL(file);
  };
  $("#cBuild").onclick = () => {
    const t = $("#cTitle").value.trim(), when = $("#cWhen").value.trim(), place = $("#cPlace").value.trim(), link = $("#cLink").value.trim(), desc = $("#cDesc").value.trim();
    const kind = $("#cType").value;
    const lines = kind === "Call for papers"
      ? [`${t}`, desc, when ? `${when}.` : "", "If your work fits this theme, now is a good time to plan your submission. Share this call with colleagues who might be interested."]
      : [`Join us for ${t}${when ? `, ${when}` : ""}${place ? `, ${place}` : ""}.`, desc, "Everyone working in education, from classroom teachers to researchers, is welcome. Please share this with colleagues who might be interested."];
    $("#cText").value = lines.filter(Boolean).join("\n\n") + (link ? `\n\nDetails and registration: ${link}` : "");
  };
  $("#cClear").onclick = () => { state.customDraft = null; state.customImg = null; renderCustom(); };
  $("#cSave").onclick = saveCustom;
  if (state.customImg) redraw(); else if (document.fonts) document.fonts.ready.then(redraw); else redraw();
  redraw();
}
async function imageToJpegB64(img) {
  const scale = Math.min(1, 1600 / Math.max(img.naturalWidth, img.naturalHeight));
  const c = document.createElement("canvas"); c.width = Math.round(img.naturalWidth * scale); c.height = Math.round(img.naturalHeight * scale);
  c.getContext("2d").drawImage(img, 0, 0, c.width, c.height);
  return c.toDataURL("image/jpeg", 0.88).split(",")[1];
}
async function saveCustom() {
  const card = $("#tab-custom");
  const title = $("#cTitle").value.trim(), text = $("#cText").value.trim(), date = readDate(card, "custom");
  if (!title || !text) return toast("Add a title and the post text first.");
  if (!date) return toast("Choose a publish day.");
  const stamp = new Date().toISOString().replace(/[-:T]/g, "").slice(0, 12);
  const id = `custom-${stamp}-${title.toLowerCase().replace(/[^a-z0-9]+/g, "-").slice(0, 30).replace(/-+$/, "")}`;
  let imagePath = null;
  if (state.customImg && state.mode === "local") {
    imagePath = `images/uploads/${id}.jpg`;
    try { await api("/api/upload", { path: imagePath, content: await imageToJpegB64(state.customImg) }); }
    catch (e) { toast(`Photo not saved: ${e.message}`, 6000); imagePath = null; }
  } else if (state.customImg) {
    if (state.mode !== "github") toast("Your photo is used once the Studio is connected to GitHub; the preview keeps the plain card.", 5000);
    else {
      const c = cfg(); imagePath = `images/uploads/${id}.jpg`;
      try { await gh(`/repos/${c.repo}/contents/${imagePath}`, { method: "PUT", body: JSON.stringify({ message: `Studio: photo for ${id}`, content: await imageToJpegB64(state.customImg), branch: c.branch }) }); }
      catch (e) { toast(`Photo not uploaded: ${e.message}`, 6000); imagePath = null; }
    }
  }
  const when = $("#cWhen").value.trim(), place = $("#cPlace").value.trim(), link = $("#cLink").value.trim(), type = $("#cType").value;
  const footerParts = [when && `When: ${when}`, place && `Where: ${place}`, link && `Link: ${link}`].filter(Boolean);
  const cfpId = (state.customDraft || {}).cfp_id;
  await mutate(`custom post ${id}`, (lib) => {
    lib.papers[id] = {
      id, kind: "custom", type_label: type, title, status: "picked", week: currentWeekKey(), proposed_date: date, added: nowIso(), source: "custom",
      event: { when_text: when, place, link, description: $("#cDesc").value.trim() }, cfp_id: cfpId || null,
      post: { title, intro: text, footer: footerParts.join("\n"), hashtags: $("#cTags").value.split(/\s+/).filter(Boolean).map((h) => (h.startsWith("#") ? h : `#${h}`)),
        badge: ($("#cBadge").value || "EVENT").toUpperCase(), meta_line: [when, place].filter(Boolean).join(" · "), custom_image: imagePath,
        photo_credit: $("#cCredit").value.trim() || null, writer: "you", updated: nowIso() },
    };
    if (cfpId) { lib.cfp_status = lib.cfp_status || {}; lib.cfp_status[cfpId] = "drafted"; }
  });
  state.customDraft = null; state.customImg = null; renderCustom();
  document.querySelector('[data-tab="drafts"]').click();
}
/* Draw the frame in the browser; mirrors erd/images.py (the final photo is made by the Action). */
let LOGO_IMG = null;
function frameLogo(cb) {
  if (LOGO_IMG) return LOGO_IMG.complete ? LOGO_IMG : null;
  LOGO_IMG = new Image(); LOGO_IMG.onload = cb; LOGO_IMG.src = "assets/logo.png"; return null;
}
function drawFrame(cv, o) {
  // Same layout as erd/images.py: logo colours, cream serif title shown in full, picture shrinks for long titles.
  const g = cv && cv.getContext && cv.getContext("2d"); if (!g) return;
  const W = 1080, H = 1350, M = 60, maxW = W - 2 * M, top = 168, GAP = 108;
  const C = { crimson: "#9C0217", dark: "#6A0110", gold: "#FFD23F", cream: "#FFFFFF" };
  const serif = (s) => `${s}px "DM Serif Text", Georgia, serif`;
  const sans = (w, s) => `${w} ${s}px "Be Vietnam Pro", "DejaVu Sans", sans-serif`;
  const wrap = (text, f, max) => { g.font = f; const out = []; let line = ""; for (const w of String(text || "").split(/\s+/).filter(Boolean)) { const t = line ? `${line} ${w}` : w; if (!line || g.measureText(t).width <= max) line = t; else { out.push(line); line = w; } } if (line) out.push(line); return out; };
  const metaLines = o.meta ? wrap(o.meta, sans(400, 28), maxW).slice(0, 2) : [];
  const metaH = 16 + 38 * metaLines.length, limit = H - 110;
  let lines = null, size = 24, picB = 520;
  outer: for (const minSize of [40, 26]) for (const pb of [800, 760, 720, 680, 640, 600, 560, 520]) for (let sz = 62; sz >= minSize; sz -= 2) {
    const ls = wrap(o.title, serif(sz), maxW);
    if (pb + GAP + ls.length * Math.floor(sz * 1.18) + metaH <= limit) { lines = ls; size = sz; picB = pb; break outer; }
  }
  if (!lines) lines = wrap(o.title, serif(24), maxW);
  g.textBaseline = "top"; g.textAlign = "left";
  g.fillStyle = C.crimson; g.fillRect(0, 0, W, H);
  const logo = frameLogo(() => drawFrame(cv, o));
  let x = M;
  if (logo) {
    g.save(); g.beginPath(); g.arc(M + 52, 84, 52, 0, Math.PI * 2); g.clip(); g.drawImage(logo, M, 32, 104, 104); g.restore();
    g.strokeStyle = C.gold; g.lineWidth = 3; g.beginPath(); g.arc(M + 52, 84, 50.5, 0, Math.PI * 2); g.stroke();
    x = M + 128;
  }
  g.fillStyle = C.cream; g.font = serif(44); g.textBaseline = "middle"; g.fillText("Educational Research Digest", x, 84); g.textBaseline = "top";
  const px0 = 0, px1 = W, aw = W, ah = picB - top;
  g.fillStyle = C.dark; g.fillRect(px0, top, aw, ah);
  g.save(); g.beginPath(); g.rect(px0, top, aw, ah); g.clip();
  if (o.img) {
    const iw = o.img.naturalWidth, ih = o.img.naturalHeight, s = Math.max(aw / iw, ah / ih);
    const sw = aw / s, sh = ah / s; g.drawImage(o.img, (iw - sw) / 2, (ih - sh) / 3, sw, sh, px0, top, aw, ah);
    const gr = g.createLinearGradient(0, picB - 120, 0, picB); gr.addColorStop(0, "rgba(106,1,16,0)"); gr.addColorStop(1, "rgba(106,1,16,0.6)");
    g.fillStyle = gr; g.fillRect(0, picB - 120, W, 120);
  } else {
    g.strokeStyle = "#76091a"; g.lineWidth = 3;
    for (let i = -ah; i < aw; i += 46) { g.beginPath(); g.moveTo(px0 + i, picB); g.lineTo(px0 + i + ah, top); g.stroke(); }
    g.fillStyle = C.crimson; g.font = serif(300); g.textAlign = "center"; g.textBaseline = "middle"; g.fillText("\u201C", W / 2, (top + picB) / 2 + 60); g.textAlign = "left"; g.textBaseline = "top";
  }
  g.restore();
  g.fillStyle = C.gold; g.fillRect(0, picB, W, 8);
  if (o.badge) {
    g.font = sans(700, 26); const tw = g.measureText(o.badge).width;
    g.fillStyle = C.gold; g.beginPath(); (g.roundRect ? g.roundRect(M, top + 26, tw + 34, 48, 10) : g.rect(M, top + 26, tw + 34, 48)); g.fill();
    g.fillStyle = C.crimson; g.textBaseline = "middle"; g.fillText(o.badge, M + 17, top + 50); g.textBaseline = "top";
  }
  g.fillStyle = C.gold; g.font = serif(110); g.fillText("\u201C", M - 4, picB + 22);
  g.fillStyle = C.cream; g.font = serif(size); let y = picB + GAP;
  for (const l of lines) { g.fillText(l, M, y); y += Math.floor(size * 1.18); }
  y += 16; g.fillStyle = C.cream; g.font = sans(400, 28);
  for (const l of metaLines) { g.fillText(l, M, y); y += 38; }
  const cl = wrap(o.credit || "", sans(400, 19), maxW).slice(0, 2);
  g.fillStyle = C.cream; g.font = sans(400, 19); let cy = H - 36 - 25 * cl.length; for (const l of cl) { g.fillText(l, M, cy); cy += 25; }
}
