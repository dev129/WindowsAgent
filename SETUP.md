# WindowsAgent 0.3.0 ("Jarvis") — setup (5 minutes)

Talk or type in Hinglish; it opens apps, reads the window, clicks and types for you, arranges windows,
sets reminders and remembers what you tell it. Runs on a normal i5 laptop with no GPU: the thinking,
speech-to-text and voice happen in Google's Gemini (online). Logins, passwords, OTPs and payments stay yours.

## Install
1. Download `WindowsAgent-0.3.0-portable.zip` (48 MB) from
   https://github.com/dev129/WindowsAgent/raw/main/dist/WindowsAgent-0.3.0-portable.zip
2. Right-click the zip > **Properties** > tick **Unblock** (if shown) > OK.
3. Right-click > **Extract All…** into `Documents` (not Program Files).
4. Open `Documents\WindowsAgent` and double-click **Start WindowsAgent.cmd**.
   If SmartScreen says "Windows protected your PC": **More info > Run anyway**.
   Coming from 0.2.x? Extract 0.3.0 into a fresh folder: the voice needs a new library that the
   in-app updater can't add. Your settings and key carry over (they live in `%APPDATA%\WindowsAgent`).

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
112 unit tests run on Linux (instant commands, layouts, memory, reminders, skills, Google Calendar OAuth and
API calls with a fake Google, voice request/response handling, Esc/mouse stop, agent loop, safety gate).
Measured here (Linux, without the window toolkit): the background parts idle at ~0.02% of one CPU core and
~26 MB; instant commands parse in ~0.02 ms. The wake-word listener is a separate PowerShell process
(not measured; expect tens of MB), and it only runs when you turn the wake word on. Windows-only parts (wake word, microphone, speaker,
moving windows, media keys) and live Gemini calls with your key have **not** been run yet; the Windows
GitHub check runs after the code is pushed. If something breaks, send me what the chat or crash.log says.
