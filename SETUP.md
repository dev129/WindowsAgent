# Rovy 0.7.0 — setup (5 minutes)

Rovy is the new name of WindowsAgent. Talk or type in Hinglish; it opens apps, reads the window, clicks
and types for you, arranges windows, sets reminders and remembers what you tell it. Runs on a normal i5
laptop with no GPU: the thinking, speech-to-text and voice happen in Google's Gemini (online). Logins,
passwords, OTPs and payments stay yours.

## Already have WindowsAgent 0.5.0? Nothing to do
0.5.0 updates itself to Rovy (start-up check, then every 6 hours, only when it's idle). Your key,
settings, memory, reminders, skills, MCP servers and Calendar sign-in are copied from
`%APPDATA%\WindowsAgent` to `%APPDATA%\Rovy` on first start (the old folder stays as a backup).
The wake word becomes "hey rovy" unless you had changed it. The Start menu entry becomes **Rovy**.

## Install (new laptop)
1. Download `Rovy-0.6.0-portable.zip` (about 48 MB) from
   https://github.com/dev129/WindowsAgent/raw/main/dist/Rovy-0.6.0-portable.zip
2. Right-click the zip > **Properties** > tick **Unblock** (if shown) > OK.
3. Right-click > **Extract All…** into `Documents` (not Program Files).
4. Open `Documents\Rovy` and double-click **Start Rovy.cmd**.
   If SmartScreen says "Windows protected your PC": **More info > Run anyway**.
5. On first start it adds itself to the **Start menu**: press **Win**, type **Rovy**, Enter.

## Runs in the background (tray)
Closing the panel (— or Esc) keeps Rovy running in the tray (near the clock), so the wake word, reminders
and hotkeys keep working. Tray icon: click = open; right-click = Rovy kholo, Abhi baat karo, Wake word
roko/chalu, Settings, update status, Update check, **Windows ke saath start karo** (off unless you tick it;
then it starts straight in the tray), **Quit**.

## Updates (automatic)
Rovy checks https://github.com/dev129/WindowsAgent (public) at start and every 6 hours and updates itself
when it's idle, after checking the file's SHA-256. If a version needs new libraries it downloads the whole
folder (about 50 MB), swaps folders after closing and starts again; if the swap fails it starts the old one.
After an update the tray shows "Update ho gaya: Rovy x se y". Turn it off: Settings > Updates.

## Gemini key (you make it, you paste it)
1. Open https://aistudio.google.com/apikey, sign in with your Google account, **Create API key**.
2. Rovy > **Settings** (⚙) > General > provider **Gemini** > paste it in **Gemini API key** > OK.
   The key is encrypted with your Windows login and never leaves the laptop except to Google.
3. Default brain: `gemini-helium` (free tier). If it misbehaves, type `gemini-3.8-flash` in **Gemini model**.
   On the free tier Google may use what you send to improve its products; password/OTP/card fields and
   bank/payment pages are never sent.

## Voice ("Hey Rovy")
**Live voice (new in 0.5.0, default):** speech-to-speech with Gemini Live (`gemini-4-live`, free tier).
Your voice streams to Gemini while you talk, Gemini notices when you stop, and its spoken answer starts
playing while it is still being made, so there are no separate speech-to-text and voice steps. For anything
on the laptop it calls the app's instant commands or starts the normal agent (same safety checks and Allow).
It keeps listening ~8 s after answering, so you can just carry on talking. The chat shows how fast the
answer started ("Live voice: jawab 0.9 sec mein…"). If Live can't start (key, quota, model), the app
says so and uses the classic voice for 10 minutes. Settings > Voice > **Voice engine**.
- While it speaks, the mic is muted so it doesn't hear itself on laptop speakers. With headphones,
  tick **Let me interrupt it by talking**.
- Free-tier limits for `gemini-4-live` per Google's rate-limit page: 65,000 tokens/minute, no daily
  request cap listed (the newer `gemini-live-1` has only 20 sessions/day free, so it isn't the default).
- Allow / Deny answers and questions from a running task still use the classic voice ("haan" / "nahi").

1. Windows Settings > Privacy & security > **Microphone**: turn on **Let desktop apps access your microphone**.
2. Rovy > Settings > **Voice** > turn on **Wake word sunte raho** > Save.
3. Say **"Hi Rovy"** (or "Hey Rovy"), wait for the beep, then speak, e.g. *"Chrome kholo aur YouTube pe lofi chalao"*.
   From 0.7.0 voice starts only from the wake word (no mic button, no Ctrl+Alt+J). To type instead, press **Alt+Space**.
4. Replies and reminders are spoken (Gemini voice; Windows' own voice if that fails). Turn it off with
   **Speak replies…** in the same tab.

After a spoken reply it listens for about 8 more seconds without the wake word, so you can just say the
next thing ("ab isko left mein lagao"). Talk among yourselves or TV in that window is ignored (Gemini is
asked whether the speech was meant for the assistant). Settings > Voice > **Follow-up listening**
(0 = off). Any language works: speak Kannada, Tamil, Marathi, English…; set **Reply language** to
**auto** to get replies in the language you spoke.

The wake word uses Windows' built-in English speech recognizer (no download, almost no CPU). If Windows has
no English speech recognizer, Rovy says so; Alt+Space typing still works. "Hi Rovy stop" stops a task.

## Google Calendar (read + create/move/delete, each change after your "haan")
One-time setup, about 10 minutes, all in your own Google account (I can't do these steps for you):
1. Open https://console.cloud.google.com, top bar > **New project** (name: Rovy, or keep the WindowsAgent one you made).
2. **APIs & Services > Library** > search **Google Calendar API** > **Enable**.
3. **APIs & Services > OAuth consent screen** (Google Auth Platform): User type **External**, app name
   WindowsAgent, your email as support + developer contact. Under **Audience** add your own Gmail as a test user.
   Under **Data access** add the scope `.../auth/calendar.events`.
   Then **Publish app** (status "In production"). If you leave it in "Testing", Google logs you out
   every 7 days and you'd have to press Connect again.
4. **APIs & Services > Credentials > Create credentials > OAuth client ID > Desktop app** > Create >
   **Download JSON**.
5. Rovy > Settings > **Google Calendar** > **OAuth client file chuno** (the JSON) > **Connect**.
   Your browser opens Google's own sign-in page: sign in, you'll see "Google hasn't verified this app"
   (it's your own app) > **Advanced > Go to WindowsAgent** > Allow. The tab then says "connected".
6. Try: `aaj ka schedule`, `kal 3 baje standup calendar mein daal do`, or ask the agent
   "kal ke din mein 2 ghante ka free slot dhundh ke Paper B likhne ka time block kar do".

What it can do: read events, create, rename/move and delete — each change shows the time and any clash
first and waits for **Allow** (or "haan"). It never adds guests, so nobody gets an invite or email.
Bare times 1-7 in calendar commands mean PM ("kal 3 baje" = 3 PM).

## Instant commands (no AI call, under a second)
| Say / type | Does |
|---|---|
| `volume badhao`, `volume 40 kar do`, `mute karo` | volume |
| `gaana roko`, `agla gaana`, `pichla song` | media keys (Spotify, YouTube, VLC…) |
| `brightness 60 karo` | laptop screen brightness |
| `time kya hua`, `aaj ki date` | tells you |
| `Chrome kholo`, `open notepad`, `youtube kholo` | opens it |
| `neeche scroll karo`, then `thoda aur` | scrolls the window you were in |
| `Chrome aur Notepad side by side`, `tile chrome, notepad and paint`, `tile all windows` | window layouts |
| `paint ko left side mein laga do`, `chrome maximize karo`, `swap karo`, `pehle jaisa karo` | more layouts, undo |
| `7 baje yaad dila dena mummy ko call karna`, `remind me in 10 minutes to drink water` | reminder (popup + voice) |
| `yaad rakhna mujhe window seat pasand hai` | saves a note it uses in later tasks |
| `laptop lock karo` | locks the PC |
| `aaj ka schedule`, `kal ki meetings` | reads Google Calendar |
| `kal 3 baje standup calendar mein daal do`, `calendar mein kal 10 baje 1 ghante ka gym add karo` | creates the event after your Allow |
| `ECG paper google karo`, `youtube pe lofi search karo` | opens the search |
| `naya tab kholo`, `tab band karo`, `closed tab wapas lao`, `refresh karo`, `go back` | browser keys on the window you were in |
| `screenshot lo`, `desktop dikhao`, `task manager kholo` | Windows shortcuts |
| `wifi settings kholo` (bluetooth, display, sound, battery, update, mic…) | opens that Settings page |
| `battery kitni hai`, `10 minute ka timer lagao` | battery %, timer |
| `text bada karo`, `zoom out`, `zoom reset` | zoom in the window you were in |
| `maps, weather, youtube aur gmail grid mein kholo` | each site in its own browser window, 2x2 grid |
| `chrome ko dusri screen pe bhejo`, `dusri screen pe bhejo` | move a window to your other display |
| `chrome minimize karo`, `window wapas lao`, `notepad band karo` | minimize, bring back, close a window |
| `is window ka screenshot lo` | saves it in Pictures\Rovy and opens it |
| `drawing hatao` | removes what the agent drew on the screen |

Anything longer ("IRCTC pe kal ka Jaipur-Udaipur train dekho") goes to Gemini, which drives the laptop.

## Using it
| What | How |
|---|---|
| Type a task from any app | **Alt+Space** (or Ctrl+Alt+Space): type, **Enter**; **Esc** closes the bar |
| Talk | say **"Hi Rovy"** |
| Main window (Settings, History) | Start menu > Rovy, or click the tray icon |
| Stop the agent | **Esc twice**, move the mouse yourself, **Ctrl+Alt+Q**, Stop, "Hi Rovy stop", or mouse to the top-left corner |
| Long tasks | every 15 steps it asks "aage badhu?" (Settings > Voice to change, 0 = never) |
| "Do this here" | press Alt+Space while that app is open, then type the task |
| Your own recipes | `%APPDATA%\Rovy\skills\<name>\SKILL.md` (see README) |

**Your turn (hand-off):** on a login, password, OTP, PIN, card, bank or payment screen the agent stops
reading the screen, the top pill turns orange and shows **Continue**. Do that step yourself, then
press **Continue**. **Allow / Deny:** before Send, Pay, Book, Delete, Submit or Post it asks first
(by voice you can say "haan" / "nahi").

## Screen features (from the Skydive demos)
- **Draw on the screen:** "screen pe dikhao Settings mein dark mode kahan hai" — the agent draws boxes,
  labels, arrows or a checklist over the app. The drawing is see-through, your clicks pass through it,
  it's hidden from screenshots, and it disappears when the agent acts again, after 3 minutes, or on
  `drawing hatao`.
- **Look at the screen:** "is graph mein sabse zyada kya hai?" — when the element list isn't enough the
  agent takes one screenshot of that window (only that window, never a password/bank/payment one) and
  sends it to Gemini. Turn on Settings > General > screenshots if you want it on every step (slower).
- **Speed mode:** Settings > Voice > **Speed mode: fast** takes the shortest path and waits less
  between steps. **Custom instructions:** standing rules the agent always follows, e.g. "replies chhote
  rakhna, hamesha Chrome use karna".

## MCP servers (optional, extra tools)
MCP is a standard plug: servers that others already wrote become tools the agent can use. Node.js is
already on your laptop, so: Settings > **MCP** > pick one > **Add** > it starts and the chat says
"MCP ready: files (14 tools)". **Check Node.js** confirms Node works.

| Preset | What it gives | Note |
|---|---|---|
| Files | read, write, search files | only inside the folder you pick |
| Memory | a notes/knowledge graph the agent keeps | stored by the server on your laptop |
| Browser (Playwright) | its own browser it can drive | first run downloads ~150 MB; heavier |

Others: **Open mcp.json** (same format as Claude Desktop), e.g.
```json
{"mcpServers": {"files": {"command": "npx", "args": ["-y", "@modelcontextprotocol/server-filesystem", "C:\\Users\\YOU\\Documents"]}}}
```
Each local server is its own process (the files server used about 115 MB of RAM in my test), so keep
1-2 on 8 GB. A tool that the server doesn't mark read-only asks for your **Allow** every time. Tokens go
only in `mcp.json` on your laptop, never in chat.

## New in 0.7.0
- **Alt+Space type bar.** Alt+Space now opens Rovy's bar instead of Windows' small window menu (move/size/close).
  The answer and the steps show right under the bar; Esc or clicking elsewhere closes it.
- **Edge glow.** While Rovy listens, thinks or works, a thin colour strip glows round the screen. Amber = it
  needs your Allow. It never takes clicks and is hidden from the screenshots Rovy sends. Off: Settings > Look.
- **Main window = Settings,** with the version on top ("v0.7.0 · up to date ✓") and a **History** page
  with what you asked and what came back. The chat panel is gone.
- **System access, you stay in the loop.** Rovy can read folders and list files without asking. To delete
  files (they go to the Recycle Bin) or run a PowerShell/cmd command (installs, services, registry, Windows
  settings) it first shows an amber card with the exact paths or command (**Mat karo / Haan, admin se karo**),
  then Windows shows its own admin prompt, which you answer too. A spoken "haan" doesn't count for these.
  Never touched, even with your Allow: Windows and Program Files folders, Defender, firewall, the admin
  prompt (UAC), boot settings, disk format, new admin users, "download and run" commands.
  Turn it all off: Settings > System access.
- **Wake words** are now "hi rovy, hey rovy, ok rovy" (if you had changed them, yours stay) and the wake
  word is on by default.

## Look (new in 0.6.0)
- **Top pill** (top center): shows while Rovy listens (waveform + what you're saying), works (the last steps)
  or speaks, with Stop. An Allow / "tumhari baari" card appears right in it.
- **Chat panel** (right side): glass panel with bubbles, Allow card, quick buttons, mic and Send.
- **Settings**: General, Voice, Google Calendar, MCP tools, Look, Updates, About.
- Settings > **Look**: Glass or **Fast (solid)**, Auto / Dark / Light, how frosted the glass is, accent colour,
  **Battery pe Fast mode** (on battery it switches to solid). If Windows' own "Transparency effects" is off,
  Rovy stays solid by itself. If WebView2 is missing, Rovy opens the old plain windows instead.

## What it never does
- Never reads or sends password / OTP / PIN / card fields, or bank and payment sites, to the AI.
- Never types passwords, OTPs or card numbers; never saves them in memory or reminders.
- Never opens password managers or banking sites itself.
- Your API key stays on this laptop, encrypted with your Windows login.

## If something goes wrong
- Nothing happens on double-click: run `python\python.exe app\run.pyw` from that folder in a terminal
  and check `%APPDATA%\Rovy\crash.log` (and `webui-error.log` if the old plain windows opened).
- "Mic nahi khula": microphone privacy setting (above), or another app holds the mic.
- Gemini "rate limit / quota": the free tier has per-minute limits; wait a minute.
- It can't click inside an app started "as administrator": run Rovy as administrator too.

## Testing so far (honest)
On Linux here: 186 unit tests (settings form, rename + data copy, glass rules, page messages, updater).
On Windows (GitHub's Windows machine, 19 Dec 2026):
- the same tests, the Notepad smoke test, the Live endpoint check;
- the real app started in glass and solid look with screenshots of the pill, Allow card, panel and settings,
  tray icon present, Start menu entry **Rovy**;
- **the real 0.5.0 portable app updated itself to 0.6.0** (found it, checksum ok, no 50 MB download), then
  started as Rovy with the same key, settings moved to `%APPDATA%\Rovy`, wake word "hey rovy".
Not checked yet: the real blur on your screen (GitHub's Windows machine draws blur as plain grey), a real
Live conversation, speed on your laptop, wake word "hey rovy" with your voice, a second monitor.

## Something wrong? (0.7.2)
Tray icon > **Diagnose**, or type **kya dikkat hai** in the Alt+Space bar. Rovy checks the Gemini key and model, the
internet, Google Calendar, MCP tools, the microphone and wake word, and why the last task stopped. Press **Copy report**
and paste it to whoever helps you; keys and passwords are never in it. Logs are in `%APPDATA%\Rovy`
(`errors.log`, `crash-native.log`, `crash.log`, `webui-error.log`).

Checking mail needs no MCP server: Rovy opens Gmail in your browser and reads the inbox; if Google asks you to sign in,
you do that yourself and say "continue".

Rovy waking up on videos? 0.7.2 ignores "hi rovy" while sound plays from the speakers. To switch the wake word off
completely: tray icon > right-click > **"hi rovy" sunna roko**.

Rovy's window black? Settings > Look > **Safe drawing**, then restart Rovy (tray > Quit, then the Start menu).
