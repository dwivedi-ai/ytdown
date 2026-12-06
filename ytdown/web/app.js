"use strict";

const $ = (s, el = document) => el.querySelector(s);
const ICONS = {
  cancel: '<svg viewBox="0 0 24 24" class="ic"><path d="M6 6l12 12M18 6L6 18"/></svg>',
  retry: '<svg viewBox="0 0 24 24" class="ic"><path d="M20 11a8 8 0 1 0-2.3 5.7"/><path d="M20 4v7h-7"/></svg>',
  reveal: '<svg viewBox="0 0 24 24" class="ic"><path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/></svg>',
  remove: '<svg viewBox="0 0 24 24" class="ic"><path d="M4 7h16M10 11v6M14 11v6M6 7l1 12a2 2 0 0 0 2 2h6a2 2 0 0 0 2-2l1-12M9 7V4h6v3"/></svg>',
};
const ACTIVE = new Set(["queued", "resolving", "starting", "downloading", "processing", "retrying"]);
const QUALITY_HINT = {
  mp4: q => q > 1080
    ? "YouTube has no H.264 above 1080p, so this is downloaded as VP9/AV1 and re-encoded to H.264 for Premiere. That's slower."
    : "H.264 video + AAC audio, merged into .mp4, opens in Premiere Pro without conversion.",
  mp3: q => `Best audio track, converted to ${q} kbps MP3 with title/artist tags.`,
};

const ui = {
  mode: localStorage.getItem("mode") || "mp4",
  quality: { mp4: +(localStorage.getItem("q-mp4") || 1080), mp3: +(localStorage.getItem("q-mp3") || 320) },
  status: null,
  rev: -1,
  rows: new Map(),
};

async function api(path, body) {
  const opts = body === undefined ? {} : {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  };
  const r = await fetch(path, opts);
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(data.error || `HTTP ${r.status}`);
  return data;
}

function toast(msg, detail = "", ms = 4200) {
  const t = document.createElement("div");
  t.className = "toast";
  t.textContent = msg;
  if (detail) { const s = document.createElement("small"); s.textContent = detail; t.append(s); }
  $("#toasts").append(t);
  setTimeout(() => t.remove(), ms);
}

const today = () => {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
};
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

/* ---------- composer ---------- */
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
  $("#format").querySelectorAll("button").forEach(b => b.setAttribute("aria-checked", b.dataset.mode === ui.mode));
  const list = ui.status ? ui.status[ui.mode] : (ui.mode === "mp4" ? [2160, 1440, 1080, 720, 480, 360] : [320, 256, 192, 128]);
  if (!list.includes(ui.quality[ui.mode])) ui.quality[ui.mode] = ui.mode === "mp4" ? 1080 : 320;
  const seg = $("#quality");
  const modeChanged = lastQualityMode !== ui.mode;
  if (modeChanged || seg.querySelectorAll("button").length !== list.length) {
    seg.querySelectorAll("button").forEach(b => b.remove());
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
  seg.querySelectorAll("button").forEach(b => b.setAttribute("aria-checked", +b.dataset.q === ui.quality[ui.mode]));
  placeKnob($("#format"));
  placeKnob(seg, !modeChanged);
  $("#q-hint").textContent = QUALITY_HINT[ui.mode](ui.quality[ui.mode]);
}

$("#format").querySelectorAll("button").forEach(b => b.addEventListener("click", () => {
  ui.mode = b.dataset.mode; localStorage.setItem("mode", ui.mode); renderControls();
}));
window.addEventListener("resize", () => { placeKnob($("#format"), false); placeKnob($("#quality"), false); });
document.fonts?.ready.then(() => { placeKnob($("#format"), false); placeKnob($("#quality"), false); });

$("#form").addEventListener("submit", async e => {
  e.preventDefault();
  const text = $("#urls").value.trim();
  if (!text) { $("#urls").focus(); toast("Paste at least one YouTube link first."); return; }
  const go = $("#go");
  go.disabled = true;
  try {
    const res = await api("/api/jobs", { urls: text, mode: ui.mode, quality: ui.quality[ui.mode] });
    if (res.added.length) {
      toast(`Added ${res.added.length} download${res.added.length > 1 ? "s" : ""}`);
      // Keep only the lines that were rejected, so they can be fixed.
      $("#urls").value = res.rejected.map(r => r.url).join("\n");
    }
    if (res.rejected.length) {
      toast(`${res.rejected.length} link${res.rejected.length > 1 ? "s" : ""} skipped`,
        res.rejected.slice(0, 4).map(r => `${r.reason}: ${r.url}`).join("\n"), 7000);
    }
    poll(true);
  } catch (err) {
    toast("Couldn't add downloads", err.message);
  } finally {
    go.disabled = false;
  }
});

$("#urls").addEventListener("keydown", e => {
  if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); $("#form").requestSubmit(); }
});
$("#paste").addEventListener("click", async () => {
  try {
    const t = (await navigator.clipboard.readText()).trim();
    if (!t) return toast("Clipboard is empty.");
    const ta = $("#urls");
    ta.value = (ta.value.trim() ? ta.value.trim() + "\n" : "") + t;
    ta.focus();
  } catch { toast("Clipboard access was blocked. Press Ctrl+V in the box instead."); }
});
const drop = $(".drop");
drop.addEventListener("dragover", e => { e.preventDefault(); drop.classList.add("dragging"); });
drop.addEventListener("dragleave", () => drop.classList.remove("dragging"));
drop.addEventListener("drop", e => {
  e.preventDefault(); drop.classList.remove("dragging");
  const t = e.dataTransfer.getData("text/uri-list") || e.dataTransfer.getData("text/plain");
  if (t) { const ta = $("#urls"); ta.value = (ta.value.trim() ? ta.value.trim() + "\n" : "") + t.trim(); }
});

/* ---------- queue ---------- */
function makeRow(job) {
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
      <button class="icon-btn" data-act="retry" title="Retry">${ICONS.retry}</button>
      <button class="icon-btn" data-act="cancel" title="Cancel">${ICONS.cancel}</button>
      <button class="icon-btn" data-act="remove" title="Remove from list">${ICONS.remove}</button>
    </div>`;
  li.querySelector("img").addEventListener("error", e => { e.target.style.visibility = "hidden"; });
  li.addEventListener("click", async e => {
    const b = e.target.closest("[data-act]");
    if (!b) return;
    try { await api(`/api/jobs/${li.dataset.id}/${b.dataset.act}`, {}); poll(true); }
    catch (err) { toast("Action failed", err.message); }
  });
  return li;
}

function setText(el, v) { if (el.textContent !== v) el.textContent = v; }

function updateRow(li, j) {
  li.dataset.id = j.id;
  li.dataset.status = j.status;
  const img = li.querySelector("img");
  if (j.thumbnail && img.getAttribute("src") !== j.thumbnail) { img.style.visibility = ""; img.src = j.thumbnail; }
  const badge = li.querySelector(".badge");
  setText(badge, j.mode === "mp4" ? (j.quality >= 2160 ? "4K" : `${j.quality}p`) : "MP3");
  setText(li.querySelector(".title"), j.title || j.url);
  li.querySelector(".title").title = j.title || j.url;
  const meta = [j.channel, j.duration ? fmtTime(j.duration) : "", j.day !== today() ? j.day : "", j.note].filter(Boolean).join(" · ");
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
  li.querySelector(".phase").title = phase;
  setText(li.querySelector(".stats"), stats);

  const active = ACTIVE.has(j.status);
  li.querySelector('[data-act="cancel"]').hidden = !active;
  li.querySelector('[data-act="retry"]').hidden = !(j.status === "error" || j.status === "cancelled");
  li.querySelector('[data-act="remove"]').hidden = active;
  li.querySelector('[data-act="reveal"]').hidden = j.status !== "done";
}

function render(state) {
  const list = $("#jobs");
  const seen = new Set();
  let prev = null;
  for (const j of state.jobs) {
    seen.add(j.id);
    let li = ui.rows.get(j.id);
    if (!li) { li = makeRow(j); ui.rows.set(j.id, li); }
    updateRow(li, j);
    // Keep DOM order equal to server order without re-creating rows.
    const want = prev ? prev.nextSibling : list.firstChild;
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
  ].filter(Boolean).join(" · ");
  $("#parallel").textContent = state.parallel;
  document.title = c.active + c.waiting ? `(${c.active + c.waiting}) ytdown` : "ytdown";
  return c.active + c.waiting > 0;
}

let pollTimer = null;
async function poll(now = false) {
  clearTimeout(pollTimer);
  if (now) await new Promise(r => setTimeout(r, 60));
  let busy = false;
  try {
    const state = await api("/api/state");
    busy = render(state);
    setOffline(false);
  } catch {
    setOffline(true);
  }
  pollTimer = setTimeout(poll, busy ? 700 : 2500);
}

document.querySelectorAll("[data-step]").forEach(b => b.addEventListener("click", async () => {
  const n = Math.max(1, Math.min(8, +$("#parallel").textContent + +b.dataset.step));
  $("#parallel").textContent = n;
  await api("/api/parallel", { value: n }).catch(err => toast("Couldn't change it", err.message));
  poll(true);
}));
$("#clear").addEventListener("click", () => api("/api/clear", {}).then(() => poll(true)));
$("#open-root").addEventListener("click", () => api("/api/open", { day: today() }).catch(err => toast("Couldn't open folder", err.message)));

/* ---------- status ---------- */
let problems = [];
let offline = false;
function showBanner() {
  const banner = $("#banner");
  const items = offline
    ? ["<b>ytdown isn't running.</b> Start it again with <code>run.sh</code> (Linux) or <code>run.bat</code> (Windows); this page reconnects by itself."]
    : problems;
  banner.hidden = !items.length;
  banner.innerHTML = items.join("<br><br>");
}
function setOffline(v) {
  if (v === offline) return;
  offline = v;
  showBanner();
}

async function loadStatus() {
  try {
    const s = ui.status = await api("/api/status");
    const sep = s.root.includes("\\") ? "\\" : "/";
    $("#dest").textContent = `${s.root}${sep}${today()}`;
    $(".brand").title = `yt-dlp ${s.ytdlp} · ffmpeg ${s.ffmpeg || "missing"} · JS runtime ${s.js || "missing"}`;
    problems = [];
    if (!s.ffmpeg) problems.push("<b>ffmpeg was not found.</b> It is needed to merge MP4s and make MP3s. Install it (Windows: <code>winget install Gyan.FFmpeg</code>, Fedora: <code>sudo dnf install ffmpeg</code>, Ubuntu: <code>sudo apt install ffmpeg</code>), then restart ytdown.");
    if (!s.js) problems.push("<b>No JavaScript runtime found.</b> YouTube now needs one for reliable downloads. Install Deno (Windows: <code>winget install DenoLand.Deno</code>, Linux: <code>curl -fsSL https://deno.land/install.sh | sh</code>) and restart.");
    if (s.ffmpeg && !s.h264) problems.push("Your ffmpeg has no H.264 encoder, so 1440p/4K downloads can't be converted for Premiere. 1080p and below are fine.");
    showBanner();
    renderControls();
  } catch {
    setOffline(true);
    setTimeout(loadStatus, 3000);
  }
}

renderControls();
loadStatus();
poll();
