/* Login screen for the Studio on GitHub Pages.
   This only hides the Studio page. The repository is public, so its files (papers, drafts,
   photos) can still be read on GitHub by anyone who looks there. The password itself is never
   stored: config/studio_lock.json holds a salted PBKDF2-SHA-256 hash made in your browser. */
const LOCK = { file: "config/studio_lock.json", remember: "erd_unlock", session: "erd_unlock_s", iterations: 250000 };

const hex = (buf) => Array.from(new Uint8Array(buf)).map((b) => b.toString(16).padStart(2, "0")).join("");
async function lockHash(password, saltHex, iterations) {
  const salt = Uint8Array.from(saltHex.match(/../g).map((h) => parseInt(h, 16)));
  const key = await crypto.subtle.importKey("raw", new TextEncoder().encode(password), "PBKDF2", false, ["deriveBits"]);
  return hex(await crypto.subtle.deriveBits({ name: "PBKDF2", hash: "SHA-256", salt, iterations }, key, 256));
}
async function newLockRecord(password) {
  const salt = hex(crypto.getRandomValues(new Uint8Array(16)));
  return { version: 1, salt, iterations: LOCK.iterations, hash: await lockHash(password, salt, LOCK.iterations), set_at: new Date().toISOString() };
}
async function readLockFile() {
  try {
    const r = await fetch(`${LOCK.file}?t=${Date.now()}`, { cache: "no-store" });
    if (r.ok) return await r.json();
  } catch (_) { /* fall through */ }
  // Just after setting a password the site may not be rebuilt yet: ask the repository directly.
  try {
    const c = cfg();
    if (c.token && c.repo) { const f = await gh(`/repos/${c.repo}/contents/${LOCK.file}?ref=${c.branch}`); return JSON.parse(b64ToUtf8(f.content)); }
  } catch (_) { /* none */ }
  return null;
}
async function saveLockFile(record, token, repo, branch) {
  const api = (path, opts = {}) => fetch(`https://api.github.com${path}`, { ...opts, headers: { Accept: "application/vnd.github+json", Authorization: `Bearer ${token}`, "X-GitHub-Api-Version": "2022-11-28" } });
  let sha;
  const cur = await api(`/repos/${repo}/contents/${LOCK.file}?ref=${branch}`);
  if (cur.ok) sha = (await cur.json()).sha;
  else if (cur.status === 401 || cur.status === 403) throw new Error("The token was refused. It needs Contents: read and write for this repository.");
  const r = await api(`/repos/${repo}/contents/${LOCK.file}`, { method: "PUT", body: JSON.stringify({ message: "Studio: set the login password", content: utf8ToB64(JSON.stringify(record, null, 1) + "\n"), branch, ...(sha ? { sha } : {}) }) });
  if (!r.ok) throw new Error(r.status === 401 || r.status === 403 || r.status === 404 ? "The token was refused. It needs Contents: read and write for this repository." : `GitHub ${r.status}`);
}

function lockScreen(html) {
  let el = document.getElementById("lock");
  if (!el) { el = document.createElement("div"); el.id = "lock"; document.body.appendChild(el); }
  document.body.classList.add("locked");
  el.innerHTML = `<div class="lock-card"><div class="lock-brand">EDUCATIONAL RESEARCH DIGEST</div><div class="lock-bar"></div>${html}</div>`;
  return el;
}
function unlockScreen() { document.body.classList.remove("locked"); const el = document.getElementById("lock"); if (el) el.remove(); }

function lockGate() {
  if (["127.0.0.1", "localhost"].includes(location.hostname)) { unlockScreen(); return Promise.resolve(); } // the Mac version needs no login
  return new Promise(async (done) => {
    const rec = await readLockFile();
    const kept = localStorage.getItem(LOCK.remember) || sessionStorage.getItem(LOCK.session);
    if (rec && kept && kept === rec.hash) { unlockScreen(); return done(); }
    if (!rec) return setupScreen(done);
    const el = lockScreen(`<h2>Sign in</h2>
      <form id="lockForm"><label>Password</label><input type="password" id="lockPw" autocomplete="current-password" required autofocus>
      <label class="lock-check"><input type="checkbox" id="lockKeep"> Stay signed in on this device</label>
      <button class="primary" type="submit">Sign in</button><p class="lock-msg" id="lockMsg"></p></form>`);
    el.querySelector("#lockForm").onsubmit = async (e) => {
      e.preventDefault();
      const msg = el.querySelector("#lockMsg"); msg.textContent = "Checking…";
      const h = await lockHash(el.querySelector("#lockPw").value, rec.salt, rec.iterations || LOCK.iterations);
      if (h !== rec.hash) { msg.textContent = "That password is not right."; return; }
      (el.querySelector("#lockKeep").checked ? localStorage : sessionStorage).setItem(el.querySelector("#lockKeep").checked ? LOCK.remember : LOCK.session, h);
      unlockScreen(); done();
    };
  });
}

function setupScreen(done) {
  const c = cfg();
  const el = lockScreen(`<h2>Set your login password</h2>
    <p class="lock-note">No password is set yet. Only someone with a GitHub token that can write to this repository can set it, so nobody else can do this step.</p>
    <form id="setupForm">
      <label>Repository (owner/name)</label><input type="text" id="setRepo" value="${esc(c.repo || "")}" required>
      <label>Fine-grained GitHub token for this repository (Contents and Actions: read and write)</label>
      <input type="password" id="setToken" placeholder="github_pat_…" autocomplete="off" required>
      <label>New password</label><input type="password" id="setPw" autocomplete="new-password" minlength="8" required>
      <label>New password again</label><input type="password" id="setPw2" autocomplete="new-password" minlength="8" required>
      <button class="primary" type="submit">Set password and open the Studio</button><p class="lock-msg" id="setMsg"></p></form>
    <p class="lock-note">The page is hidden behind this password, but the repository is public, so its files can still be read on GitHub.</p>`);
  el.querySelector("#setupForm").onsubmit = async (e) => {
    e.preventDefault();
    const msg = el.querySelector("#setMsg"), pw = el.querySelector("#setPw").value;
    if (pw !== el.querySelector("#setPw2").value) { msg.textContent = "The two passwords are not the same."; return; }
    const repo = el.querySelector("#setRepo").value.trim(), token = el.querySelector("#setToken").value.trim(), branch = c.branch || "main";
    msg.textContent = "Saving…";
    try {
      const rec = await newLockRecord(pw);
      await saveLockFile(rec, token, repo, branch);
      localStorage.setItem(LS.repo, repo); localStorage.setItem(LS.token, token); localStorage.setItem(LS.branch, branch);
      sessionStorage.setItem(LOCK.session, rec.hash);
      unlockScreen(); done();
    } catch (err) { msg.textContent = err.message; }
  };
}

/* Settings card: change the password (needs the Studio connected with a token). */
function lockSettingsCard() {
  return `<div class="card"><h3>Login password</h3>
    <p class="meta">Change the password that opens this Studio. It hides the page only; the public repository's files stay readable on GitHub.</p>
    <div class="grid2"><div><label>New password</label><input type="password" id="chPw" autocomplete="new-password" minlength="8"></div>
    <div><label>New password again</label><input type="password" id="chPw2" autocomplete="new-password" minlength="8"></div></div>
    <div class="actions"><button id="chSave">Change password</button><button id="chOut">Sign out on this device</button></div></div>`;
}
function wireLockSettings(el) {
  const save = el.querySelector("#chSave"), out = el.querySelector("#chOut");
  if (out) out.onclick = () => { localStorage.removeItem(LOCK.remember); sessionStorage.removeItem(LOCK.session); location.reload(); };
  if (!save) return;
  save.onclick = async () => {
    const pw = el.querySelector("#chPw").value, c = cfg();
    if (pw.length < 8) return toast("Use at least 8 characters.");
    if (pw !== el.querySelector("#chPw2").value) return toast("The two passwords are not the same.");
    if (!c.token || !c.repo) return toast("Connect the Studio with your token first.");
    try {
      const rec = await newLockRecord(pw);
      await saveLockFile(rec, c.token, c.repo, c.branch);
      if (localStorage.getItem(LOCK.remember)) localStorage.setItem(LOCK.remember, rec.hash);
      sessionStorage.setItem(LOCK.session, rec.hash);
      el.querySelector("#chPw").value = el.querySelector("#chPw2").value = "";
      toast("Password changed. Other devices will ask for the new one.", 4000);
    } catch (err) { toast(err.message, 6000); }
  };
}
