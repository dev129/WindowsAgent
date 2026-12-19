# WindowsAgent 0.4.0 ("Jarvis") — setup (5 minutes)

Talk or type in Hinglish; it opens apps, reads the window, clicks and types for you, arranges windows,
sets reminders and remembers what you tell it. Runs on a normal i5 laptop with no GPU: the thinking,
speech-to-text and voice happen in Google's Gemini (online). Logins, passwords, OTPs and payments stay yours.

## Install (once)
1. Download `WindowsAgent-0.4.0-portable.zip` (about 48 MB) from
   https://github.com/dev129/WindowsAgent-releases/raw/main/WindowsAgent-0.4.0-portable.zip
2. Right-click the zip > **Properties** > tick **Unblock** (if shown) > OK.
3. Right-click > **Extract All…** into `Documents` (not Program Files).
4. Open `Documents\WindowsAgent` and double-click **Start WindowsAgent.cmd**.
   If SmartScreen says "Windows protected your PC": **More info > Run anyway**.
   Coming from 0.2.x or 0.3.0? Extract 0.4.0 into a fresh folder once. Your settings and key carry over
   (they live in `%APPDATA%\WindowsAgent`).

## Updates (automatic from 0.4.0 on)
The app checks https://github.com/dev129/WindowsAgent-releases when it starts and every 6 hours.
When a new version is there and the agent is idle, it installs it by itself and restarts. If the new
version needs new Python libraries, it downloads the whole portable folder (about 50 MB), checks its
SHA-256, swaps the folders after closing and starts again; if the swap fails it starts the old version.
Settings, key, memory, reminders and mcp.json stay. Turn it off: Settings > General > auto update.
Only zips and `latest.json` are in that repo, no source code and no keys.

## Gemini key (you make it, you paste it)
1. Open https://aistudio.google.com/apikey, sign in with your Google account, **Create API key**.
2. WindowsAgent > **Settings** > provider **Gemini** > paste it in **Gemini API key** > OK.
   The key is encrypted with your Windows login and never leaves the laptop except to Google.
3. Default brain: `gemini-helium` (free tier). If it misbehaves, type `gemini-3.8-flash` in **Gemini model**.
   On the free tier Google may use what you send to improve its products; password/OTP/card fields and
   bank/payment pages are never sent.

## Voice ("Hey Jarvis")
1. Windows Settings > Privacy & security > **Microphone**: turn on **Let desktop apps access your microphone**.
2. WindowsAgent > Settings > **Voice & Jarvis** > tick **Listen for the wake word** > OK.
3. Say **"Hey Jarvis"**, wait for the beep, then speak, e.g. *"Chrome kholo aur YouTube pe lofi chalao"*.
   Or press **Ctrl+Alt+J** (or the **Mic** button) and speak — no wake word needed.
4. Replies and reminders are spoken (Gemini voice; Windows' own voice if that fails). Turn it off with
   **Speak replies…** in the same tab.

After a spoken reply it listens for about 8 more seconds without the wake word, so you can just say the
next thing ("ab isko left mein lagao"). Talk among yourselves or TV in that window is ignored (Gemini is
asked whether the speech was meant for the assistant). Settings > Voice & Jarvis > **Follow-up listening**
(0 = off). Any language works: speak Kannada, Tamil, Marathi, English…; set **Reply language** to
**auto** to get replies in the language you spoke.

The wake word uses Windows' built-in English speech recognizer (no download, almost no CPU). If Windows has
no English speech recognizer, the chat says so; Ctrl+Alt+J still works. "Hey Jarvis stop" stops a task.

## Google Calendar (read + create/move/delete, each change after your "haan")
One-time setup, about 10 minutes, all in your own Google account (I can't do these steps for you):
1. Open https://console.cloud.google.com, top bar > **New project** (name: WindowsAgent).
2. **APIs & Services > Library** > search **Google Calendar API** > **Enable**.
3. **APIs & Services > OAuth consent screen** (Google Auth Platform): User type **External**, app name
   WindowsAgent, your email as support + developer contact. Under **Audience** add your own Gmail as a test user.
   Under **Data access** add the scope `.../auth/calendar.events`.
   Then **Publish app** (status "In production"). If you leave it in "Testing", Google logs you out
   every 7 days and you'd have to press Connect again.
4. **APIs & Services > Credentials > Create credentials > OAuth client ID > Desktop app** > Create >
   **Download JSON**.
5. WindowsAgent > Settings > **Calendar** > **Choose OAuth client file** (the JSON) > **Connect Google Calendar**.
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
| `is window ka screenshot lo` | saves it in Pictures\WindowsAgent and opens it |
| `drawing hatao` | removes what the agent drew on the screen |

Anything longer ("IRCTC pe kal ka Jaipur-Udaipur train dekho") goes to Gemini, which drives the laptop.

## Using it
| What | How |
|---|---|
| Open the chat from any app | **Ctrl+Alt+Space** |
| Talk now | **Ctrl+Alt+J** or **Mic** |
| Stop the agent | **Esc twice**, move the mouse yourself, **Ctrl+Alt+Q**, Stop, "Hey Jarvis stop", or mouse to the top-left corner |
| Long tasks | every 15 steps it asks "aage badhu?" (Settings > Voice & Jarvis to change, 0 = never) |
| "Do this here" | press Ctrl+Alt+Space while that app is open, then type the task |
| Your own recipes | `%APPDATA%\WindowsAgent\skills\<name>\SKILL.md` (see README) |

**Your turn (hand-off):** on a login, password, OTP, PIN, card, bank or payment screen the agent stops
reading the screen, the top pill turns orange and the chat shows **Continue**. Do that step yourself, then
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
- **Speed mode:** Settings > Voice & Jarvis > **Speed mode: fast** takes the shortest path and waits less
  between steps. **Custom instructions:** standing rules the agent always follows, e.g. "replies chhote
  rakhna, hamesha Chrome use karna".

## MCP servers (optional, extra tools)
MCP is a standard plug: servers that others already wrote (files, GitHub, Notion, a browser, …) become
tools the agent can use. Settings > **MCP** > **Open mcp.json**. Same format as Claude Desktop:
```json
{"mcpServers": {
  "files": {"command": "npx", "args": ["-y", "@modelcontextprotocol/server-filesystem", "C:\\Users\\YOU\\Documents"]}
}}
```
- Most servers need **Node.js** (https://nodejs.org, LTS). Remote servers use `{"url": "https://…/mcp"}`.
- Each local server is a separate process: the filesystem server took about 115 MB of RAM in my test.
  On 8 GB keep it to 1-2 servers.
- A tool the server doesn't mark as read-only asks for your **Allow** every time. Results are treated as
  data, secrets in them are masked.
- If a server needs a token, put it only in `mcp.json` on your laptop, never in chat.
- After editing, press **Reload MCP servers**. The chat shows "MCP ready: files (14 tools)".

## What it never does
- Never reads or sends password / OTP / PIN / card fields, or bank and payment sites, to the AI.
- Never types passwords, OTPs or card numbers; never saves them in memory or reminders.
- Never opens password managers or banking sites itself.
- Your API key stays on this laptop, encrypted with your Windows login.

## If something goes wrong
- Nothing happens on double-click: run `python\python.exe app\run.pyw` from that folder in a terminal
  and check `%APPDATA%\WindowsAgent\crash.log`.
- "Mic nahi khula": microphone privacy setting (above), or another app holds the mic.
- Gemini "rate limit / quota": the free tier has per-minute limits; wait a minute.
- It can't click inside an app started "as administrator": run WindowsAgent as administrator too.

## Testing so far (honest)
On Linux here: 156 unit tests (instant commands, layouts, multi-monitor maths, site grid, drawing layout,
memory, reminders, skills, Google Calendar with a fake Google, voice request handling, follow-up chatter
rule, speed mode, MCP with a real stdio server process, self-update download/checksum/unpack, agent loop,
safety gate). MCP was also run against the real `@modelcontextprotocol/server-filesystem` via npx: 14 tools,
read and list worked, a file outside the allowed folder was refused.
On Windows (GitHub's Windows machine, no mic or speaker there): the same tests, Notepad typed and read back,
window left + undo, minimize/restore, the drawing window's click-through, the folder-swap update script,
and opening two sites in a grid.
Not run yet: your microphone, the wake word with your voice, speakers, a second monitor, live Gemini calls
with your key, Google Calendar sign-in. If something breaks, send me what the chat or crash.log says.
