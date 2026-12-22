# Rovy 0.10: six ideas from Freefall (Devansh: "Sab 6", 21 Dec 2026)

Freefall (walidboulanouar/freefall, MIT, macOS-first) was read for ideas only; no code is copied.

| # | Idea | What Rovy 0.10 does | Where | How it's checked |
|---|------|---------------------|-------|------------------|
| 1 | Background mode | Default `act_mode = background`: a left click uses the element's own UI Automation action (Invoke, Toggle, Select, Expand) and typing into a plain text box uses ValuePattern.SetValue with a read-back check, so the mouse pointer never moves. (CI found that classic Win32 windows still come to the front when Windows does this; the pointer still doesn't move.) Anything else (double/right click, Enter, browsers' text boxes, no pattern, a second try on the same unchanged screen) uses the real mouse/keyboard, and the pointer goes back to where it was. `drive` = the old behaviour. | `actmode.py`, `uia.py`, Settings > Apps & speed | unit tests; Windows CI `tests/bg_check.py` with a real second-process window: text set, button pressed, box ticked, pointer not moved; 300-button window: first look 1371 ms cold vs 0 ms prefetched; agent end to end: first action 287 ms |
| 2 | Faster first click | Alt+Space (and the wake word) start reading the front window in the background; the task's first look reuses it if it is under 20 s old and the window's title and size are the same. UI Automation is set up once, not per task. After an action, an identical window is sent as one line ("unchanged") instead of the whole element list. | `uia.py` (prefetch), `actmode.prefetch_usable`, `agent.after` | unit tests; bg_check prints cold vs prefetched ms |
| 3 | Guide mode | "X kaise karu", "how do I…", "kahan hai…" about the screen or an app: Rovy only reads and draws arrows/labels on the screen and explains the steps. Click, type, keys, open, system tools are not even offered to the model, and refused if asked. | `guide.py`, `agent.py`, `gui._route` | unit tests (routing + refusal) |
| 4 | Per-app notes | Settings > Apps & speed: lines like `Excel: dates are DD-MM-YYYY`. Up to 10 apps x 5 notes. A note goes to the model only while that app is the window Rovy works in. Secret masking still runs on them. | `appnotes.py`, `agent.py` | unit tests |
| 5 | "again" / "thoda aur" | Repeats the last quick command (scroll, volume up/down, next/previous track, zoom in/out, back, next tab) if it ran in the last 30 s. "thoda aur neeche/upar" still scrolls. | `instant.py` | unit tests |
| 6 | Timing log | Each AI task writes one line to `timings.jsonl` (last 200): time to first action, reading the screen, model, acting, waiting for you, steps, how many actions ran in background. No task text. Diagnostics and Settings show the average of the last 10 tasks. | `timing.py`, `agent.py`, `diagnose.py` | unit tests; bg_check writes a real line |

Not taken (heavy for i5-6300U / 8 GB, or he said no): offline speech (Parakeet/Whisper), Live screen mode (~1 fps), MCP server mode, Freefall's decision model.

Safety stays the same: secret fields are never typed into (both paths), banking/password screens hand off, Allow + UAC for system actions, guide mode can't act at all.

## 0.11: several actions from one reply (Devansh: "Haan, 0.11 bana do", 22 Dec 2026)
Idea from Mars-CRM-Agent/OpenSkydive (MIT; ideas only, no code): one model reply can carry a short plan.
`do_steps` runs 2-5 of click / click_xy / type_text / press_keys / scroll / wait in order. Each step goes
through the normal execute() (same safety checks and Allow cards), the window is read after each step,
the element is found again on the new screen (same kind + label, nearest), and the first problem
(element gone, error, denied Allow, stop) ends the rest. Not offered in guide mode.
