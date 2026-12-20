# Rovy 0.8.0 (formerly WindowsAgent)

A Hinglish voice assistant **and** a Pilot that drives your Windows laptop, in one app.
Say "Hi Rovy" (or press Alt+Space and type), and it does the work: opens apps, reads the window through
Windows UI Automation, clicks and types, arranges windows, sets reminders and remembers your preferences.
Brain: Google Gemini with your own AI Studio key (free tier works). Nothing heavy runs locally, so a
CPU-only i5 laptop is enough. Logins, passwords, OTPs and payments are always yours.

Setup and usage: **[SETUP.md](SETUP.md)**. Design: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).
Spec (cc-sdd): [.kiro/specs/jarvis-upgrade](.kiro/specs/jarvis-upgrade).

## What's in it
| Feature | Idea from | How it runs |
|---|---|---|
| Alt+Space type bar (0.7.0): type-only bar at the top, answer and steps under it; Settings is the main window, with History; chat panel removed | his ask, Google Assistant / launcher style | WebView2 pill + RegisterHotKey |
| Edge glow (0.7.0): thin glowing strip round the screen while Rovy works, amber while it waits for your Allow | Google Assistant | 4 click-through layered windows, per-pixel alpha |
| System access (0.7.0): read folders freely; delete files (Recycle Bin) and run PowerShell/cmd only after your Allow **and** Windows' own admin prompt; system folders and security-weakening commands refused | his ask: human in the loop | ShellExecuteEx "runas" (UAC) |
| Diagnose (0.7.2): tray > Diagnose or "kya dikkat hai" checks key, model, quota, internet, Calendar, MCP, mic and why the last task stopped; Copy report (keys masked). Crashes are written to `%APPDATA%\Rovy` | his ask | faulthandler + excepthooks |
| Flow-style bar (0.8.0): Alt+Space, type: apps, settings and files as you type ("vsc" = VS Code), Enter opens, Tab asks Rovy, `=` calculator, `g`/`yt` web, `f` files, `>` command (Allow + admin) | Flow Launcher (MIT), re-written in Python | Start menu + Windows Search index |
| Glass UI (0.6.0): top pill with waveform / steps / Allow card, glass chat panel, glass settings; Fast (solid) look and auto-solid on battery | Skydive look | Edge WebView2 in wx frames + Windows blur |
| Runs in the tray (0.6.0): close = keep running, Quit in tray, optional start with Windows | his ask | wx TaskBarIcon |
| Renamed to Rovy (0.6.0): data copied from %APPDATA%\WindowsAgent, wake word "hey rovy" | his ask | local |
| Installer + winget manifests (0.6.0, not submitted yet) | his ask | Inno Setup, per-user |
| Pilot: reads controls by name, clicks/types, one checked action per step | OpenUltron Pilot (free Skydive alternative), WindowsAgent 0.2 | Gemini + UI Automation |
| Stop by Esc twice or by moving the mouse; "aage badhu?" every 15 steps | OpenUltron | local |
| "Hey Rovy" wake word | Jiwa (Windows System.Speech grammar) | local, built into Windows, ~0 CPU |
| Hinglish speech-to-text, spoken replies | Jiwa, OpenUltron | Gemini (TTS fallback: Windows voice) |
| Instant commands with no AI call (volume, media, brightness, lock, time, open app, scroll, "thoda aur") | OpenUltron | local |
| Window layouts: side by side, tile 3-4, left/right, maximize, swap, undo | Jiwa | local (Win32) |
| Memory ("yaad rakhna…") and recent requests | OpenJarvis, Jiwa | local JSON |
| Reminders ("7 baje yaad dila dena…") with popup + voice | OpenUltron, OpenJarvis | local |
| Google Calendar: read, create, move, delete (Allow first, clash warning, no guests) | your ask; OpenUltron only reads / opens a prefilled page | Calendar API, OAuth PKCE, scope calendar.events |
| Skills: SKILL.md recipe files (built-in + your own) | OpenJarvis (agentskills.io format) | prompt text |
| Safety gate: secret fields/bank/payment pages never sent, final actions need Allow | WindowsAgent | code, not prompt |
| Follow-up listening (no wake word for 8 s), any language, ignores chatter | OpenAI Skydive demos | Gemini |
| Draw on the screen (boxes, labels, arrows, checklist), click-through | Skydive demos | local (layered window) |
| Look at the screen on demand (one screenshot of that window) | Skydive demos | Gemini vision |
| Sites in a 2x2 browser-window grid, other display, minimize/restore/close, zoom, window screenshot | Skydive demos | local (Win32) |
| Speed mode, custom instructions | Skydive demos | prompt + shorter waits |
| MCP client: add any MCP server (stdio or HTTP) as tools, Allow for non-read-only tools | your ask | `mcp_client.py` |
| Self-update incl. new libraries (full portable swap with rollback) | your ask | public repo `dist/` |
| Speech-to-speech voice (Gemini Live, streamed both ways), classic voice as fallback | your ask | `live.py`, stdlib WebSocket `wsclient.py` |
| Start menu entry (Windows search) with an icon, no admin | your ask | `shortcuts.py` |
| New chat look: bubbles, status chip, light/dark, quick buttons; MCP presets | your ask | wx.html, `ui_theme.py` |

Credits: ideas (no code) from [OpenJarvis](https://github.com/open-jarvis/OpenJarvis) (Apache-2.0),
[OpenUltron](https://github.com/codeWithNitish01/OpenUltron) (Apache-2.0) and
[Jiwa](https://github.com/AryaBandhu/jiwa) (MIT). [rea](https://github.com/morluto/rea) was reviewed
but is a reverse-engineering toolkit for coding agents, so nothing from it is used.

## Why WindowsAgent and not a fork of OpenUltron
OpenUltron is the closest project (Apache-2.0, "free alternative to Skydive"). For an i5-6300U (2 cores) with
8 GB RAM and a Google-only API, forking it was the worse fit: it is a large OpenJarvis fork (~14 MB of Python
plus a Node 22 web HUD and a Rust extension), its offline wake word runs faster-whisper on every burst of
speech, its default models come through NVIDIA/OpenRouter, and its calendar only reads (create opens a
prefilled calendar.google.com page you must save; `connectors/gcalendar.py` has list/get/patch, no insert,
checked at commit c80aa57). WindowsAgent was already Python + UI Automation with a tested safety gate, so its
ideas were added here instead.

## Your own skills
Create `%APPDATA%\WindowsAgent\skills\<name>\SKILL.md`:

```
---
name: college-portal-results
description: check my semester result on the college portal (result, marks, CGPA)
---
1. open_url https://example-college-portal.in
2. Login is mine: handoff_to_user.
3. Open Results, read the latest semester, finish with the SGPA/CGPA.
```

Up to two skills whose words match the task are given to the model. They are advice only; the safety
gate is enforced in code.

## Development
```
pip install -r requirements.txt pytest
python -m pytest -q tests          # runs on Linux too
python build/make_portable.py --nupkg python.3.13.x.nupkg --wheels wheels/ --msvc msvc_runtime.whl --out dist/
```
