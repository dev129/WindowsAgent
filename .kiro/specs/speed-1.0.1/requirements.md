# Friday 1.0.1 speed: requirements

Cause (his timings.jsonl, 23 Dec 2026): one Gemini call hung 627 s while gemini-helium returned 503 "high demand"; the backup model was never used; a normal task took ~16 s per step.

1. Time limit and instant backup
   - R1.1 A single model call never runs longer than `call_limit_s` (default 25 s, 10-120).
   - R1.2 On 503, 429, timeout or connection error, when a backup Gemini model is set, Friday moves to it without retrying the busy model.
   - R1.3 The failed model is skipped for 10 minutes; the next tasks start on the backup and say so in one line.
   - R1.4 Stop/close ends a waiting call within 1 s (also during retry waits).
   - R1.5 Every model call is logged (model, ms, status) in timings.jsonl; the speed line names the slowest call and the errors; stopped calls' time counts.
2. Small talk without AI
   - R2.1 Greetings, thanks, "kaise ho", "ok", "bye" get an instant Hinglish reply with no AI call. Real commands (e.g. "good morning friday" = brief) still win.
3. Minimal thinking
   - R3.1 Default effort is "minimal"; fast mode = minimal; an old saved "low" moves to "minimal" once; his later choice stays.
   - R3.2 If a model rejects "minimal", use "low" (then no thinking level), automatically. Voice speech-to-text too. Non-Gemini providers get "low" for "minimal".
4. Replay ("yaad se")
   - R4.1 A desktop task that finished well is kept as actions with element names (not ids) in replays.json.
   - R4.2 The same request again runs those actions with no AI call; every step still goes through execute (safety gate, Allow cards, hand-off).
   - R4.3 If an element isn't found or a step fails, the AI continues from that window with a note of what was done.
   - R4.4 Never kept: tasks that needed him (Allow, hand-off, question), tools other than plain input, hidden/sensitive fields, masked secrets in typed text, question/"this window" requests, answers with digits or over 100 chars. "fresh: ..." skips replay once. Settings can forget all.
5. Speak sooner
   - R5.1 Classic voice makes audio for the first sentence at once and the next ones in parallel, played in order; a failed sentence falls back to the Windows voice for the rest; Stop drops the unspoken sentences.
   - R5.2 Live voice gets a shorter task result (800 chars).
