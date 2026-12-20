# Requirements Document

## Introduction
Devansh wants one final AI agent for his Windows laptop (Intel i5, treat as no GPU) that he can talk to in
Hinglish and that does the work on the PC. It upgrades WindowsAgent 0.2.1 with the best ideas from OpenJarvis,
OpenUltron (the free OpenAI Skydive alternative) and Jiwa. The brain is Gemini (online only, key from Google AI
Studio, pasted by him into Settings). Everything that runs locally must be light enough for a CPU-only laptop.

## Boundary Context
- **In scope**: wake word, Hinglish voice in/out, instant commands, window layouts, user-interrupt stops, step
  checkpoint, memory, reminders, skill files, Gemini Helium default model, Hinglish replies.
- **Out of scope**: offline/local models (he said online only), Gmail/Telegram connectors, voice ID,
  3D HUD/orb, reverse engineering (rea), anything that types passwords, OTPs, PINs or card data.
- **Adjacent expectations**: existing safety gate (hand-off on login/payment/bank, Allow/Deny on final actions)
  stays in force for every new path, including instant commands and voice.

## Requirements

### Requirement 1: Wake word
**Objective:** As Devansh, I want to say "Hey Jarvis" and then speak, so that I can use the agent hands-free.

#### Acceptance Criteria
1. Where voice is turned on, the agent shall listen for the wake phrases (default "hey jarvis", "ok jarvis") with
   Windows' built-in speech recognizer, without downloading any model.
2. When a wake phrase is heard, the agent shall play a short chime and record the next utterance.
3. When the wake phrase is followed directly by a known short command, the agent shall start that command without
   a second recording.
4. If the built-in recognizer is not available, then the agent shall say so once in the chat and keep the
   push-to-talk hotkey (Ctrl+Alt+J) working.
5. While a task is running or a voice turn is in progress, the agent shall ignore new wake phrases except "stop".

### Requirement 2: Hinglish voice in and out
**Objective:** As Devansh, I want to speak Hinglish and hear short Hinglish replies, so that it feels like talking to a friend.

#### Acceptance Criteria
1. When an utterance is recorded, the agent shall stop recording after about 0.8 s of silence or 12 s at most.
2. When an utterance is recorded, the agent shall send it to Gemini for a verbatim transcript in Latin-script
   Hinglish and show the transcript in the chat as the user's message.
3. When a task finishes or the agent asks a question, the agent shall speak the reply with Gemini TTS.
4. If Gemini TTS fails, then the agent shall speak with the built-in Windows voice instead.
5. The agent shall mask secret-looking text (card-like, OTP-like numbers) before speaking it.
6. Where voice replies are turned off, the agent shall only write replies in the chat.

### Requirement 3: Instant commands
**Objective:** As Devansh, I want common commands to run instantly without an AI call, so that they are fast and free.

#### Acceptance Criteria
1. When the request matches an instant command (volume up/down/set/mute, play/pause, next/previous track,
   brightness set, lock PC, time/date, open an app, scroll up/down, "thoda aur"), the agent shall do it without
   calling Gemini and reply in one short sentence.
2. When the request has more than one part or does not match exactly, the agent shall send it to the Gemini loop.
3. If an instant "open app" names a password manager or credential app, then the agent shall refuse like the loop does.
4. When "thoda aur" follows a scroll, the agent shall repeat the last scroll direction.

### Requirement 4: Window layouts
**Objective:** As Devansh, I want to say "Chrome aur Notepad side by side", so that windows arrange themselves.

#### Acceptance Criteria
1. When asked to put two named apps side by side, the agent shall place them in the left and right halves of the
   work area of the monitor of the first window.
2. When asked to tile three or four windows, the agent shall place them in a 3-column or 2x2 grid.
3. When asked to swap sides, the agent shall exchange the last left/right pair.
4. When asked to undo the layout, the agent shall restore the previous positions of the windows it moved.
5. The model shall have an `arrange_windows` tool with the same layouts.
6. If a named app has no open window, then the agent shall say which one is missing and move nothing.

### Requirement 5: Stop and checkpoint
**Objective:** As Devansh, I want to stop the agent instantly and be asked before long runs continue, so that I stay in control.

#### Acceptance Criteria
1. When Esc is pressed twice within one second during a task, the agent shall stop.
2. When the user moves the mouse more than 40 px away from where the agent last put it, during a task, the agent shall stop.
3. The agent's own Esc presses and mouse moves shall not trigger these stops.
4. When a task reaches the checkpoint step count (default 15), the agent shall ask "aage badhu?" and continue
   only on a yes; the existing step limit stays the hard cap.
5. Ctrl+Alt+Q and the top-left-corner fail-safe shall keep working.

### Requirement 6: Memory
**Objective:** As Devansh, I want to say "yaad rakhna ..." so that the agent remembers my preferences across tasks.

#### Acceptance Criteria
1. When asked to remember something, the agent shall store it as a note on this laptop (`%APPDATA%\WindowsAgent\memory.json`).
2. If the note looks like a password, OTP, PIN, card, CVV, UPI PIN or bank number, then the agent shall refuse to store it.
3. When a task starts, the agent shall give the model the saved notes (at most 30, newest first) as the user's own notes.
4. When asked to forget a note, the agent shall delete matching notes.
5. The agent shall keep the last 20 requests (masked) so that "phir se wahi karo" can refer to them.

### Requirement 7: Reminders
**Objective:** As Devansh, I want "7 baje yaad dila dena ..." so that I get reminded on time.

#### Acceptance Criteria
1. When asked for a reminder with a clear time ("7 baje", "7:30 pm", "10 minute baad", "in 2 hours", "kal 9 baje"),
   the agent shall save it and confirm the exact time.
2. When a reminder is due and the app is running, the agent shall show it in the chat, show a Windows notification
   and speak it.
3. If the time is unclear, then the agent shall ask instead of guessing.
4. The agent shall keep reminders across restarts and fire ones missed while closed (within 12 hours) at the next start.

### Requirement 8: Skills
**Objective:** As Devansh, I want recipe files that teach the agent how to do my repeated tasks, so that it does them better.

#### Acceptance Criteria
1. The agent shall load skills from built-in files and from `%APPDATA%\WindowsAgent\skills\<name>\SKILL.md`
   (agentskills.io-style front matter: name, description).
2. When a task starts, the agent shall add at most 2 skills whose name/description words match the task.
3. Skill text shall never override the safety gate (enforced in code, not by prompt).

### Requirement 9: Brain and language
**Objective:** As Devansh, I want a fast, free Gemini model and Hinglish replies.

#### Acceptance Criteria
1. The default Gemini model shall be `gemini-helium` (free tier), with `gemini-3.8-flash` still selectable.
2. Where the reply language is Hinglish (default), the agent shall write finish summaries and questions in short
   Latin-script Hinglish.
3. The agent shall not need a GPU or any local model to run.

### Requirement 10: Google Calendar (added 19 Dec after his claude.ai chat: "gogle calendar se connect hona schedule karna sab kuch woh imortant hai")
**Objective:** As Devansh, I want the agent to read and change my Google Calendar, so that it can schedule for me.

#### Acceptance Criteria
1. The agent shall connect with OAuth (installed-app loopback + PKCE, scope calendar.events) in the user's own browser; it shall never handle the Google password.
2. The agent shall store the refresh token encrypted with DPAPI and drop it if Google says it is no longer valid.
3. When asked, the agent shall list events for a day or range (instant "aaj ka schedule", tool calendar_events).
4. Before any create, move or delete, the agent shall show the event and any clash and wait for Allow.
5. The agent shall create events without guests and with sendUpdates=none.

### Requirement 11: Target hardware and more instant commands
1. The agent shall stay light on an i5-6300U with 8 GB RAM: no local models, no web HUD, slow idle polling.
2. Instant commands shall also cover calendar read/create, Google/YouTube search, browser keys (new tab, close/reopen tab, refresh, back), screenshot, show desktop, Task Manager, Windows Settings pages, battery and timers.

### Requirement 12: Features from the two Skydive demo videos (added 19 Dec, his ask: "videos ka properly analyse karo … features nikalo isse ham apni app mein integrate karein")
1. After a spoken reply the agent shall listen once more for a set time (default 8 s, 0 = off) without the wake word.
2. In that follow-up window the agent shall ignore speech not meant for it (people talking, TV, its own voice).
3. Speech in any language shall be transcribed in that language; with reply language "auto" the agent answers in it.
4. The agent shall draw boxes, labels, arrows, circles, ticks and notes over the screen in a click-through, capture-excluded window, and remove them before it acts, after 3 minutes, or on request.
5. On request the agent shall send one screenshot of the target window (never a sensitive one) to the model.
6. The agent shall open 2-4 sites in their own browser windows and tile them; move a window to the next display; minimize, restore and close a window (close by the AI needs Allow); zoom text; save and open a window screenshot.
7. Settings shall offer speed mode (fast/default) and custom instructions that are added to every task.
8. Not built, with reason told to him: webcam games (~40 MB library, not productivity), image generation (no free tier: paid, about $0.0336 per image), live video/game play at hundreds of actions per minute (free tier + 1-3 s per step).

### Requirement 13: Automatic updates without reinstalling (his ask: "baar baar naya wala install nahi karna pade")
1. The app shall check a public releases-only repo at start and every 6 hours and install when the agent is idle.
2. When the new version needs libraries this install lacks, the app shall download the full portable zip, verify its SHA-256 and zip contents, unpack beside the current folder, swap after exit and restart, and roll back to the old folder if the swap fails.
3. The releases repo shall hold only zips, latest.json and a README: no source code, no keys.

### Requirement 14: MCP client (his ask: "why don't we use MCP")
1. The user shall add MCP servers in %APPDATA%\WindowsAgent\mcp.json (Claude Desktop format), stdio or HTTP.
2. The agent shall offer the servers' tools to the model (max 60), and ask for Allow before every call to a tool the server does not mark read-only.
3. Tool results shall be masked for secrets, cut to 8,000 characters and framed as data, not instructions.
4. A server that fails to start shall be reported and shall not stop the others or the app.

### Requirement 15: Secrets in tool output
1. Text from MCP results, screen text and memory shall have API-key and token shapes masked.

### Requirement 16: Speech-to-speech voice (his ask 19 Dec: "speech to speech ko implement karo … takki latency kam ho")
1. Voice shall stream mic audio to a Gemini Live model and play its spoken answer while it arrives.
2. Default model shall be one available on the free tier without a small daily cap (gemini-4-live; gemini-live-1 has 20 RPD free).
3. Laptop actions shall go through one tool that runs instant commands or starts the normal agent; the Live model never sees the screen.
4. If Live can't start, the classic pipeline shall be used and the reason shown; the API key never appears in messages.
5. Latency of both pipelines shall be logged in the chat so they can be compared on his laptop.

### Requirement 17: Updates from the public repo (he made dev129/WindowsAgent public)
1. The updater shall try dev129/WindowsAgent/main/dist/latest.json first and the releases repo second.

### Requirement 18: Windows search
1. The app shall add a per-user Start menu shortcut with an icon on start (no admin), and fix it if the folder moved.

### Requirement 19: MCP made easy (Node.js is installed)
1. Settings shall add Files (folder picker), Memory and Browser servers in one click and check Node.js.

### Requirement 20: UI
1. The chat shall show bubbles, a status chip (ready/listening/thinking/speaking/working/waiting), quick buttons and light/dark themes.

### Requirement 21: Skydive-style glass UI (his ask, 19 Dec; mockups approved: "Green light for all")
1. A floating pill at the top center shall show listening (waveform + live transcript), working (last steps), speaking and waiting (Allow / your-turn card) with Stop.
2. The chat panel and settings shall be glass (transparent + blur) with a Fast (solid) style, auto-solid on battery (optional) and when Windows transparency is off.
3. Every feature, safety gate and hotkey of 0.5.0 shall keep working; without WebView2 the old windows open.

### Requirement 22: Rovy (his ask)
1. The app shall be called Rovy everywhere he sees it; keys, settings and data move from %APPDATA%\WindowsAgent without loss; the wake word default becomes "hey rovy".
2. Closing the window keeps Rovy in the tray; the tray menu has Open, Talk, Pause wake word, Settings, update status, Check updates, Start with Windows (off by default), Quit.
3. The 0.5.0 app on his laptop shall reach 0.6.0 by its own updater (tested on Windows CI).

### Requirement 23: winget (his ask: "winget upgrade --all")
1. A per-user installer with a fixed product code and winget manifests shall be prepared and validated; the public submission waits for his yes.
2. The built-in updater shall keep the installed version that winget sees in sync.

## 0.7.0 (his asks, 20 Dec 2026 ~9:07-9:15 AM IST)
His words: "version number bhi add kar dena ... small thin overlaying layers jaisa google assistant mein ... type to search ka option ho jo alt space se ... desktop app ka dialog box settings panel hoga, uske pass system access hoga"; answers: "I want thinstrip covering the screen edges, power toys hai nahi mere pass, and sirf type bar chahiye mujhe, voice assistant on 'hi rovy' hee activate hoga"; "Main window is only settings, haan system access rahega with admin permission, file ko delete karna, powershell ya cmd mein command execute karna, ya koi bhi aisa kaam hai jo system core affect karega would require admin access, we need to keep human in the loop for it".

### Requirement 24: Version
1. The version shall show in the Settings window header and the tray tooltip, with update status.

### Requirement 25: Edge glow
1. While Rovy listens, thinks, speaks or works, a thin glowing strip shall run along all four screen edges; it never takes clicks and is hidden from screenshots Rovy sends to the AI. It turns off in Fast (solid) style if he chooses.

### Requirement 26: Alt+Space type bar
1. Alt+Space (replacing Windows' window menu) shall open a type-only bar at the top center; Enter sends the text to Rovy; Esc closes it. No mic in the bar.
2. Rovy's answer and the running steps shall show under the bar (there is no chat panel any more); the last answers stay in a History page in Settings.
3. Voice starts only from the wake word ("hi rovy" and "hey rovy").

### Requirement 27: Settings is the main window
1. Opening Rovy (Start menu, tray click) shall open the Settings window; the chat panel is removed.

### Requirement 28: System access, human in the loop
1. Rovy may read files, list folders and open apps without asking.
2. Deleting files, running PowerShell or cmd commands, and anything that changes the system (installs, services, registry, Windows settings) shall first show an Allow card with the exact command or path; after his Allow, the action runs elevated through Windows' own admin (UAC) prompt, which he approves himself. Deny or no answer = nothing runs.
3. Deleted files go to the Recycle Bin. Logins, passwords, OTPs and payments stay his as before.
