# Friday 1.0.1 speed fixes: design (draft for his OK, 24 Dec 2026)
Base: dev129/open-friday main dbd4758 (Friday 1.0.0, published 24 Dec ~8:25 AM IST). Build in a fresh clone, cc-sdd (.kiro/specs/speed-1.0.1).

R1 Time limit + fast backup + real Stop (llm.py GeminiClient, agent._create, backup.py)
- Each model call has a 25 s total deadline (Settings value, 10-60 s). HTTP runs in a daemon thread; caller waits on an Event, so Stop/close returns at once (Cancelled).
- 503, 429, timeout or connection error: no retry on the same model; go straight to backup gemini-3.8-flash. Mark primary "busy" for 10 min, so next tasks start on backup and Friday says so in one line.
- Timer: also count time of calls that were cancelled or failed; add per-call log (model, ms, status) to timings.jsonl so Diagnostics shows the real cause.
R2 Small talk never hits desktop loop (instant.py / ask.py)
- Greetings/thanks/"kaise ho" -> instant local Hinglish reply, no AI call. Plain questions keep the ask path (no screen, no 31 tools).
R3 Thinking minimal default (config.py EFFORTS, llm.py, voice.py STT)
- Add "minimal"; default minimal; fast mode = minimal. If model rejects minimal, retry once with low and remember.
R4 Replay cache (new replay.py)
- His History has 6 items, no repeats yet -> cache learns from now on. After an ok task (<=8 steps, no sensitive screen, no Allow card), store normalized task text -> actions with element name/automation id (not numeric ids), secrets masked, in %APPDATA%\Friday\replays.json.
- Same request again -> replay locally, each step re-finds the element in a fresh screen read; any miss or different window -> hand over to Gemini with what was done. Allow/admin prompts still ask. Transcript shows "yaad se kiya". "fresh karo" bypasses.
R5 Speak sooner (voice.py Speaker, live.py)
- Classic: split reply into sentences; make TTS for sentence 1 at once, next sentences in parallel, play in order (measured today: 5.4 s for whole reply audio). Optional Windows voice for very short lines.
- Live: send the laptop result to the Live model as soon as the task ends, with a short line only.
Tests: fake-HTTP tests for hang (deadline fires at 25 s), 503 (backup in <1 s), Stop (returns <1 s), replay hit/miss, sentence TTS order; Windows CI + update test 1.0.0 -> 1.0.1. Before/after speed from timings.jsonl on his laptop.
