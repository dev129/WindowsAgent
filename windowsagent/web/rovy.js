// Rovy page: talks to Python through window.rovy.postMessage (wx WebView script handler).
"use strict";
const $ = (id) => document.getElementById(id);
const send = (o) => { try { window.rovy.postMessage(JSON.stringify(o)); } catch (e) { console.log("rovy>", o); } };
const VIEW = new URLSearchParams(location.search).get("view") || "chat";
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

// ---------------------------------------------------------------- chat
const MAX = 250;
function addMsg(kind, text) {
  const box = $("msgs");
  const d = document.createElement("div");
  d.className = "m " + kind;
  d.innerHTML = linkify(text);
  box.appendChild(d);
  while (box.children.length > MAX) box.removeChild(box.firstChild);
  box.scrollTop = box.scrollHeight;
}
const STATE_COLORS = { ready: "#69db7c", listening: "#74c0fc", thinking: "#ffd43b", speaking: "#b197fc", working: "#91a7ff", waiting: "#ffa94d", error: "#ff8787" };
function setState(state, label) {
  $("state").textContent = label;
  $("dot").style.background = STATE_COLORS[state] || STATE_COLORS.ready;
  $("dot").style.color = STATE_COLORS[state] || STATE_COLORS.ready;
  const live = state === "listening" || state === "speaking";
  $("orb1").classList.toggle("live", live); $("orb2").classList.toggle("live", live);
}
function setRunning(on) { $("stop").style.display = on ? "" : "none"; $("send").style.display = on ? "none" : ""; }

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
  if (kind === "confirm") return [{ label: "Mat karo", v: "deny" }, { label: "Haan, karo", v: "allow", primary: true }];
  if (kind === "handoff") return (soft ? [{ label: "Screen safe hai", v: "safe" }] : []).concat([{ label: "Ho gaya, aage badho", v: "continue", primary: true }]);
  return [];
}
function waitText(kind, message) {
  if (kind === "confirm") return ["Ye karun?", message];
  if (kind === "handoff") return ["Tumhari baari", message + "\nMain screen nahi padh raha. Khud karo, phir Continue dabao."];
  return ["Sawaal", message + "\nNeeche jawab likho aur Send dabao."];
}
function showWait(kind, message, soft) {
  const [q, d] = waitText(kind, message);
  $("wq").textContent = q; $("wd").textContent = d;
  buttons($("wb"), waitButtons(kind, soft));
  $("wait").classList.add("show");
  if (kind === "ask") $("inp").focus();
}

function submit() {
  const t = $("inp").value.trim();
  if (!t) return;
  $("inp").value = "";
  send({ a: "submit", text: t });
}

// ---------------------------------------------------------------- pill
function wave() { const w = $("wave"); w.innerHTML = ""; for (let i = 0; i < 12; i++) { const b = document.createElement("b"); b.style.animationDelay = (i * 0.07) + "s"; w.appendChild(b); } }
function pillSize() { requestAnimationFrame(() => send({ a: "size", h: Math.ceil($("pill").scrollHeight) })); }
function setPill(p) {
  const b = document.body;
  for (const c of [...b.classList]) if (c.startsWith("m-")) b.classList.remove(c);
  b.classList.add("m-" + p.mode);
  $("porb").classList.toggle("live", p.mode === "listening" || p.mode === "speaking");
  $("ptitle").textContent = p.title || "Rovy";
  $("ptext").textContent = p.text || "";
  $("steps").innerHTML = "";
  for (const s of (p.steps || []).slice(-4)) { const d = document.createElement("div"); d.textContent = s; $("steps").appendChild(d); }
  if (p.wait) {
    const [q, d] = waitText(p.wait.kind, p.wait.message);
    $("pq").textContent = q; $("pd").textContent = d;
    buttons($("pb"), p.wait.kind === "ask" ? [{ label: "Chat mein jawab do", v: "open" }] : waitButtons(p.wait.kind, p.wait.soft));
  }
  $("pstop").style.display = (p.mode === "waiting" && p.wait && p.wait.kind !== "handoff") ? "none" : "";
  pillSize();
}

// ---------------------------------------------------------------- settings
let FIELDS = [], VALUES = {}, SECTION = "general", SECTIONS = [];
function renderNav() {
  const nav = $("nav");
  nav.querySelectorAll("button").forEach((b) => b.remove());
  for (const [id, title] of SECTIONS) {
    const b = document.createElement("button");
    b.textContent = title; b.className = id === SECTION ? "on" : "";
    b.onclick = () => { SECTION = id; renderNav(); renderForm(); };
    nav.appendChild(b);
  }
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
  for (const f of FIELDS) if (f.value !== null && f.value !== undefined && !["info", "status", "buttons"].includes(f.kind)) VALUES[f.key] = f.value;
  if (s.section) SECTION = s.section;
  renderNav(); renderForm();
}

// ---------------------------------------------------------------- from Python
window.rovyRecv = function (m) {
  switch (m.type) {
    case "init":
      setLook(m.look);
      if (m.messages) { $("msgs").innerHTML = ""; for (const [k, t] of m.messages) addMsg(k, t); }
      if (m.state) setState(m.state[0], m.state[1]);
      break;
    case "look": setLook(m.look); break;
    case "msg": addMsg(m.kind, m.text); break;
    case "state": setState(m.state, m.label); break;
    case "running": setRunning(m.on); break;
    case "wait": showWait(m.kind, m.message, m.soft); break;
    case "wait_done": $("wait").classList.remove("show"); break;
    case "focus": $("inp").focus(); break;
    case "pill": setPill(m.pill); break;
    case "settings": setSettings(m.settings); break;
    case "status": { const el = $("st-" + m.key); if (el) el.textContent = m.text; break; }
    case "toast": toast(m.text); break;
  }
};

// ---------------------------------------------------------------- events
document.addEventListener("click", (e) => {
  const a = e.target.closest("a[data-href]");
  if (a) { e.preventDefault(); send({ a: "link", href: a.dataset.href }); }
});
for (const id of ["drag1", "drag2", "drag3"]) {
  $(id).addEventListener("mousedown", (e) => { if (e.button === 0 && !e.target.closest("button,input")) send({ a: "drag" }); });
}
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape" && VIEW !== "pill") send({ a: "hide" });
});
if (VIEW === "chat") {
  $("send").onclick = submit;
  $("inp").addEventListener("keydown", (e) => { if (e.key === "Enter") submit(); });
  $("orb1").onclick = $("orb2").onclick = () => send({ a: "mic" });
  $("stop").onclick = () => send({ a: "stop" });
  $("gear").onclick = () => send({ a: "settings" });
  $("min").onclick = () => send({ a: "hide" });
  $("quick").querySelectorAll("button").forEach((b) => b.onclick = () => send({ a: "submit", text: b.dataset.cmd }));
}
if (VIEW === "pill") {
  wave();
  $("pstop").onclick = () => send({ a: "stop" });
  $("porb").onclick = () => send({ a: "open" });
}
if (VIEW === "settings") {
  $("save").onclick = () => send({ a: "save", values: VALUES });
  $("cancel").onclick = $("sclose").onclick = () => send({ a: "close" });
}
send({ a: "ready", view: VIEW });
