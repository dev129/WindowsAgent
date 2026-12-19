# Design Document: jarvis-upgrade (WindowsAgent 0.3.0)

## Overview
Adds a voice layer, a no-AI fast path, window layouts, memory, reminders and skills around the existing
WindowsAgent loop. The loop and the safety gate (L1-L4 in docs/ARCHITECTURE.md) are unchanged in shape; new
features either run before the loop (instant commands) or are new tools inside it (arrange_windows, remember,
forget, set_reminder), so every action still passes `safety.py` and the Allow/Deny gate.

### Goals
- Hands-free Hinglish use on an i5 laptop with no GPU: nothing heavy runs locally.
- Common commands in well under a second with no API call.
- Same safety guarantees as 0.2.1.

### Non-Goals
- Offline models, voice ID, Gmail/Calendar, HUD. Streaming multi-command Pilot (one action per call stays).

## Boundary Commitments
### This Spec Owns
`voice.py`, `instant.py`, `layouts.py`, `memory.py`, `reminders.py`, `skills.py`, `skills/*.md`, the new tools,
the interrupt watcher in `winapi.py`, the checkpoint in `agent.py`, the new settings and GUI wiring.
### Out of Boundary
UIA reading, safety classification rules, updater.
### Allowed Dependencies
Python stdlib (`winsound`, `wave`, `array`, `urllib`), existing `comtypes`, `wxPython`; new: `sounddevice`
(+`cffi`, `pycparser`) for the microphone only. Windows built-ins: System.Speech (PowerShell), SAPI, user32.
### Revalidation Triggers
Gemini REST shape changes; Windows removing System.Speech.

## Architecture

```
voice.py  WakeListener (PowerShell System.Speech grammar)  ->  Recorder (sounddevice, RMS VAD)
          -> Transcriber (Gemini generateContent, inline audio/wav)  -> text
          Speaker (Gemini TTS generateContent AUDIO -> WAV -> winsound; fallback SAPI.SpVoice)

text -> AgentApp.submit(text)
          -> instant.parse(text) -> InstantRunner.run(action)   (no AI)      [Req 3, 4]
          -> else AgentLoop.start(text)                          (Gemini)     [Req 5, 6, 7, 8, 9]
                 prompt += memory notes + matched skills + language rule
                 tools += arrange_windows, remember, forget, set_reminder
                 checkpoint every N steps via gate.ask("aage badhu?")
                 stop: Ctrl+Alt+Q | corner | Esc x2 | user mouse move   (InterruptWatcher)
ReminderService thread -> callback -> chat line + wx notification + Speaker
```

### Technology Stack
| Layer | Choice | Why |
|---|---|---|
| Wake word | Windows System.Speech grammar via a PowerShell child process | Built into Windows, no download, near-zero CPU (Jiwa's approach) |
| VAD | RMS per 30 ms frame in pure Python | No numpy needed; cheap at 16 kHz |
| STT | Gemini `generateContent` with inline `audio/wav`, model setting `voice_model` (default `gemini-helium`) | Online only, handles Hinglish, free tier |
| TTS | Gemini `generateContent` with `responseModalities:["AUDIO"]`, model `gemini-3.8-flash-lite-tts`, voice `Kore` | Free tier, Hindi supported |
| TTS fallback | `SAPI.SpVoice` via comtypes | Always available |
| Playback | `winsound.PlaySound(SND_MEMORY)` | stdlib |
| Layouts | `SetWindowPos`, `ShowWindow(SW_RESTORE)`, `MonitorFromWindow` + `GetMonitorInfoW` work area | Win32 |
| Volume/media | virtual media keys (VK_VOLUME_*, VK_MEDIA_*) | No COM audio deps |
| Brightness | PowerShell `WmiSetBrightness` | Built-in; laptops only |

## File Structure Plan
### New files
- `windowsagent/instant.py` parse(text)->InstantAction|None; InstantRunner(device, arranger, speak hooks)
- `windowsagent/layouts.py` plan(layout, n, work_area)->rects; WindowArranger (resolve apps, apply, swap, undo)
- `windowsagent/memory.py` MemoryStore (notes, recent requests)
- `windowsagent/reminders.py` parse_when(text, now)->datetime|None; ReminderStore; ReminderService
- `windowsagent/skills.py` SkillLibrary; `windowsagent/skills/*/SKILL.md` built-ins
- `windowsagent/voice.py` WakeListener, Recorder, wav helpers, GeminiVoice (stt/tts), Speaker, VoiceController
- `tests/test_jarvis.py`
### Modified files
- `config.py` new settings, default model `gemini-helium`, one-time migration from `gemini-3.8-flash`
- `tools.py` new tools + Hinglish/skills/memory prompt pieces
- `agent.py` new tools, checkpoint, extra prompt context, interrupt check
- `winapi.py` media keys, InterruptWatcher, window placement helpers, monitor work area, notify
- `uia.py` failsafe_triggered also consults the InterruptWatcher; exposes the watcher
- `gui.py` voice toggle + push-to-talk hotkey, instant path, reminders wiring, settings fields
- `build/make_portable.py` add sounddevice/cffi/pycparser wheels; README, SETUP, ARCHITECTURE

## Requirements Traceability
| Req | Component |
|---|---|
| 1 | voice.WakeListener, VoiceController, gui hotkey Ctrl+Alt+J |
| 2 | voice.Recorder, GeminiVoice, Speaker, safety.mask_secrets |
| 3 | instant.parse / InstantRunner |
| 4 | layouts, tool arrange_windows, instant patterns |
| 5 | winapi.InterruptWatcher, agent checkpoint |
| 6 | memory.MemoryStore, tools remember/forget |
| 7 | reminders, tool set_reminder, instant pattern |
| 8 | skills.SkillLibrary |
| 9 | config defaults, tools prompt |

## Components and Interfaces (key contracts)
- `instant.parse(text:str) -> InstantAction | None` where `InstantAction(kind:str, args:dict)`; kinds:
  `volume_up|volume_down|volume_set|mute|media(play_pause|next|prev)|brightness|lock|time|date|open_app|scroll|more|layout|swap|undo_layout|reminder`.
  Rule: return None unless the whole utterance is one command (no "aur ... karo" chains except the layout pattern).
- `InstantRunner.run(a) -> str` reply sentence; raises nothing (errors become replies).
- `layouts.plan(kind, n, work) -> list[(l,t,w,h)]`, kinds `side_by_side` (n=2), `tile` (n=2..4), `left`, `right`, `maximize`.
- `WindowArranger.arrange(names_or_hwnds, kind) -> str`, `.swap() -> str`, `.undo() -> str`.
- `MemoryStore.add(note)->(ok,msg)`, `.forget(q)->int`, `.notes()`, `.log_request(text)`, `.prompt_block()->str`.
- `reminders.parse_when(text, now) -> datetime | None`; `ReminderStore.add(text, when)`, `.due(now)`, `.mark_done(id)`.
- `SkillLibrary.match(task, k=2) -> list[Skill]`; `Skill(name, description, body, source)`.
- `GeminiVoice.transcribe(wav:bytes)->str`, `.tts(text)->bytes(WAV)`; both through an injectable `post` for tests.
- `InterruptWatcher.start()/stop()`, `.triggered()->str|None`, `.note_own_move(x,y)`, `.note_own_esc()`.

## Error Handling
- Voice errors never crash the app: logged once in chat, fall back to typing.
- TTS error -> SAPI; SAPI error -> silent.
- Gemini 429 on voice -> chat message "Gemini free quota/rate limit", no retry storm (1 retry).
- Layout: missing window -> message, nothing moved. Undo with nothing to undo -> message.

## Testing Strategy
- Linux unit tests (pytest): instant parser (Hinglish/English, negatives), layout geometry, memory secret refusal and
  masking, reminder time parsing, skill matching, wav/VAD helpers on synthetic audio, Gemini STT/TTS request and
  response handling with a fake `post`, agent loop with new tools + checkpoint using FakeDevice.
- Windows-only code (System.Speech, winsound, SetWindowPos, media keys) is import-safe on Linux and covered by
  the existing Windows GitHub Actions job once pushed; live Gemini voice calls need his key and are untested here.

## Security Considerations
- Memory refuses secrets; recent requests are stored masked.
- Spoken and transcribed text pass `mask_secrets`; transcripts of a secret-looking utterance are masked before
  they reach the model.
- Instant commands reuse `safety.HARD_TITLE_WORDS` for app opening; no instant command clicks or types.
- Skills are prompt text only; the safety gate is code.
- API key only via Settings (DPAPI); never logged; audio is sent only to generativelanguage.googleapis.com.
