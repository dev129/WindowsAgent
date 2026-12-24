# Friday 1.0.2 speed: requirements (his "Build karo", 24 Dec 2026 2:12 PM IST)
Evidence: his timings.jsonl, 1.0.1 task 24 Dec 9:17 AM IST: helium 10.9 s, 14.3 s, 14.5 s ok, then helium 25.0 s timeout, flash 28.2 s timeout; task failed. Every step re-sent every old window text and screenshot.
1. Only the newest window text goes to the model in full; older ones shrink to one line (app, title, URL). The task text is never cut. While the window is unchanged, the last full text stays.
2. Old screenshots are dropped; the newest message keeps its screenshot.
3. The last model left in the backup chain (and the main model when backup is off) gets at least 60 s.
4. Apps & speed counts only 1.0.1+ tasks once there are any, says how much was waiting for him, and how many didn't finish.
5. Diagnostics times a one-word Gemini reply (minimal thinking) and warns when it takes over 8 s.
6. No new package; update from 1.0.0 and 1.0.1 must work. Publish only on his yes.
