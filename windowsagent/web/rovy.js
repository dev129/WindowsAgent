// Friday page: talks to Python through window.rovy.postMessage (wx WebView script handler).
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

// ---------------------------------------------------------------- Blob buddy (0.7.0 icon), animated with anime.js
// Moods: idle (blinks now and then), listening (breathes), thinking/working (bounces, looks around),
// speaking (mouth moves), waiting (tilts, amber cheeks). Without anime.js it just sits there, smiling.
const A = window.anime || null;
let BUDDY_N = 0;
function makeBuddy(el, blue) {
  if (!el) return null;
  const id = "bg-b" + (BUDDY_N++);
  const [g1, g2] = blue ? ["#74c0fc", "#4c6ef5"] : ["#748ffc", "#9775fa"];  // 0.9 HUD: calm blue
  el.innerHTML = `<svg viewBox="0 0 100 100" class="bsvg" aria-hidden="true">
    <defs><linearGradient id="${id}" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="${g1}"/><stop offset="1" stop-color="${g2}"/></linearGradient></defs>
    <g class="bbody"><path d="M50 9 C74 9 92 25 92 49 C92 75 74 93 50 93 C26 93 8 75 8 49 C8 25 26 9 50 9 Z" fill="url(#${id})"/>
      <ellipse cx="37" cy="28" rx="12" ry="6.5" fill="#fff" opacity=".28"/>
      <circle class="cheek" cx="25" cy="62" r="5" fill="${blue ? "#a5d8ff" : "#f783ac"}" opacity=".75"/><circle class="cheek" cx="75" cy="62" r="5" fill="${blue ? "#a5d8ff" : "#f783ac"}" opacity=".75"/>
      <g class="beyes"><g><circle cx="37" cy="48" r="7" fill="#1b1e2c"/><circle cx="39" cy="45.5" r="2.4" fill="#fff"/></g>
        <g><circle cx="63" cy="48" r="7" fill="#1b1e2c"/><circle cx="65" cy="45.5" r="2.4" fill="#fff"/></g></g>
      <path class="bmouth" d="M40 63 Q50 72 60 63" stroke="#1b1e2c" stroke-width="5" fill="none" stroke-linecap="round"/></g></svg>`;
  return { el, body: el.querySelector(".bbody"), eyes: el.querySelector(".beyes"), mouth: el.querySelector(".bmouth"),
           cheeks: el.querySelectorAll(".cheek"), mood: "", anims: [], blink: null, cheek: blue ? "#a5d8ff" : "#f783ac" };
}
function buddyStop(b) {
  for (const x of b.anims) { try { x.revert ? x.revert() : x.pause(); } catch (e) { /* already gone */ } }
  b.anims = [];
}
function buddyBlink(b) {
  if (!A) return;
  clearTimeout(b.blink);
  const once = () => {
    if (b.mood !== "talking") A.animate(b.eyes, { scaleY: [1, 0.1, 1], duration: 220, ease: "inOutSine" });
    b.blink = setTimeout(once, 2600 + Math.random() * 2400);
  };
  b.blink = setTimeout(once, 1200);
}
function buddyMood(b, mood) {
  if (!b || b.mood === mood) return;
  b.mood = mood;
  buddyStop(b);
  for (const c of b.cheeks) c.setAttribute("fill", mood === "waiting" ? "#ffa94d" : b.cheek);
  if (!A) return;
  const add = (t, p) => b.anims.push(A.animate(t, p));
  for (const t of [b.body, b.eyes, b.mouth]) { t.style.transformBox = "fill-box"; t.style.transformOrigin = "50% 50%"; }
  if (mood === "listening") {
    add(b.body, { scale: [1, 1.07], duration: 700, ease: "inOutSine", loop: true, alternate: true });
  } else if (mood === "thinking" || mood === "working") {
    add(b.body, { translateY: [0, -4], duration: 420, ease: "outQuad", loop: true, alternate: true });
    add(b.eyes, { translateX: [-2.5, 2.5], duration: 900, ease: "inOutSine", loop: true, alternate: true });
  } else if (mood === "talking") {
    add(b.mouth, { scaleY: [1, 1.9], duration: 160, ease: "inOutSine", loop: true, alternate: true });
    add(b.body, { scale: [1, 1.03], duration: 320, ease: "inOutSine", loop: true, alternate: true });
  } else if (mood === "waiting") {
    add(b.body, { rotate: [-6, 6], duration: 900, ease: "inOutSine", loop: true, alternate: true });
  } else if (mood === "error") {
    add(b.body, { translateX: [0, -3, 3, -2, 0], duration: 420, ease: "linear" });
  } else {
    add(b.body, { scale: [0.92, 1], duration: 380, ease: "outBack" });
  }
}
const MOODS = { listening: "listening", thinking: "thinking", working: "working", speaking: "talking", waiting: "waiting", error: "error" };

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
  b.classList.toggle("compact", !!p.compact);
  b.classList.toggle("waitcard", !!p.wait);
  $("porb").classList.toggle("live", p.mode === "listening" || p.mode === "speaking");
  buddyMood(PB, MOODS[p.mode] || "idle");
  $("ptitle").textContent = p.title || "Friday";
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
    $("pin").placeholder = "Friday se kuch bhi kaho…";
  }
  const busy = p.mode === "working" || p.mode === "thinking" || (p.mode === "waiting" && p.wait && p.wait.kind === "handoff");
  $("pstop").style.display = busy ? "" : "none";
  if (BAR && (!wasBar || p.focus)) setTimeout(() => { $("pin").focus(); $("pin").select(); }, 30);
  else if (BAR && document.activeElement !== $("pin") && !(p.wait && p.wait.kind !== "ask")) $("pin").focus();  // a refresh never steals the typing
  pillSize();
}
let ROWS = [], SEL = 0, ROWS_Q = "";
function clock() {
  const d = new Date();
  $("btime").innerHTML = `<b>${d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}</b>` +
    d.toLocaleDateString([], { weekday: "short", day: "numeric", month: "short" });
}
function hlTitle(t, hl) {
  const set = new Set(hl || []);
  let out = "";
  for (let i = 0; i < t.length; i++) out += set.has(i) ? `<em>${esc(t[i])}</em>` : esc(t[i]);
  return out;
}
function drawRows() {
  const box = $("rows"); box.innerHTML = "";
  ROWS.forEach((r, i) => {
    const d = document.createElement("div");
    d.className = "rrow" + (i === SEL ? " sel" : "") + (r.kind === "ask" ? " ask" : "");
    const key = i === SEL ? "Enter" : (i < 9 ? "Alt+" + (i + 1) : "");
    d.innerHTML = `<div class="ric" style="background:${r.kind === "ask" ? "" : esc(r.color)}">${esc(r.icon || "")}</div>` +
      `<div class="rtx"><b>${hlTitle(r.title, r.hl)}</b><small>${esc(r.sub || "")}</small></div>` +
      (key ? `<span class="rk">${key}</span>` : "");
    d.onmouseenter = () => { if (SEL !== i) { SEL = i; drawRows(); } };
    d.onclick = (e) => pickRow(i, e.ctrlKey);
    box.appendChild(d);
  });
  document.body.classList.toggle("hasrows", ROWS.length > 0);
}
function pickRow(i, folder) {
  const r = ROWS[i];
  if (!r) return;
  send({ a: "pick", id: r.id, folder: !!folder });
}
function setRows(q, rows) {
  if (q && q !== $("pin").value) return;  // an older answer; he typed on
  ROWS = rows || []; ROWS_Q = q; SEL = 0;
  drawRows(); pillSize();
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
  if (!rows.length) { c.innerHTML = '<div class="empty muted">Nothing yet. Press Alt+Space or say "Friday".</div>'; return c; }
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
    } else if (f.kind === "report") {
      c = document.createElement("pre"); c.className = "report"; c.id = "st-" + f.key; c.textContent = f.value || ""; stack = true;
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
  WELCOME = null; document.body.classList.remove("welcome"); $("foot").style.display = "";
  $("nav").querySelectorAll(".wsteps").forEach((b) => b.remove());
  SECTIONS = s.sections; FIELDS = s.fields; VALUES = {};
  for (const f of FIELDS) if (f.value !== null && f.value !== undefined && !["info", "status", "buttons", "history", "report"].includes(f.kind)) VALUES[f.key] = f.value;
  if (s.section) SECTION = s.section;
  if (s.no_save) NO_SAVE = s.no_save;
  if (s.header) setHeader(s.header);
  renderNav(); renderForm();
}

// ---------------------------------------------------------------- first start (0.7.0)
let WELCOME = null;
const WSTEPS = ["Language", "Microphone", "Screen access", "Ready"];
function wbtn(label, act, extra, primary) {
  const b = document.createElement("button");
  b.className = "btn" + (primary ? " primary" : ""); b.textContent = label;
  b.onclick = () => send(Object.assign({ a: act, step: WELCOME.step }, extra || {}));
  return b;
}
function choice(list, cur, act) {
  const box = document.createElement("div"); box.className = "wopts";
  for (const o of list) {
    const d = document.createElement("div");
    d.className = "wopt" + (o.v === cur ? " sel" : "");
    d.innerHTML = `<div class="r"></div><div><b>${esc(o.label)}</b><span class="muted">${esc(o.sub)}</span></div>`;
    d.onclick = () => send({ a: act, v: o.v, step: WELCOME.step });
    box.appendChild(d);
  }
  return box;
}
function renderWelcome(w) {
  WELCOME = w;
  document.body.classList.add("welcome");
  const nav = $("nav");
  nav.querySelectorAll("button,.wsteps").forEach((b) => b.remove());
  const st = document.createElement("div"); st.className = "wsteps";
  WSTEPS.forEach((t, i) => {
    const n = i + 1, d = document.createElement("div");
    d.className = n === w.step ? "on" : n < w.step ? "done" : "";
    d.innerHTML = `<i>${n < w.step ? "✓" : n}</i>${esc(t)}`;
    st.appendChild(d);
  });
  nav.appendChild(st);
  const f = $("form"); f.innerHTML = "";
  const head = (t, lead) => { $("stitle").textContent = t; const p = document.createElement("p"); p.className = "lead muted"; p.textContent = lead; f.appendChild(p); };
  const foot = document.createElement("div"); foot.className = "wfoot";
  if (w.step === 1) {
    head("Which language should Friday answer in?", "This is how Friday talks to you. The Settings window stays in English (UK). You can change it later in Settings > Voice.");
    f.appendChild(choice(w.langs, w.lang, "welcome_lang"));
    foot.append(wbtn("Skip setup", "welcome_skip"), wbtn("Next", "welcome_step", { to: 2 }, true));
  } else if (w.step === 2) {
    head("Microphone, for \"Friday\"", "Friday listens only for the wake word, on this laptop, with Windows' own speech engine. What you say after \"Friday\" goes to Gemini.");
    const c = document.createElement("div"); c.className = "wcard";
    const badge = w.mic === "on" ? '<span class="st ok">Windows: allowed</span>' : w.mic === "off" ? '<span class="st off">Windows: off for apps</span>' : '<span class="st">Windows: not sure</span>';
    c.innerHTML = `<div class="hd"><b>Windows microphone access</b>${badge}</div><p class="muted">${w.mic === "on" ? "Windows already lets desktop apps use the mic." : "Windows has to let desktop apps use the mic. Friday opens that page; switch on \"Let desktop apps access your microphone\", then press Check again."}</p>`;
    const r = document.createElement("div"); r.className = "row"; r.style.justifyContent = "flex-start";
    if (w.mic !== "on") r.append(wbtn("Open Windows mic settings", "welcome_mic_open", null, true), wbtn("Check again", "welcome_step", { to: 2 }));
    c.appendChild(r); f.appendChild(c);
    foot.append(wbtn("Back", "welcome_step", { to: 1 }), wbtn("Not now (type with Alt+Space)", "welcome_mic_skip"),
                wbtn("Use \"Friday\"", "welcome_mic_yes", null, true));
  } else if (w.step === 3) {
    head("Screen access", "To do a task inside an app, Friday reads the window you're working in. Password, payment and bank screens are never read. Friday asks first: choose one.");
    f.appendChild(choice(w.screens, w.screen, "welcome_screen"));
    foot.append(wbtn("Back", "welcome_step", { to: 2 }), wbtn("Next", "welcome_step", { to: 4 }, true));
  } else {
    head("You're all set", "");
    const lang = (w.langs.find((x) => x.v === w.lang) || {}).label || w.lang;
    const scr = (w.screens.find((x) => x.v === w.screen) || {}).label || w.screen;
    const c = document.createElement("div"); c.className = "wcard";
    c.innerHTML = `<p>Replies: <b>${esc(lang)}</b><br>Voice: <b>${w.voice_on ? "\"Friday\" is on" : "off (type with Alt+Space)"}</b><br>Screen: <b>${esc(scr)}</b></p>` +
      `<p class="muted">Alt+Space opens the type bar from any app. Deleting files or running commands always asks you first, then Windows asks too. You can change all of this in Settings.</p>`;
    f.appendChild(c);
    foot.append(wbtn("Back", "welcome_step", { to: 3 }), wbtn("Start using Friday", "welcome_done", null, true));
  }
  f.appendChild(foot);
  $("foot").style.display = "none";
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
    case "welcome": if (m.header) setHeader(m.header); renderWelcome(m.welcome); break;
    case "history": setHistory(m.rows); break;
    case "section": SECTION = m.section; renderNav(); renderForm(); break;
    case "status": { const el = $("st-" + m.key); if (el) el.textContent = m.text; const f = FIELDS.find((x) => x.key === m.key); if (f) f.value = m.text; break; }
    case "toast": toast(m.text); break;
    case "ping": send({ a: "pong" }); break;
    case "rows": setRows(m.q, m.rows); break;
    case "focus": if (BAR) { $("pin").focus(); } else if (VIEW === "home") { $("hin").focus(); } break;
    case "home": setHome(m.home); break;
    case "home_line": homeLine(m.k, m.t); break;
    case "orb": setOrb(m.orb); break;
  }
};

// ---------------------------------------------------------------- events
document.addEventListener("click", (e) => {
  const a = e.target.closest("a[data-href]");
  if (a) { e.preventDefault(); send({ a: "link", href: a.dataset.href }); }
});
for (const id of ["drag2", "drag3", "drag4", "odrag"]) {
  $(id).addEventListener("mousedown", (e) => { if (e.button === 0 && !e.target.closest("button,input")) send({ a: "drag" }); });
}
document.addEventListener("keydown", (e) => {
  if (e.key !== "Escape") return;
  if (VIEW === "pill") { if (BAR) send({ a: "hide_bar" }); }
  else send({ a: "hide" });
});
let PB = null;
if (VIEW === "pill") {
  PB = makeBuddy($("porb")); buddyBlink(PB); buddyMood(PB, "idle");
  wave();
  $("pstop").onclick = () => send({ a: "stop" });
  $("pclose").onclick = () => send({ a: "close" });  // 0.7.2: always a way to make it go away
  // 0.8 Flow-style bar: rows as he types, keyboard only
  let qTimer = null;
  $("pin").addEventListener("input", () => {
    clearTimeout(qTimer);
    const q = $("pin").value;
    qTimer = setTimeout(() => send({ a: "query", q: q }), 60);
  });
  $("pin").addEventListener("keydown", (e) => {
    const n = ROWS.length;
    if (e.key === "ArrowDown" && n) { e.preventDefault(); SEL = (SEL + 1) % n; drawRows(); return; }
    if (e.key === "ArrowUp" && n) { e.preventDefault(); SEL = (SEL - 1 + n) % n; drawRows(); return; }
    if (e.key === "Tab") { e.preventDefault(); barSubmit(); return; }  // always: ask Friday
    if (e.altKey && /^[1-9]$/.test(e.key) && ROWS[+e.key - 1]) { e.preventDefault(); pickRow(+e.key - 1, false); return; }
    if (e.key === "Enter") {
      e.preventDefault();
      if (n && ROWS_Q === $("pin").value) pickRow(SEL, e.ctrlKey);
      else barSubmit();
    }
  });
  setInterval(clock, 15000); clock();
}
if (VIEW === "settings") {
  const SB = makeBuddy($("sbuddy")); buddyBlink(SB); buddyMood(SB, "idle");
  $("save").onclick = () => send({ a: "save", values: VALUES });
  $("cancel").onclick = $("sclose").onclick = () => send({ a: "close" });
  $("smin").onclick = () => send({ a: "minimize" });
}
// ---------------------------------------------------------------- 0.9 calm blue HUD (Home) + corner orb
let HB = null, HB2 = null, OB = null;
function setMood(mode) {
  const b = document.body;
  for (const c of [...b.classList]) if (c.startsWith("m-")) b.classList.remove(c);
  b.classList.add("m-" + (mode || "ready"));
}
const STATE_WORD = { ready: "READY", listening: "LISTENING", thinking: "THINKING", working: "WORKING", speaking: "SPEAKING", waiting: "NEEDS YOU", error: "PROBLEM" };
function homeLine(k, t) {
  const box = $("hlines");
  const p = document.createElement("p");
  if (k === "user") { p.className = "me"; p.innerHTML = "<b>Tum:</b> " + esc(t); }
  else { p.className = k === "error" ? "err" : (k === "system" || k === "action" ? "sys" : ""); p.innerHTML = linkify(t); }
  box.appendChild(p);
  while (box.children.length > 60) box.removeChild(box.firstChild);
  box.scrollTop = box.scrollHeight;
}
function bar(id, pct, label) { $(id).style.width = Math.max(0, Math.min(100, pct || 0)) + "%"; $(id + "n").textContent = label; }
function setHome(h) {
  if (h.lines) { $("hlines").innerHTML = ""; for (const [k, t] of h.lines) homeLine(k, t); }
  if (h.mode !== undefined) {
    setMood(h.mode);
    $("hstate").textContent = h.state || STATE_WORD[h.mode] || "READY";
    buddyMood(HB, MOODS[h.mode] || "idle"); buddyMood(HB2, MOODS[h.mode] || "idle");
  }
  if (h.brand) $("hmode").textContent = h.brand;
  if (h.weather !== undefined) $("hwx").textContent = h.weather || "";
  const s = h.sys;
  if (s) {
    bar("hcpu", s.cpu, s.cpu == null ? "–" : Math.round(s.cpu) + "%");
    bar("hram", s.ram_pct, s.ram_text || "–");
    bar("hdisk", s.disk_pct, s.disk_pct == null ? "–" : Math.round(s.disk_pct) + "%");
    $("hring").style.setProperty("--p", s.bat == null ? 0 : s.bat);
    $("hbat").textContent = s.bat == null ? "AC" : Math.round(s.bat) + "%";
    $("hbattx").innerHTML = s.bat == null ? "mains power" : ("battery<br>" + (s.charging ? "charging" : "on battery"));
  }
  if (h.kv) $("hkv").innerHTML = h.kv.map(([k, v]) => `<div class="kv"><span>${esc(k)}</span><b title="${esc(v)}">${esc(v)}</b></div>`).join("");
}
function homeClock() {
  const d = new Date();
  $("hclock").textContent = d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  $("hdate").textContent = d.toLocaleDateString([], { weekday: "short", day: "numeric", month: "short" }).toUpperCase();
}
function setOrb(o) {
  setMood(o.mode);
  buddyMood(OB, MOODS[o.mode] || "idle");
  $("ostate").textContent = o.state || STATE_WORD[o.mode] || "FRIDAY";
  $("otext").textContent = o.text || "";
  $("orb").classList.toggle("talk", !!o.text);
}
if (VIEW === "home") {
  HB = makeBuddy($("hcore"), true); buddyBlink(HB); buddyMood(HB, "idle");
  HB2 = makeBuddy($("hcmdorb"), true);
  homeClock(); setInterval(homeClock, 10000);
  $("hset").onclick = () => send({ a: "settings" });
  $("hmin").onclick = () => send({ a: "minimize" });
  $("hclose").onclick = () => send({ a: "close" });
  $("hstop").onclick = () => send({ a: "stop" });
  $("hin").addEventListener("keydown", (e) => {
    if (e.key === "Enter" && $("hin").value.trim()) { send({ a: "submit", text: $("hin").value.trim() }); $("hin").value = ""; }
  });
  document.addEventListener("visibilitychange", () => document.body.classList.toggle("paused", document.hidden));
}
if (VIEW === "orb") {
  OB = makeBuddy($("ocore"), true); buddyBlink(OB); buddyMood(OB, "idle");
  $("odrag").addEventListener("dblclick", () => send({ a: "open_home" }));
}
send({ a: "ready", view: VIEW });
