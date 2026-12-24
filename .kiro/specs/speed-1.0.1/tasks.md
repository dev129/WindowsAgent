# Tasks
- [x] 1 llm.GeminiClient: deadline + helper-thread post + Stop-aware waits + fail_fast; backup.should_fall_back(timeout), busy marks, reason()
- [x] 2 agent: deadline/fail_fast wiring, _skip_busy_primary, per-call timing, model time on failure
- [x] 3 timing: calls log, slowest call + problems in summary
- [x] 4 instant: small talk after real commands
- [x] 5 config: minimal effort, call_limit_s, schema 9 migration; llm/voice minimal->low fallback; agent _api_effort
- [x] 6 replay.py + agent recorder/replayer + gate poison + Settings rows (status, forget, wait limit)
- [x] 7 voice.Speaker sentence pipeline; live result 800 chars
- [x] 8 tests/test_v1_0_1_speed.py; version 1.0.1
- [ ] 9 Windows CI, upgrade test 1.0.0 -> 1.0.1, fresh-eyes review
