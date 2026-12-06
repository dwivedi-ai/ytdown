"use strict";

const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];

const ICONS = {
  cancel: '<svg viewBox="0 0 24 24" class="ic"><path d="M6 6l12 12M18 6L6 18"/></svg>',
  retry: '<svg viewBox="0 0 24 24" class="ic"><path d="M20 11a8 8 0 1 0-2.3 5.7"/><path d="M20 4v7h-7"/></svg>',
  reveal: '<svg viewBox="0 0 24 24" class="ic"><path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/></svg>',
  remove: '<svg viewBox="0 0 24 24" class="ic"><path d="M4 7h16M10 11v6M14 11v6M6 7l1 12a2 2 0 0 0 2 2h6a2 2 0 0 0 2-2l1-12M9 7V4h6v3"/></svg>',
};
const ACTIVE = new Set(["queued", "resolving", "starting", "downloading", "processing", "retrying"]);
const esc = t => String(t).replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const BROWSER_SUB = "Helps with “confirm you’re not a bot” and age-restricted videos. Firefox works best; on Windows, Chrome and Edge usually can’t be read.";
const BROWSER_NAMES = { firefox: "Firefox", chrome: "Chrome", edge: "Edge", brave: "Brave", chromium: "Chromium", opera: "Opera", vivaldi: "Vivaldi", safari: "Safari" };
const QUALITY_HINT = {
  mp4: q => q > 1080
    ? "YouTube has no H.264 above 1080p, so this one is re-encoded for Premiere. It takes a little longer."
    : "H.264 video + AAC audio in an .mp4. Opens in Premiere Pro as is.",
  mp3: q => `Best audio track, converted to a ${q} kbps MP3 with title and artist tags.`,
};

const ui = {
  mode: localStorage.getItem("mode") === "mp3" ? "mp3" : "mp4",
  quality: { mp4: +(localStorage.getItem("q-mp4") || 1080), mp3: +(localStorage.getItem("q-mp3") || 320) },
  status: null,
  settings: null,
  rows: new Map(),
};

/* ---------------------------------------------------------------- helpers */
async function api(path, body) {
  const opts = body === undefined ? {} : {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  };
  const r = await fetch(path, opts);
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(data.error || `HTTP ${r.status}`);
  return data;
}

function toast(msg, detail = "", ms = 3800) {
  const t = document.createElement("div");
  t.className = "toast";
  t.textContent = msg;
  if (detail) { const s = document.createElement("small"); s.textContent = detail; t.append(s); }
  $("#toasts").append(t);
  setTimeout(() => t.remove(), ms);
}

const fmtBytes = n => {
  if (!n) return "";
  const u = ["B", "KB", "MB", "GB"]; let i = 0;
  while (n >= 1024 && i < u.length - 1) { n /= 1024; i++; }
  return `${n.toFixed(i > 1 ? 1 : 0)} ${u[i]}`;
};
const fmtTime = s => {
  if (s == null || !isFinite(s)) return "";
  s = Math.round(s);
  const h = Math.floor(s / 3600), m = Math.floor(s % 3600 / 60), sec = s % 60;
  return h ? `${h}:${String(m).padStart(2, "0")}:${String(sec).padStart(2, "0")}` : `${m}:${String(sec).padStart(2, "0")}`;
};
const todayStr = () => {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
};
function setText(el, v) { if (el.textContent !== v) el.textContent = v; }

/* ---------------------------------------------------------------- mode & quality */
/** Slide a segmented control's thumb under its selected button. */
function placeKnob(seg, animate = true) {
  const sel = seg.querySelector('button[aria-checked="true"]');
  const knob = seg.querySelector(".knob");
  if (!sel || !knob) return;
  seg.classList.toggle("no-anim", !animate);
  knob.style.width = `${sel.offsetWidth}px`;
  knob.style.transform = `translateX(${sel.offsetLeft}px)`;
  if (!animate) requestAnimationFrame(() => seg.classList.remove("no-anim"));
}

let lastQualityMode = null;
function renderControls() {
  document.body.dataset.mode = ui.mode;
  $("#hero").dataset.mode = ui.mode;
  $("#form").dataset.mode = ui.mode;
  $$("#format button").forEach(b => b.setAttribute("aria-checked", b.dataset.mode === ui.mode));

  const list = ui.status ? ui.status[ui.mode] : (ui.mode === "mp4" ? [2160, 1440, 1080, 720, 480, 360] : [320, 256, 192, 128]);
  if (!list.includes(ui.quality[ui.mode])) ui.quality[ui.mode] = ui.mode === "mp4" ? 1080 : 320;
  const seg = $("#quality");
  const modeChanged = lastQualityMode !== ui.mode;
  if (modeChanged || $$("button", seg).length !== list.length) {
    $$("button", seg).forEach(b => b.remove());
    for (const q of list) {
      const c = document.createElement("button");
      c.type = "button"; c.setAttribute("role", "radio"); c.dataset.q = q;
      c.textContent = ui.mode === "mp4" ? (q >= 2160 ? "4K" : `${q}p`) : `${q}k`;
      c.title = ui.mode === "mp4" ? (q > 1080 ? "Re-encoded to H.264 (slower)" : "H.264 + AAC") : `${q} kbps MP3`;
      c.onclick = () => { ui.quality[ui.mode] = q; localStorage.setItem(`q-${ui.mode}`, q); renderControls(); };
      seg.append(c);
    }
    lastQualityMode = ui.mode;
  }
  $$("button", seg).forEach(b => b.setAttribute("aria-checked", +b.dataset.q === ui.quality[ui.mode]));
  requestAnimationFrame(() => { placeKnob($("#format")); placeKnob(seg, !modeChanged); });
  $("#q-hint").textContent = QUALITY_HINT[ui.mode](ui.quality[ui.mode]);
}

function setMode(mode) {
  if (mode === ui.mode) return;
  ui.mode = mode; localStorage.setItem("mode", mode); renderControls();
}
$$("#format button, .hero .mark").forEach(b => b.addEventListener("click", () => setMode(b.dataset.mode)));
const replaceKnobs = () => { placeKnob($("#format"), false); placeKnob($("#quality"), false); };
// Re-measure whenever a control changes size (fonts loading, window resizing, labels changing).
if (window.ResizeObserver) {
  const ro = new ResizeObserver(replaceKnobs);
  $$(".seg").forEach(seg => ro.observe(seg));
} else {
  window.addEventListener("resize", replaceKnobs);
}
document.fonts?.ready.then(replaceKnobs);

/* ---------------------------------------------------------------- composer */
$("#form").addEventListener("submit", async e => {
  e.preventDefault();
  const text = $("#urls").value.trim();
  if (!text) { $("#urls").focus(); toast("Paste a YouTube link first"); return; }
  const go = $("#go");
  go.disabled = true;
  try {
    const res = await api("/api/jobs", { urls: text, mode: ui.mode, quality: ui.quality[ui.mode] });
    if (res.added.length) {
      toast(res.added.length === 1 ? "Added to the queue" : `Added ${res.added.length} downloads`);
      $("#urls").value = res.rejected.map(r => r.url).join("\n"); // keep only what needs fixing
    }
    if (res.rejected.length) {
      toast(`${res.rejected.length} link${res.rejected.length > 1 ? "s" : ""} skipped`,
        res.rejected.slice(0, 4).map(r => `${r.reason}: ${r.url}`).join("\n"), 7000);
    }
    poll(true);
  } catch (err) {
    toast("Couldn't add that", err.message);
  } finally {
    go.disabled = false;
  }
});

$("#urls").addEventListener("keydown", e => {
  if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); $("#form").requestSubmit(); }
});
function appendLinks(t) {
  const ta = $("#urls");
  ta.value = (ta.value.trim() ? ta.value.trim() + "\n" : "") + t.trim();
  ta.focus();
}
$("#paste").addEventListener("click", async () => {
  try {
    const t = (await navigator.clipboard.readText()).trim();
    t ? appendLinks(t) : toast("Your clipboard is empty");
  } catch { toast("The browser blocked the clipboard", "Press Ctrl+V in the box instead"); }
});
const drop = $(".drop");
drop.addEventListener("dragover", e => { e.preventDefault(); drop.classList.add("dragging"); });
drop.addEventListener("dragleave", () => drop.classList.remove("dragging"));
drop.addEventListener("drop", e => {
  e.preventDefault(); drop.classList.remove("dragging");
  const t = e.dataTransfer.getData("text/uri-list") || e.dataTransfer.getData("text/plain");
  if (t) appendLinks(t);
});

/* ---------------------------------------------------------------- queue */
function makeRow() {
  const li = document.createElement("li");
  li.className = "job";
  li.innerHTML = `
    <div class="thumb"><img alt="" loading="lazy" referrerpolicy="no-referrer"><span class="badge"></span></div>
    <div class="body">
      <div class="title"></div>
      <div class="meta"></div>
      <div class="bar"><i></i></div>
      <div class="line"><span class="phase"></span><span class="stats"></span></div>
    </div>
    <div class="actions">
      <button class="icon-btn" data-act="reveal" title="Show in folder">${ICONS.reveal}</button>
      <button class="icon-btn" data-act="retry" title="Try again">${ICONS.retry}</button>
      <button class="icon-btn" data-act="cancel" title="Cancel">${ICONS.cancel}</button>
      <button class="icon-btn" data-act="remove" title="Remove from list">${ICONS.remove}</button>
    </div>`;
  li.querySelector("img").addEventListener("error", e => { e.target.style.visibility = "hidden"; });
  li.addEventListener("click", async e => {
    const b = e.target.closest("[data-act]");
    if (!b) return;
    try { await api(`/api/jobs/${li.dataset.id}/${b.dataset.act}`, {}); poll(true); }
    catch (err) { toast("That didn't work", err.message); }
  });
  return li;
}

function updateRow(li, j) {
  li.dataset.id = j.id;
  li.dataset.status = j.status;
  const img = li.querySelector("img");
  if (j.thumbnail && img.getAttribute("src") !== j.thumbnail) { img.style.visibility = ""; img.src = j.thumbnail; }
  const badge = li.querySelector(".badge");
  setText(badge, j.mode === "mp4" ? (j.quality >= 2160 ? "4K" : `${j.quality}p`) : "MP3");
  badge.className = `badge ${j.mode}`;
  setText(li.querySelector(".title"), j.title || j.url);
  li.querySelector(".title").title = j.title || j.url;
  const meta = [j.channel, j.duration ? fmtTime(j.duration) : "", j.day !== todayStr() ? j.day : "", j.note].filter(Boolean).join(" · ");
  setText(li.querySelector(".meta"), meta || (j.title ? j.url : ""));
  li.querySelector(".bar i").style.width = `${j.status === "done" ? 100 : j.progress.toFixed(1)}%`;

  let phase = j.phase, stats = "";
  if (j.status === "downloading") {
    stats = [`${j.progress.toFixed(0)}%`, j.speed ? `${fmtBytes(j.speed)}/s` : "", j.eta ? `${fmtTime(j.eta)} left` : ""].filter(Boolean).join(" · ");
  } else if (j.status === "processing" && j.progress < 99) {
    stats = `${j.progress.toFixed(0)}%`;
  } else if (j.status === "done") {
    phase = j.filename || "Saved";
    stats = fmtBytes(j.filesize);
  } else if (j.status === "error") {
    phase = j.error || "Failed";
    stats = j.attempts > 1 ? `after ${j.attempts} tries` : "";
  }
  setText(li.querySelector(".phase"), phase);
  li.querySelector(".phase").title = j.status === "done" && j.folder ? `${j.folder}` : phase;
  setText(li.querySelector(".stats"), stats);

  const active = ACTIVE.has(j.status);
  li.querySelector('[data-act="cancel"]').hidden = !active;
  li.querySelector('[data-act="retry"]').hidden = !(j.status === "error" || j.status === "cancelled");
  li.querySelector('[data-act="remove"]').hidden = active;
  li.querySelector('[data-act="reveal"]').hidden = j.status !== "done";
}

function render(state) {
  if ((state.login_problem || "") !== loginProblem) {
    loginProblem = state.login_problem || "";
    showBanner();
  }
  const list = $("#jobs");
  const seen = new Set();
  let prev = null;
  for (const j of state.jobs) {
    seen.add(j.id);
    let li = ui.rows.get(j.id);
    if (!li) { li = makeRow(); ui.rows.set(j.id, li); }
    updateRow(li, j);
    const want = prev ? prev.nextSibling : list.firstChild; // keep DOM order = server order
    if (want !== li) list.insertBefore(li, want);
    prev = li;
  }
  for (const [id, li] of ui.rows) if (!seen.has(id)) { li.remove(); ui.rows.delete(id); }

  $("#empty").hidden = state.jobs.length > 0;
  const c = { active: 0, waiting: 0, done: 0, failed: 0 };
  for (const j of state.jobs) {
    if (["starting", "downloading", "processing", "retrying"].includes(j.status)) c.active++;
    else if (j.status === "queued" || j.status === "resolving") c.waiting++;
    else if (j.status === "done") c.done++;
    else if (j.status === "error") c.failed++;
  }
  $("#counts").textContent = [
    c.active && `${c.active} downloading`, c.waiting && `${c.waiting} waiting`,
    c.done && `${c.done} done`, c.failed && `${c.failed} failed`,
  ].filter(Boolean).join(" · ") || (state.jobs.length ? "" : `Up to ${state.parallel} at a time`);
  $("#clear").hidden = !state.jobs.some(j => !ACTIVE.has(j.status));
  document.title = c.active + c.waiting ? `(${c.active + c.waiting}) ytdown` : "ytdown";
  return c.active + c.waiting > 0;
}

let pollTimer = null;
async function poll(now = false) {
  clearTimeout(pollTimer);
  if (now) await new Promise(r => setTimeout(r, 60));
  let busy = false;
  try {
    busy = render(await api("/api/state"));
    setOffline(false);
  } catch {
    setOffline(true);
  }
  pollTimer = setTimeout(poll, busy ? 700 : 2500);
}

$("#clear").addEventListener("click", () => api("/api/clear", {}).then(() => poll(true)));
$("#open-today").addEventListener("click", () => api("/api/open", {}).catch(err => toast("Couldn't open the folder", err.message)));

/* ---------------------------------------------------------------- settings */
const sheet = $("#settings");

function showSettings(s) {
  ui.settings = s;
  setText($("#dest"), s.today_display);
  $("#dest-btn").title = `Saving to ${s.today}. Click to change.`;
  if (document.activeElement !== $("#set-dir")) $("#set-dir").value = s.root;
  $("#set-dir").placeholder = s.default_root;
  $("#set-date").checked = s.date_folders;
  $("#date-sub").textContent = s.date_folders ? `A new folder for each day, like ${todayStr()}.` : "Everything goes straight into the download folder.";
  setText($("#set-preview"), s.today);
  setText($("#set-parallel"), String(s.parallel));
  $("#set-browser").value = s.cookies_browser || "";
  $("#dir-reset").hidden = !s.download_dir;
}

let savedTimer;
async function saveSettings(patch) {
  try {
    const s = await api("/api/settings", patch);
    showSettings(s);
    $("#dir-error").hidden = true;
    $("#browser-error").hidden = true;
    const el = $("#saved");
    el.classList.add("show");
    clearTimeout(savedTimer);
    savedTimer = setTimeout(() => el.classList.remove("show"), 1600);
    return true;
  } catch (err) {
    if ("cookies_browser" in patch) {
      $("#set-browser").value = ui.settings?.cookies_browser || "";
      $("#browser-error").textContent = err.message;
      $("#browser-error").hidden = false;
    } else if ("download_dir" in patch) {
      $("#dir-error").textContent = err.message;
      $("#dir-error").hidden = false;
    } else {
      toast("Couldn't save that", err.message);
    }
    return false;
  }
}

function openSettings() {
  $("#dir-error").hidden = true;
  $("#browser-error").hidden = true;
  if (ui.settings) showSettings(ui.settings);
  sheet.showModal();
}
$("#open-settings").addEventListener("click", openSettings);
$("#dest-btn").addEventListener("click", openSettings);
$("#settings-done").addEventListener("click", () => sheet.close());
sheet.addEventListener("click", e => { if (e.target === sheet) sheet.close(); }); // click outside

const dirInput = $("#set-dir");
const commitDir = () => {
  const v = dirInput.value.trim();
  if (ui.settings && v === ui.settings.root) return;
  saveSettings({ download_dir: v });
};
dirInput.addEventListener("change", commitDir);
dirInput.addEventListener("keydown", e => { if (e.key === "Enter") { e.preventDefault(); dirInput.blur(); commitDir(); } });

$("#browse").addEventListener("click", async () => {
  const b = $("#browse");
  b.disabled = true; b.textContent = "Choose…";
  try {
    const r = await api("/api/pick-folder", {});
    if (r.path) { dirInput.value = r.path; await saveSettings({ download_dir: r.path }); }
  } catch (err) {
    $("#dir-error").textContent = err.message;
    $("#dir-error").hidden = false;
    dirInput.focus();
  } finally {
    b.disabled = false; b.textContent = "Browse…";
  }
});
$("#dir-reset").addEventListener("click", () => saveSettings({ download_dir: "" }));
$("#dir-open").addEventListener("click", () => api("/api/open", { root: true }).catch(err => toast("Couldn't open the folder", err.message)));
$("#set-date").addEventListener("change", e => saveSettings({ date_folders: e.target.checked }));
$$("#settings [data-step]").forEach(b => b.addEventListener("click", () => {
  const n = Math.max(1, Math.min(8, (ui.settings?.parallel || 3) + +b.dataset.step));
  if (n !== ui.settings?.parallel) saveSettings({ parallel: n });
}));
$("#set-browser").addEventListener("change", async e => {
  const sel = e.target;
  $("#browser-error").hidden = true;
  if (sel.value) {
    sel.disabled = true;
    $("#browser-sub").textContent = `Checking ${BROWSER_NAMES[sel.value] || sel.value}…`;
  }
  await saveSettings({ cookies_browser: sel.value });
  sel.disabled = false;
  $("#browser-sub").textContent = BROWSER_SUB;
});
$("#banner").addEventListener("click", e => { if (e.target.closest("[data-open-settings]")) openSettings(); });

/* ---------------------------------------------------------------- status */
let problems = [];
let loginProblem = "";
let offline = false;
function showBanner() {
  const banner = $("#banner");
  const items = offline
    ? ["<b>ytdown isn't running.</b> Start it again with <code>run.bat</code> (Windows) or <code>./run.sh</code> (Linux). This page reconnects by itself."]
    : loginProblem
      ? [...problems, `<b>Browser login isn't working, so downloads carry on without it.</b> ${esc(loginProblem)} <button type="button" class="link-btn sm" data-open-settings>Open Settings</button>`]
      : problems;
  banner.hidden = !items.length;
  banner.innerHTML = items.join("<br><br>");
}
function setOffline(v) {
  if (v === offline) return;
  offline = v;
  showBanner();
  if (!v) loadStatus();
}

async function loadStatus() {
  try {
    const s = ui.status = await api("/api/status");
    showSettings(s.settings);

    const sel = $("#set-browser");
    if (sel.options.length === 1) {
      for (const b of s.settings.browsers) sel.add(new Option(BROWSER_NAMES[b] || b, b));
      sel.value = s.settings.cookies_browser || "";
    }
    const about = (id, value, missing) => {
      const el = $(id);
      el.textContent = value || missing;
      el.classList.toggle("missing", !value);
    };
    about("#ab-ytdlp", s.ytdlp, "missing");
    about("#ab-ffmpeg", s.ffmpeg && `${s.ffmpeg}${s.h264 ? "" : " (no H.264 encoder)"}`, "Not found");
    about("#ab-js", s.js, "Not found");
    $("#ab-ffmpeg").title = s.ffmpeg_path || "";
    $("#ab-js").title = s.js_path || "";

    problems = [];
    if (!s.ffmpeg) problems.push("<b>ffmpeg isn't installed.</b> ytdown needs it to join video and audio and to make MP3s. Windows: <code>winget install Gyan.FFmpeg</code> · Fedora: <code>sudo dnf install ffmpeg</code> · Ubuntu: <code>sudo apt install ffmpeg</code>. Then restart ytdown.");
    if (!s.js) problems.push("<b>No JavaScript runtime found.</b> YouTube needs one for downloads to work. Windows: <code>winget install DenoLand.Deno</code> (or Node.js) · Linux: <code>curl -fsSL https://deno.land/install.sh | sh</code>. Then restart ytdown.");
    if (s.ffmpeg && !s.h264) problems.push("Your ffmpeg has no H.264 encoder, so 1440p and 4K downloads can't be converted for Premiere. 1080p and below are fine.");
    showBanner();
    renderControls();
  } catch {
    setOffline(true);
    setTimeout(loadStatus, 3000);
  }
}

renderControls();
loadStatus().then(() => { if (location.hash === "#settings") openSettings(); });
poll();
