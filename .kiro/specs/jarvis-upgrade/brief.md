# Brief: jarvis-upgrade (discovery, 19 Dec 2026)

**Who:** Devansh, on his Windows laptop (treat as Intel i5, no usable GPU).
**Now:** WindowsAgent 0.2.1 does typed tasks by reading UI Automation and clicking/typing, with a safety gate.
No wake word, no real voice (only Win+H dictation), no instant commands, no window layouts, no memory/reminders.
**Change:** one final agent that mixes the best of OpenJarvis, OpenUltron (the free OpenAI-Skydive alternative),
Jiwa and (asked to look at) rea, running on CPU only, brain = Gemini with a key he makes in Google AI Studio.

Discovery answers (his words in chat, 19 Dec):
- "online hee rakho abhi ek liye" -> Gemini only, no offline/Ollama backup in this version.
- "voice hinglish chalegi" -> Hinglish voice in and out.
- Defaults he did not object to: Windows laptop, upgrade WindowsAgent instead of a new app.

Repo study (read 19 Dec 2026, shallow clones):
| Repo | What it is | License | Taken |
|---|---|---|---|
| open-jarvis/OpenJarvis | Stanford local-first agent framework (Python, Ollama, skills, memory, scheduled agents, presets) | Apache-2.0 | Ideas: SKILL.md skills catalog, memory, scheduled reminders. No code copied. |
| codeWithNitish01/OpenUltron | Fork of OpenJarvis: Windows voice assistant + Pilot mode ("free alternative to OpenAI's Skydive") | Apache-2.0 (NOTICE kept upstream) | Ideas: instant commands with no AI call, Esc-twice / mouse-move stop, step checkpoint, Hinglish -> Hindi voice choice, reminders. No code copied. |
| AryaBandhu/jiwa | Electron Hindi/English/Hinglish desktop voice assistant on Gemini Live | MIT | Ideas: wake word with Windows' built-in System.Speech grammar (no model, ~0 CPU), window layouts (side by side, tile, swap, undo), "thoda aur" follow-up. No code copied. |
| morluto/rea | Reverse-engineering toolkit (MCP) for coding agents | MIT | Nothing: not a desktop agent. |

Ideas only, re-implemented from scratch, so no third-party code or notices are needed in this repo; credits go in README.
