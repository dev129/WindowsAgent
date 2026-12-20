// Rovy page: talks to Python through window.rovy.postMessage (wx WebView script handler).
"use strict";
const $ = (id) => document.getElementById(id);
const send = (o) => { try { window.rovy.postMessage(JSON.stringify(o)); } catch (e) { console.log("rovy>", o); } };
const VIEW = new URLSearchParams(location.search).get("view") || "settings";
document.body.dataset.view = VIEW;
const URL_RE = /(https?:\/\/[^\s<>"']+)/g;

function esc(s) { return String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c])); }
function linkify(s) { return esc(s).replace(URL_RE, (u) => `<a data-href="${u}">${u}</a>`); }
function toast(t) { const el = $("toast"); el.textContent = t; el.style.display = "block"; clearTimeout(toast.h); toast.h = setTimeout(() => el.style.display = "none", 4500); }

function setLook(l) {
  const b = document.body;
  b.classList.toggle("light", !l.dark);
  b.classList.toggle("solid", !l.glass);
  const r = document.documentElement.style;
  r.setProperty("--alpha", String(l.alpha));
  r.setProperty("--a1", l.accent[0]); r.setProperty("--a2", l.accent[1]);
}

// ---------------------------------------------------------------- shared
function buttons(box, list) {
  box.innerHTML = "";
  for (const b of list) {
    const el = document.createElement("button");
    el.className = "btn" + (b.primary ? " primary" : "");
    el.textContent = b.label;
    el.onclick = () => send({ a: "answer", v: b.v });
    box.appendChild(el);
  }
}
function waitButtons(kind, soft) {
  if (kind === "admin") return [{ label: "Mat karo", v: "deny" }, { label: "Haan, admin se karo", v: "allow", primary: true }];
  if (kind === "confirm") return [{ label: "Mat karo", v: "deny" }, { label: "Haan, karo", v: "allow", primary: true }];
  if (kind === "handoff") return (soft ? [{ label: "Screen safe hai", v: "safe" }] : []).concat([{ label: "Ho gaya, aage badho", v: "continue", primary: true }]);
  return [];
}
// -> [question, detail, command box text]
function waitText(kind, message) {
  const lines = String(message || "").split("\n");
  if (kind === "admin") {
    const task = lines.filter((l) => l.startsWith("Task: "));
    const body = lines.slice(1).filter((l) => !l.startsWith("Task: "));
    return [lines[0], "Haan dabane ke baad Windows ka admin prompt aayega, wahan bhi tum hi OK karoge." + (task.length ? "\n" + task[0] : ""), body.join("\n")];
  }
  if (kind === "confirm") return ["Ye karun?", message, ""];
  if (kind === "handoff") return ["Tumhari baari", message + "\nMain screen nahi padh raha. Khud karo, phir Continue dabao.", ""];
  return ["Sawaal", message + "\nUpar bar mein jawab likho aur Enter dabao.", ""];
}

// ---------------------------------------------------------------- pill + type bar
let BAR = false;
function wave() { const w = $("wave"); w.innerHTML = ""; for (let i = 0; i < 12; i++) { const b = document.createElement("b"); b.style.animationDelay = (i * 0.07) + "s"; w.appendChild(b); } }
function pillSize() {
  requestAnimationFrame(() => {
    // the content's own height (the pill fills the window, so measure it with height:auto)
    const el = $("pill"); el.style.height = "auto";
    const h = Math.ceil(el.getBoundingClientRect().height);
    el.style.height = "";
    send({ a: "size", h: h });
  });
}
function renderAnswer(text, error) {
  const box = $("pans"); box.innerHTML = "";
  box.classList.toggle("err", !!error);
  if (!text) return;
  const rows = [];
  let para = [];
  const flush = () => { if (para.length) { const d = document.createElement("div"); d.className = "p"; d.innerHTML = linkify(para.join("\n")); box.appendChild(d); para = []; } };
  for (const line of String(text).split("\n")) {
    const m = line.match(/^\s*[-•]\s+(.*)$/);
    if (m) {
      flush();
      const [left, right] = m[1].split(/\s+\|\s+/, 2);
      const r = document.createElement("div"); r.className = "frow";
      r.innerHTML = `<span>${linkify(left)}</span>` + (right ? `<span class="muted">${esc(right)}</span>` : "");
      box.appendChild(r);
    } else para.push(line);
  }
  flush();
}
function setPill(p) {
  const b = document.body;
  for (const c of [...b.classList]) if (c.startsWith("m-")) b.classList.remove(c);
  b.classList.add("m-" + p.mode);
  const wasBar = BAR;
  BAR = !!p.bar;
  b.classList.toggle("bar", BAR);
  $("porb").classList.toggle("live", p.mode === "listening" || p.mode === "speaking");
  $("ptitle").textContent = p.title || "Rovy";
  $("ptext").textContent = p.text || "";
  if (BAR && p.text !== undefined && (!wasBar || p.set_input)) $("pin").value = p.text || "";
  $("steps").innerHTML = "";
  for (const s of (p.steps || []).slice(-5)) { const d = document.createElement("div"); d.textContent = s; $("steps").appendChild(d); }
  renderAnswer(p.answer || "", p.error);
  if (p.wait) {
    const [q, d, cmd] = waitText(p.wait.kind, p.wait.message);
    $("pq").textContent = q; $("pd").textContent = d;
    $("pcmd").textContent = cmd; $("pcmd").style.display = cmd ? "" : "none";
    b.classList.toggle("admin", p.wait.kind === "admin");
    buttons($("pb"), waitButtons(p.wait.kind, p.wait.soft));
    if (p.wait.kind === "ask" && BAR) { $("pin").value = ""; $("pin").placeholder = "Jawab likho…"; }
  } else {
    b.classList.remove("admin");
    $("pin").placeholder = "Rovy se kuch bhi kaho…";
  }
  const busy = p.mode === "working" || p.mode === "thinking" || (p.mode === "waiting" && p.wait && p.wait.kind === "handoff");
  $("pstop").style.display = busy ? "" : "none";
  if (BAR && (!wasBar || p.focus)) setTimeout(() => { $("pin").focus(); $("pin").select(); }, 30);
  else if (BAR && document.activeElement !== $("pin") && !(p.wait && p.wait.kind !== "ask")) $("pin").focus();  // a refresh never steals the typing
  pillSize();
}
function barSubmit() {
  const t = $("pin").value.trim();
  if (!t) return;
  send({ a: "submit", text: t });
}

// ---------------------------------------------------------------- settings
let FIELDS = [], VALUES = {}, SECTION = "history", SECTIONS = [], NO_SAVE = [];
function renderNav() {
  const nav = $("nav");
  nav.querySelectorAll("button").forEach((b) => b.remove());
  for (const [id, title] of SECTIONS) {
    const b = document.createElement("button");
    b.textContent = title; b.className = id === SECTION ? "on" : "";
    b.onclick = () => { SECTION = id; renderNav(); renderForm(); if (id === "history") send({ a: "history" }); };
    nav.appendChild(b);
  }
  $("save").style.display = NO_SAVE.includes(SECTION) ? "none" : "";
}
function history(rows) {
  const c = document.createElement("div"); c.className = "hist";
  if (!rows.length) { c.innerHTML = '<div class="empty muted">Nothing yet. Press Alt+Space or say "Hi Rovy".</div>'; return c; }
  for (const r of rows) {
    const d = document.createElement("div"); d.className = "h";
    const badge = r.badge ? `<span class="badge${/Denied|No/.test(r.badge) ? " no" : ""}">${esc(r.badge)}</span>` : "";
    d.innerHTML = `<small class="muted">${esc(r.when)}${r.via ? " · " + esc(r.via) : ""}</small>${badge}` +
      `<div>${linkify(r.text)}${r.reply ? ' <span class="arrow">→</span> ' + linkify(r.reply) : ""}</div>`;
    c.appendChild(d);
  }
  return c;
}
function row(f, control, stack) {
  const d = document.createElement("div");
  d.className = "f" + (stack ? " stack" : "");
  const l = document.createElement("div"); l.className = "l";
  l.innerHTML = `<b>${esc(f.label)}</b>` + (f.sub ? `<span>${esc(f.sub)}</span>` : "");
  if (f.label || f.sub) d.appendChild(l);
  if (control) d.appendChild(control);
  return d;
}
function segment(f) {
  const s = document.createElement("div"); s.className = "seg";
  for (const o of f.options) {
    const b = document.createElement("button");
    b.textContent = o.label; b.className = VALUES[f.key] === o.v ? "on" : "";
    b.onclick = () => { VALUES[f.key] = o.v; renderForm(); };
    s.appendChild(b);
  }
  return s;
}
function renderForm() {
  const form = $("form"); form.innerHTML = "";
  $("stitle").textContent = (SECTIONS.find((s) => s[0] === SECTION) || ["", ""])[1];
  for (const f of FIELDS.filter((x) => x.section === SECTION)) {
    let c = null, stack = false;
    if (f.kind === "text" || f.kind === "password" || f.kind === "number") {
      c = document.createElement("input"); c.type = f.kind; c.value = VALUES[f.key] ?? "";
      if (f.hint) c.placeholder = f.hint;
      if (f.min !== undefined) { c.min = f.min; c.max = f.max; }
      c.oninput = () => VALUES[f.key] = c.value;
    } else if (f.kind === "textarea") {
      c = document.createElement("textarea"); c.value = VALUES[f.key] ?? ""; stack = true;
      if (f.hint) c.placeholder = f.hint;
      c.oninput = () => VALUES[f.key] = c.value;
    } else if (f.kind === "choice") {
      c = document.createElement("select");
      for (const o of f.options) { const op = document.createElement("option"); op.value = o.v; op.textContent = o.label; c.appendChild(op); }
      c.value = VALUES[f.key]; c.onchange = () => VALUES[f.key] = c.value;
    } else if (f.kind === "seg") {
      c = segment(f);
    } else if (f.kind === "bool") {
      c = document.createElement("div"); c.className = "sw" + (VALUES[f.key] ? " on" : "");
      c.onclick = () => { VALUES[f.key] = !VALUES[f.key]; c.classList.toggle("on", VALUES[f.key]); };
    } else if (f.kind === "slider") {
      c = document.createElement("input"); c.type = "range"; c.min = f.min; c.max = f.max; c.value = VALUES[f.key];
      c.oninput = () => { VALUES[f.key] = Number(c.value); document.documentElement.style.setProperty("--alpha", String(c.value / 100)); };
    } else if (f.kind === "style") {
      c = document.createElement("div"); c.className = "styles";
      for (const o of f.options) {
        const b = document.createElement("button");
        b.className = (o.v === "glass" ? "g" : "s") + (VALUES[f.key] === o.v ? " on" : "");
        b.innerHTML = `<b>${esc(o.label)}</b><small>${o.v === "glass" ? "Blur + transparent" : "Kam GPU, battery bachao"}</small>`;
        b.onclick = () => { VALUES[f.key] = o.v; renderForm(); };
        c.appendChild(b);
      }
    } else if (f.kind === "swatches") {
      c = document.createElement("div"); c.className = "swatches";
      for (const o of f.options) {
        const b = document.createElement("button");
        b.style.background = `linear-gradient(135deg, ${o.c1}, ${o.c2})`; b.title = o.label;
        b.className = VALUES[f.key] === o.v ? "on" : "";
        b.onclick = () => { VALUES[f.key] = o.v; document.documentElement.style.setProperty("--a1", o.c1); document.documentElement.style.setProperty("--a2", o.c2); renderForm(); };
        c.appendChild(b);
      }
    } else if (f.kind === "history") {
      c = history(f.value || []); stack = true;
    } else if (f.kind === "info") {
      c = document.createElement("div"); c.className = "info"; c.textContent = f.value; stack = true;
    } else if (f.kind === "status") {
      c = document.createElement("div"); c.className = "status"; c.id = "st-" + f.key; c.textContent = f.value || "";
    } else if (f.kind === "buttons") {
      c = document.createElement("div"); c.className = "row"; c.style.justifyContent = "flex-start"; stack = true;
      for (const b of f.buttons) {
        const el = document.createElement("button");
        el.className = "btn" + (b.primary ? " primary" : "") + (b.danger ? " danger" : "");
        el.textContent = b.label;
        el.onclick = () => send({ a: "action", id: b.id, values: VALUES });
        c.appendChild(el);
      }
    }
    form.appendChild(row(f, c, stack));
  }
}
function setSettings(s) {
  SECTIONS = s.sections; FIELDS = s.fields; VALUES = {};
  for (const f of FIELDS) if (f.value !== null && f.value !== undefined && !["info", "status", "buttons", "history"].includes(f.kind)) VALUES[f.key] = f.value;
  if (s.section) SECTION = s.section;
  if (s.no_save) NO_SAVE = s.no_save;
  if (s.header) setHeader(s.header);
  renderNav(); renderForm();
}

function setHeader(h) { $("hname").textContent = h.name; $("hver").textContent = h.version + " · " + h.status; }
function setHistory(rows) {
  const f = FIELDS.find((x) => x.kind === "history");
  if (f) f.value = rows;
  if (SECTION === "history") renderForm();
}

// ---------------------------------------------------------------- from Python
window.rovyRecv = function (m) {
  switch (m.type) {
    case "init": setLook(m.look); break;
    case "look": setLook(m.look); break;
    case "pill": setPill(m.pill); break;
    case "settings": setSettings(m.settings); break;
    case "header": setHeader(m.header); break;
    case "history": setHistory(m.rows); break;
    case "section": SECTION = m.section; renderNav(); renderForm(); break;
    case "status": { const el = $("st-" + m.key); if (el) el.textContent = m.text; break; }
    case "toast": toast(m.text); break;
    case "focus": if (BAR) { $("pin").focus(); } break;
  }
};

// ---------------------------------------------------------------- events
document.addEventListener("click", (e) => {
  const a = e.target.closest("a[data-href]");
  if (a) { e.preventDefault(); send({ a: "link", href: a.dataset.href }); }
});
for (const id of ["drag2", "drag3"]) {
  $(id).addEventListener("mousedown", (e) => { if (e.button === 0 && !e.target.closest("button,input")) send({ a: "drag" }); });
}
document.addEventListener("keydown", (e) => {
  if (e.key !== "Escape") return;
  if (VIEW === "pill") { if (BAR) send({ a: "hide_bar" }); }
  else send({ a: "hide" });
});
if (VIEW === "pill") {
  wave();
  $("pstop").onclick = () => send({ a: "stop" });
  $("pin").addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); barSubmit(); } });
}
if (VIEW === "settings") {
  $("save").onclick = () => send({ a: "save", values: VALUES });
  $("cancel").onclick = $("sclose").onclick = () => send({ a: "close" });
  $("smin").onclick = () => send({ a: "minimize" });
}
send({ a: "ready", view: VIEW });
