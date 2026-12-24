# Friday 1.0.2: design
- agent.ScreenHistory: remembers (text block, words before the screen, screen) for each result whose text ends with a window text (Result.screen). When a newer full window arrives, older blocks become "words before + one line". Works on Friday's own message list, so Gemini, Claude, NVIDIA and Ollama all get the smaller history. Secrets masking runs again on every call, so keeping the unmasked "words before" leaks nothing.
- Images: every user message except the newest loses its image blocks.
- backup.last_try_limit(limit) = max(limit, 60). _next_backup gives it when nothing usable is left after the model being made; the main Gemini client gives it when there is no Gemini backup.
- timing.summary: filter to records with "calls" when any exist; add wait_s and failed.
- diagnose.gemini_probe: thinkingLevel minimal, retry without on a thinking 400; gemini_check times the probe (clock injectable).
Measured in a test run (80-element windows, 5 calls): request text per call 4.4k, 9.0k, 13.5k, 18.0k, 22.6k chars before; 4.4k, 4.8k, 5.2k, 5.6k, 5.9k after.
