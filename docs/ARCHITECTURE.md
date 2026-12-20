# WindowsAgent: architecture and safety design

Version 0.1, 12 Dec 2026. Personal Windows desktop agent, the laptop sibling of PhoneAgent
(`dev129/PhoneAgent`). You type a task (or dictate it with Win+H), it opens apps, reads the
window, clicks and types until the task is done, and hands control back to you for logins,
passwords, OTPs and payments.

## 1. Goals and non-goals

| | |
|---|---|
| **Goal** | Do multi-step laptop tasks from one chat message ("Chrome mein IRCTC kholo aur 20 Dec ka JP-UDZ train list dikhao", "Notepad mein aaj ki to-do list likh do"). |
| **Goal** | Secrets never leave the laptop: password fields, OTP/PIN/card/bank fields, banking and payment pages are never sent to the model. |
| **Goal** | You stay in charge of anything final: pay, send, book, delete, post need your Allow. |
| **Goal** | No install step: unzip and double-click. Keys stay on your machine (Windows DPAPI). |
| **Non-goal (v0.1)** | Background schedules, wake word, multi-monitor awareness beyond the target window. |
| **Non-goal (ever)** | Typing your passwords, OTPs or card details for you. |

## 2. Stack choice

| Option | Verdict |
|---|---|
| C# / .NET + System.Windows.Automation | Best native fit, but the .NET SDK download host is blocked in the build container, so no exe could be produced here. |
| **Python 3.13 + raw UI Automation via `comtypes` + wxPython UI** | **Chosen.** Every dependency ships as a Windows wheel, so a complete portable bundle (CPython from nuget.org + wheels) is assembled here without a Windows machine. Same loop/safety design as PhoneAgent, easy to read and change. |
| PyInstaller exe | Needs Windows to build. Not used; the repo instead has a GitHub Actions workflow (`windows-latest`) that runs the tests and a real Notepad smoke test on Windows on every push. |

UI Automation (UIA) is Windows' accessibility API, the direct counterpart of Android's
AccessibilityService: it exposes every window as a tree of controls (name, type, value,
rectangle, `IsPassword`, patterns such as Invoke / Value / Toggle). Chrome, Edge, Firefox,
Office, File Explorer, WinUI/UWP and most Win32 apps expose it.

## 3. System layers

```
┌───────────────────────────────────────────────────────────────┐
│ L4  UI           gui.py (wx): chat window, status pill,        │
│                  Continue / Screen is safe / Allow / Deny,     │
│                  global hotkeys, Settings                      │
├───────────────────────────────────────────────────────────────┤
│ L3  Agent loop   agent.py ──► llm.py (Claude SDK | Gemini REST)│
│                  gate.py (hand-off, confirm, ask_user)         │
├───────────────────────────────────────────────────────────────┤
│ L2  Safety gate  safety.py: classify window, redact secrets,   │
│                  refuse typing into secret fields, Allow/Deny  │
│                  for final actions, banking-site block         │
├───────────────────────────────────────────────────────────────┤
│ L1  Device I/O   uia.py (read tree, Invoke/Value/Toggle),      │
│                  winapi.py (SendInput mouse/keyboard, windows),│
│                  apps.py (Start-menu apps), capture.py (shots) │
└───────────────────────────────────────────────────────────────┘
```

Same rule as PhoneAgent: **everything going up from L1 to L3 passes L2, and every action going
down from L3 to L1 passes L2.** Safety does not depend on the model obeying its prompt.

### L1. Device I/O

- **Target window**: the foreground window, or, while the agent's own window has focus, the last
  window you used before it. The agent's own windows are never read and are excluded from screen
  capture (`SetWindowDisplayAffinity(WDA_EXCLUDEFROMCAPTURE)`).
- **Reading**: one cross-process call per step. `FindAllBuildCache(TreeScope_Subtree,
  ControlView AND NOT IsOffscreen)` with a cache request for name, control type, value,
  rectangle, `IsPassword`, enabled/focus flags and pattern availability. Flattened into numbered
  lines, capped at 350 elements:
  `[12] Button "Add to cart" (540,420)`  `[13] Edit "Search" value="laptop" focused`
- **Coordinates** shown to the model are *view coordinates*: window-relative pixels scaled to the
  screenshot size (long edge at most 1280). Element centres and `click_xy` use the same space, so
  the model never converts between screenshot pixels and screen pixels; the code maps back.
- **Browsers** (Chrome, Edge, Brave, Firefox, Opera, Vivaldi): the address bar value is read from
  the tree, so the gate knows the site.
- **Actions**: real mouse/keyboard through `SendInput` (Unicode typing, so Hindi works), plus UIA
  patterns as fallback when the target point is covered or off-screen (Invoke, Toggle,
  SelectionItem, ExpandCollapse). Pattern calls run in a helper thread with a 4 s timeout,
  because Invoke can block while a modal dialog is open.
- **Apps**: `Get-StartApps` (PowerShell) lists every Start-menu app with its AppID (desktop and
  Store apps); `open_app` launches `shell:AppsFolder\<AppID>`. Fuzzy name match.
- **Settle**: after each action, waits until two tree reads 300 ms apart look the same (max 4 s).
- **Screenshots**: optional, off by default (Settings). Window region only, JPEG, never taken on a
  sensitive window.

### L2. Safety gate (enforced in code, `safety.py`)

| Check | What happens |
|---|---|
| `IsPassword` element anywhere in the window | Value hidden, window **HARD** (no override). |
| OTP / PIN / CVV / card / UPI / Aadhaar / PAN / account-number field (by name, AutomationId, help text) | Value hidden, window **HARD**. |
| Secret-looking text anywhere (13-19 digit card-like numbers, 12-digit Aadhaar-like, 4-8 digit codes near "OTP/code/PIN") | Masked before it leaves the machine. |
| Password managers and credential prompts (KeePass, KeePassXC, 1Password, Bitwarden, Credential UI, Windows Security prompts) and the agent itself | **HARD**. Nothing sent. |
| Browser on a banking / payment / wallet site (bank domains, Razorpay, PayU, Paytm, PhonePe, CCAvenue, BillDesk, Cashfree, PayPal, Stripe checkout, IRCTC iPay, any host part with "bank", "netbanking", "upi", "wallet", "pay…") | **HARD**. `open_url` refuses these, too. |
| Payment / login wording ("Enter UPI PIN", "CVV", "Pay ₹", "Choose payment method", "Sign in", …) | **SOFT**: hand-off; you may press **Screen is safe** (secret fields stay hidden). |
| Model tries to type into a secret field (or the focused field is one) | Refused in code; model gets an error. |
| Click / Enter on a final-action control (Pay, Place order, Book, Send, Delete, Post, Submit, Confirm, Transfer, Buy, Subscribe, Uninstall, …), or Enter in a message box | Paused for **Allow / Deny** in the chat window. 5 minutes without an answer = Deny. |
| Mouse moved to the top-left screen corner during a task | Emergency stop (fail-safe). |
| Hotkey **Ctrl+Alt+Q** | Stop at any time. |

**Hand-off flow** (sensitive window):

1. The loop stops before anything about that window is sent.
2. The chat window pops up: "Your turn: payment page on razorpay.com. Finish it, then press Continue."
3. You log in / enter the OTP / pay yourself.
4. You press **Continue**. The agent re-reads. Still sensitive: keeps waiting. Not sensitive: the
   model is told only "the user completed a sensitive step (category: payment)" plus the new, safe
   window.
5. **Stop** always ends the task.

### L3. Agent loop

Identical shape to PhoneAgent: one API call per step, one desktop action per step, history
append-only (thinking blocks replayed unchanged), step cap (default 40), "same action on an
unchanged window 3 times" detector, screen text wrapped as data with the instruction that it is
never an instruction.

- **Claude**: official `anthropic` Python SDK, `client.beta.messages.create`, model
  `claude-opus-5-5`, `output_config.effort` (default `low`), strict tools, `tool_choice: auto` with
  `disable_parallel_tool_use`, cached system prompt + automatic caching, server-side refusal
  fallback (`fallbacks: "default"`, beta `server-side-fallback-2026-07-01`).
- **Gemini**: REST `generateContent` (default `gemini-3.8-flash`, free tier), same adapter as
  PhoneAgent's `GeminiClient` (Claude-shaped in and out, raw Gemini parts replayed so thought
  signatures survive, effort → `thinkingLevel`).
- **Tools**: `open_app`, `open_url`, `list_windows`, `switch_window`, `click`, `click_xy`,
  `type_text`, `press_keys`, `scroll`, `wait`, `read_screen`, `ask_user`, `handoff_to_user`,
  `finish`.

### L4. UI

- Chat window (wx): log, task box (Win+H dictation works in it), Send, Stop, status line,
  Settings. Waiting buttons appear only when needed: **Continue / Screen is safe / Stop** for a
  hand-off, **Allow / Deny** for a final action, a reply box for `ask_user`.
- While a task runs the chat window hides and a small always-on-top **status pill** (status +
  Stop) sits in a screen corner; it jumps to the other corner if a click would land on it.
- Global hotkeys: **Ctrl+Alt+Space** shows the chat window with the cursor in the task box (the
  window you were in stays the target, so "isko summarize karo" works); **Ctrl+Alt+Q** stops.
- Settings: provider (Claude / Gemini), API key per provider, model, effort, screenshots, max
  steps, extra blocked sites, start with Windows, desktop shortcut, check for updates.

## 4. Secrets and storage

- API keys: encrypted with Windows DPAPI (`CryptProtectData`, tied to your Windows login), stored
  in `%APPDATA%\WindowsAgent\keys.json`. Never logged, never in source.
- Network: only `api.anthropic.com` or `generativelanguage.googleapis.com` (and the update URL when
  you press Check for updates).
- Logs: in memory, redacted the same way as model input.

## 5. Threat model (short)

| Threat | Mitigation |
|---|---|
| Model sees your password / OTP / card | Redaction at read time + hard hand-off on those windows and sites. |
| Model pays / sends / deletes on its own | Code-level Allow/Deny on final-action clicks and Enter; payment sites are hand-offs. |
| Web page or email text tells the agent to do something | Window text is data; risky actions still hit L2. |
| Agent clicks something you did not expect | Stop button, Ctrl+Alt+Q, mouse-to-corner fail-safe, step cap. |
| API key theft from disk | DPAPI encryption bound to your Windows account. |

## 6. Known limits of v0.1

- Apps that draw everything themselves (games, some Electron/Java apps) expose little in the tree;
  turn on screenshots and the model can use `click_xy`.
- UAC prompts and the Windows lock screen run on the secure desktop: the agent cannot see or click
  them (by Windows design). They are always yours.
- An app running as administrator cannot be controlled by a normal-user agent (Windows UIPI).
- The final-action check matches labels; an unusual label could slip past it. Payment pages are
  still caught by the site/field checks.
- Tested here only on Linux with a fake device (safety gate, Gemini adapter, agent loop). Not yet
  run on real Windows.

## 7. Providers (0.2.0)

| Provider | Where it runs | Key | Notes |
|---|---|---|---|
| Gemini (default) | Google | free-tier key | `gemini-3.8-flash`, thought signatures replayed |
| Claude | Anthropic | paid key | `claude-opus-5-5`, effort low, server-side fallbacks |
| Ollama | this laptop (`127.0.0.1:11434/api/chat`) | none | default `qwen3.5:4b`; `think:false`; context 8192; history trimmed to the task, last 6 messages and the newest screen in full |

All three sit behind the same Claude-shaped interface (`llm.py`), so the safety gate (L2) and the
loop (L3) are identical for every provider. Local inference also means screen text never leaves the laptop.

## 0.3.0 "Jarvis" additions (spec: .kiro/specs/jarvis-upgrade)

```
voice.py   WakeListener (wake.ps1: System.Speech grammar, built into Windows)
           Recorder (sounddevice, 16 kHz, RMS endpointer)  -> GeminiVoice.transcribe (inline audio/wav)
           Speaker: GeminiVoice.tts (responseModalities AUDIO) -> winsound;  fallback SAPI.SpVoice
text  ->   AgentApp.submit
           ├─ instant.parse -> InstantRunner      (no AI: volume, media, brightness, lock, time, open,
           │                                       scroll, "thoda aur", layouts, remember, reminder)
           └─ AgentLoop (Gemini)                  + memory notes + up to 2 skills + language rule
                                                  + tools arrange_windows / remember / forget / set_reminder
                                                  + "aage badhu?" checkpoint (gate.confirm)
interrupt.py  InterruptWatcher: Esc twice / your mouse move -> stop (armed only while a task runs,
              paused while the agent waits for you; winapi.on_own_input marks the agent's own input)
reminders.py  ReminderStore (%APPDATA%\WindowsAgent\reminders.json) + ReminderService thread
memory.py     MemoryStore (%APPDATA%\WindowsAgent\memory.json), refuses secret-looking notes
layouts.py    plan() geometry + WindowArranger (SetWindowPos with invisible-border compensation, undo stack)
skills.py     SkillLibrary: windowsagent/skill_files/*/SKILL.md + %APPDATA%\WindowsAgent\skills\*/SKILL.md
```

Safety is unchanged and still in code: instant "open" refuses credential apps and banking hosts, memory and
reminders mask/refuse secrets, spoken and transcribed text pass `mask_secrets`, and every click/type the
model asks for still goes through `safety.py` and Allow/Deny. Network: only
generativelanguage.googleapis.com (plus the update URL).

## 0.4.0 additions (spec: .kiro/specs/jarvis-upgrade, requirements 12-15)

```
voice.py      follow_up(): after a spoken reply, one more recording (8 s start timeout), STT prompt +
              FOLLOW_UP_RULE -> "<none>" for chatter/TV/own echo. STT keeps the spoken language.
overlay.py    resolve(items, screen) -> shapes in screen px (element_id or view x/y, secrets masked)
              OverlayWindow: wx frame, WS_EX_LAYERED|TRANSPARENT|NOACTIVATE, colour key, excluded from
              capture; cleared before any input tool, after 3 min, or "drawing hatao"
layouts.py    window_action (minimize/restore/close/next_monitor), to_next_monitor (proportional rect),
              open_grid (new browser windows -> tile 2x2), FRONT_WORDS = "ye window" etc.
apps.py       default_browser_exe (registry UserChoice -> exe, Edge fallback), --new-window / -new-window
agent.py      tools window_action (close needs Allow), open_sites_grid (banking hosts refused),
              look_at_screen (one forced screenshot via observe(force_image)), draw_on_screen, clear_drawing,
              mcp_* (non-read-only needs Allow, result framed as data); system block 2 = language rule
              + speed rule + custom instructions
mcp_client.py StdioSession (newline JSON-RPC, CREATE_NO_WINDOW) / HttpSession (streamable HTTP, JSON or SSE),
              McpHub: %APPDATA%\WindowsAgent\mcp.json (Claude Desktop format), max 60 tools,
              names mcp_<server>__<tool>, schemas cleaned for Gemini, results masked + cut at 8,000 chars
updater.py    app-only update, or full portable update when latest.json "requires" libs are missing:
              download (<=200 MB, github hosts only) -> sha256 -> zip name check -> unpack to <top>.new ->
              swap .cmd (waits for the PID, move top->.old, .new->top, start; rollback on failure)
safety.py     mask_secrets also hides API keys/tokens (Google AIza…, sk-…, ghp_…, xox…, AKIA…, JWT, Bearer)
```
Releases: public repo dev129/WindowsAgent-releases holds only the zips, latest.json and a README.

## 0.5.0 additions (spec requirements 16-20)

```
live.py       LiveSession over BidiGenerateContent (wss, ?key=): setup = model gemini-4-live,
              responseModalities AUDIO, prebuilt voice, input/output transcription, proactiveAudio,
              automatic VAD (silence 600 ms), one tool run_on_laptop(request).
              Mic 16 kHz PCM chunks (100 ms) -> realtimeInput.audio; serverContent.modelTurn audio
              (24 kHz PCM) -> Player (sounddevice stream, plays while it arrives); interrupted -> flush.
              Half duplex by default (no mic upload while playing + 0.3 s). Ends after idle_s quiet,
              5 min, Stop, GoAway, or right after a turn that started a bigger task.
              run_on_laptop: instant command -> its reply; else AgentLoop starts, session ends.
              First-audio latency (end of your speech -> first sound) is logged in the chat.
wsclient.py   RFC 6455 client on the standard library (TLS, HTTPS_PROXY CONNECT, masking, fragments,
              ping/pong, close codes) so no new library is needed and app-only updates keep working.
shortcuts.py  per-user Start menu .lnk (icon, description) made/fixed at start-up; desktop shortcut.
ui_theme.py   light/dark palettes, chat bubbles as HTML for wx.html.HtmlWindow, status chip states.
updater.py    check_any(): dev129/WindowsAgent/main/dist/latest.json first, releases repo second.
mcp_client.py MCP_PRESETS (files / memory / browser), add_preset(), node_version().
```


## 0.6.0: Rovy (glass UI, tray, rename)
- **UI**: `gui_web.py` hosts `web/rovy.html` (one page, three views: `chat`, `pill`, `settings`) in wx frames
  with the Edge WebView2 backend (`wx.html2`, transparent background). Page <-> Python: `window.rovy.postMessage`
  (wx script message handler) and `RunScriptAsync("rovyRecv(json)")`. The frames expose the old ChatFrame /
  StatusPill methods, so `AgentApp` drives either UI; without WebView2 the old wx windows open.
- **Glass** (`glass.py`): `SetWindowCompositionAttribute` accent blur behind the window + rounded window region.
  Tested on Windows CI: `DwmEnableBlurBehindWindow` (DWM alpha) makes WebView2's content invisible, so it is not
  used. Off when Windows "Transparency effects" is off, on battery (if chosen) or with Fast (solid).
- **Settings form** (`webui.py`): every setting as data (`schema`) and saving (`apply`), tested without wx.
- **Tray**: `wx.adv.TaskBarIcon`; closing hides; Quit removes the icon and exits the main loop.
  Start with Windows: HKCU Run value `Rovy` with `--background` (`autostart.py`, migrates the old value).
- **Rename**: `%APPDATA%\Rovy` (copied once from `%APPDATA%\WindowsAgent`; DPAPI keys still decrypt because
  DPAPI is tied to the Windows user and the entropy string stays the same). Package name stays `windowsagent`
  so the 0.5.0 updater (which only swaps `app\windowsagent\`) can install 0.6.0.
- **Installer / winget**: `build/rovy.iss` (Inno Setup, per user, `%LOCALAPPDATA%\Programs\Rovy`, fixed AppId),
  `build/winget_manifest.py`. After a self-update the app writes its version into the installer's uninstall
  entry (`updater.sync_installed_version`), so winget and the built-in updater agree.

## 0.7.0
- **No chat panel.** `gui_web.Host` is a hidden frame that owns the hotkeys and keeps the old ChatFrame
  methods; `AgentApp.on_message` sends agent answers to the pill / type bar, system notes to a Settings toast,
  and every request + result to `history.HistoryStore` (`%APPDATA%\Rovy\history.json`, masked).
- **Type bar:** `PillFrame.open_bar()` (Alt+Space via RegisterHotKey on the Host; Ctrl+Alt+Space too). Same
  WebView page (`?view=pill`), body class `bar` shows the input; Enter -> `submit`, Esc -> `hide_bar`.
- **Edge glow:** `edgeglow.EdgeGlow`, four topmost WS_EX_LAYERED|TRANSPARENT|NOACTIVATE windows fed by
  UpdateLayeredWindow with premultiplied BGRA strips made once with Pillow; only the overall alpha pulses.
  State follows the pill: listening / active / waiting (amber) / off.
- **System access:** `sysaccess.Elevated` writes a throw-away script under `%APPDATA%\Rovy\elevated\job-*`
  and starts `powershell.exe` with ShellExecuteEx verb `runas` (Windows' UAC prompt), waits, reads the output
  file, deletes the job folder. Deletes use Microsoft.VisualBasic FileSystem ... SendToRecycleBin. The agent
  asks with `gate.confirm(kind="admin")` first (click or typed only, not voice); `plan_delete` and
  `blocked_reason` refuse system places and security-weakening commands before anything is shown.

## 0.7.2
- `diagnose.py` (pure, tested on Linux): `install_crash_logging` (faulthandler → `crash-native.log`, sys/threading excepthooks → `errors.log`), `mark_running`/`mark_task`/`mark_clean_exit` (`running.flag`: a start that finds it says the last run ended suddenly, with the task it was doing), `Env` + `run()` checks + `report()` text. Every log line and detail goes through `mask()`; the Gemini key is only sent in the `x-goog-api-key` header of a 16-token probe.
- `AgentLoop.last_reason` keeps why a task stopped; `webui.end_text` shows it in the bar and History instead of a bare "Ruk gaya".
- `InterruptWatcher`: a mouse move counts only after the agent's own input in that task (Esc twice always counts).
- Settings section "Diagnostics" (field kind `report`), tray "Diagnose", and the phrases in `diagnose.is_diagnose_ask`.
