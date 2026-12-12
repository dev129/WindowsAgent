# WindowsAgent

Your own Claude Duet-style assistant for the laptop: you type (or speak) a task, it opens apps,
reads the window, clicks and types for you. Logins, passwords, OTPs and payments stay yours.

## Install
1. Download `WindowsAgent-0.2.1-portable.zip` (47 MB) from
   https://github.com/dev129/WindowsAgent/raw/main/dist/WindowsAgent-0.2.1-portable.zip
2. Right-click the zip > **Properties** > tick **Unblock** (if shown) > OK.
   This stops Windows from blocking the files inside.
3. Right-click > **Extract All…** into `Documents` (not Program Files, the app updates itself there).
4. Open `Documents\WindowsAgent` and double-click **Start WindowsAgent.cmd**.
   If SmartScreen says "Windows protected your PC": **More info > Run anyway**.
   No Python or anything else to install; it's all inside the folder.

## First run
1. In the chat window click **Settings**.
2. Pick a provider:
   - **Gemini (Google)**: paste your Gemini API key (free tier works). Best choice to start.
   - **Claude**: an Anthropic key that has credit.
   - **Ollama (local)**: no key, nothing leaves the laptop. Set it up first (next section).
3. Optional: tick **Start with Windows**, click **Desktop shortcut**.
4. OK, then type a task, e.g. `Chrome kholo aur YouTube pe lofi chalao`.

## Optional: run the AI on your own laptop (Ollama, no key)
Fits your RTX 3050 6 GB / 8 GB RAM with a small model.
1. Download and install Ollama for Windows from **ollama.com** (it then runs in the tray).
2. Open a terminal (Win+R, `cmd`) and run:
   `ollama pull qwen3.5:4b`  (about 3.5 GB, runs fully on the 6 GB GPU)
3. WindowsAgent > Settings > AI provider **Ollama**, model `qwen3.5:4b`, **Check Ollama**, OK.

| Model | Download | Notes |
|---|---|---|
| `qwen3.5:4b` (default) | ~3.5 GB | Fast, fits the GPU fully. OK for simple tasks (open an app, search, type). |
| `qwen3:8b` | ~5.2 GB | Smarter, but just about fills 6 GB VRAM; slower. Try it if 4b keeps getting lost. |

Be realistic: a 4B local model is much weaker than Gemini or Claude at long multi-step tasks
and will make more wrong clicks. Close Chrome tabs you don't need (8 GB RAM is tight), keep
"Ollama context" at 8192, and use Gemini for longer jobs. vLLM isn't worth it here: it needs
Linux/WSL2 and is built for servers, not a 6 GB laptop GPU. Ollama is the right tool.

## Using it
| What | How |
|---|---|
| Open the chat from any app | **Ctrl+Alt+Space** |
| Stop the agent | **Ctrl+Alt+Q**, the Stop button, or move the mouse to the top-left corner |
| Speak instead of typing | **Mic** button (Windows voice typing, Win+H) |
| "Do this here" | Press Ctrl+Alt+Space while that app is open, then type the task |

**Your turn (hand-off):** on a login, password, OTP, PIN, card, bank or payment screen the agent
stops reading the screen, the top pill turns orange and the chat shows **Continue**.
Do that step yourself, then press **Continue**. On a "maybe" screen (a page with a Pay button,
a login form without a password box) you also get **Screen is safe** if the agent was wrong.

**Allow / Deny:** before Send, Pay, Book, Delete, Submit or Post the agent asks first.

## What it never does
- Never reads or sends password / OTP / PIN / card fields, or bank and payment sites, to the AI.
- Never types passwords, OTPs or card numbers.
- Never opens password managers or banking sites itself.
- Your API keys stay on this laptop, encrypted with your Windows login.

## Updates
The app checks for a new version at start and installs it by itself (Settings > Check for updates
to do it now). This needs the GitHub repo `dev129/WindowsAgent`; until that exists the check
just says it couldn't check.

## If something goes wrong
- Nothing happens on double-click: run `python\python.exe app\run.pyw` from that folder in a
  terminal to see the error, and check `%APPDATA%\WindowsAgent\crash.log`.
- "Missing DLL" error: install the Microsoft Visual C++ Redistributable (x64).
- It can't click inside an app you started "as administrator": start WindowsAgent as administrator
  too, or don't run that app as admin (Windows blocks normal apps from controlling admin apps).
- Login/UAC prompts (the dimmed "Do you want to allow…" screen) are always yours.

## Testing so far
24 unit tests (safety gate, agent loop, Gemini and Ollama adapters, UI Automation conversion) run on
Linux and on a real Windows machine on GitHub. The Windows smoke test opens Notepad, reads it, types
Hindi + English and reads it back. The chat window and live AI calls haven't been run on your laptop yet;
if something breaks, send me what the chat or crash.log says.

## For developers
- `windowsagent/` app code (Python 3.13): `agent.py` loop, `safety.py` gate, `uia.py` Windows UI
  Automation device, `gui.py` wx chat window, `llm.py` Claude + Gemini clients.
- `docs/ARCHITECTURE.md` design. `tests/` run with `python -m pytest tests` (any OS);
  `tests/windows_smoke.py` on Windows only.
- `build/make_portable.py` builds the zip from the NuGet Python package + Windows wheels.
