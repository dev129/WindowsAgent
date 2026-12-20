# Implementation Plan

- [x] 1. Settings and model defaults
- [x] 1.1 Add settings: voice_on, voice_replies, wake_phrases, voice_model, tts_model, tts_voice, reply_language, checkpoint_steps; default Gemini model gemini-helium with one-time migration
  - Settings round-trip in a test
  - _Requirements: 1.1, 2.6, 5.4, 9.1, 9.2_
- [x] 2. (P) Instant commands
- [x] 2.1 instant.parse for volume, mute, media, brightness, lock, time/date, open app, scroll, "thoda aur", layouts, simple reminders
  - Tests: positives in Hinglish and English, multi-part requests return None
  - _Requirements: 3.1, 3.2, 3.4_
- [x] 2.2 InstantRunner with credential-app refusal
  - _Requirements: 3.3_
- [x] 3. (P) Window layouts
- [x] 3.1 layouts.plan geometry + WindowArranger (resolve by app name, apply, swap, undo) + tool arrange_windows
  - Tests: geometry for 2/3/4 windows, missing window message, undo stack with a fake backend
  - _Requirements: 4.1-4.6_
- [x] 4. (P) Memory
- [x] 4.1 MemoryStore with secret refusal, masking, prompt block; tools remember/forget
  - _Requirements: 6.1-6.5_
- [x] 5. (P) Reminders
- [x] 5.1 parse_when, ReminderStore persistence, ReminderService firing + missed-within-12h; tool set_reminder
  - _Requirements: 7.1-7.4_
- [x] 6. (P) Skills
- [x] 6.1 SkillLibrary loading built-in + user SKILL.md, matching, 3 built-in skills
  - _Requirements: 8.1-8.3_
- [x] 7. Voice
- [x] 7.1 wav/VAD helpers, Recorder (sounddevice), WakeListener (PowerShell System.Speech), Speaker (winsound + SAPI)
- [x] 7.2 GeminiVoice transcribe + tts with fake-post tests
  - _Requirements: 1.1-1.5, 2.1-2.6_
- [x] 8. Agent loop
- [x] 8.1 Prompt pieces (memory, skills, language), new tools, checkpoint, interrupt watcher stop
  - Test: checkpoint asks and continues/stops; remember tool stores; arrange tool calls arranger
  - _Requirements: 5.1-5.5, 6.3, 8.2, 9.2_
- [x] 9. GUI wiring, version 0.3.0, docs, portable build list
  - _Requirements: 1.4, 2.3, 7.2_
- [x] 11. Google Calendar: gcal.py (OAuth PKCE, list/get/create/update/delete, clashes), agent tools, instant read/create, Settings tab, tests with fake Google
  - _Requirements: 10.1-10.5_
- [x] 12. More instant commands + idle polling + measurement
  - _Requirements: 11.1, 11.2_
- [x] 10. Verify on Windows (GitHub Actions) after push: CI 50513199009 passed. Live voice/Gemini/Google on his laptop still open

## 0.4.0
- [x] 13. Voice: follow-up listening, chatter rule, any language, reply language "auto"
  - _Requirements: 12.1-12.3_
- [x] 14. overlay.py (resolve + click-through window), tools draw_on_screen / clear_drawing, instant "drawing hatao"
  - _Requirements: 12.4_
- [x] 15. look_at_screen (observe force_image), window_action, open_sites_grid, monitors, zoom/window-screenshot instant commands
  - _Requirements: 12.5, 12.6_
- [x] 16. Speed mode + custom instructions in Settings and the system prompt
  - _Requirements: 12.7_
- [x] 17. updater full update (prepare_full, swap_script, check_zip_names), GUI 6-hour check, releases URL, tests incl. real swap on Windows CI
  - _Requirements: 13.1-13.3_
- [x] 18. mcp_client.py (stdio + HTTP, hub, template), agent mcp_* tools with Allow, Settings MCP tab, tests with a real stdio server; checked against @modelcontextprotocol/server-filesystem
  - _Requirements: 14.1-14.4_
- [x] 19. API-key masking in safety.mask_secrets
  - _Requirements: 15.1_
- [ ] 20. Push, Windows CI, publish 0.4.0 zips to the releases repo (needs the repo public for downloads)

## 0.5.0
- [x] 21. wsclient.py + live.py + VoiceController live path with classic fallback; latency logging (_Req 16_)
- [x] 22. updater.check_any + default URL list + settings migration (_Req 17_)
- [x] 23. shortcuts.py + icon (build/make_icon.py) + ensure_start_menu at start (_Req 18_)
- [x] 24. MCP presets, add_preset, node_version, Settings MCP tab (_Req 19_)
- [x] 25. ChatFrame redesign, ui_theme.py, Look setting, CI screenshots (_Req 20_)
- [x] 26. Publish 0.5.0 in dist/ (latest.json), Windows CI, report with screenshots

## 0.6.0 (Rovy)
- [x] 27. Mockups (design/), stack probes on Windows CI (pywebview, wx.html2 Edge, DWM vs accent blur) (_Req 21_)
- [x] 28. webui.py (settings form + apply), web/rovy.html|css|js, gui_web.py frames, glass.py (_Req 21_)
- [x] 29. Rename, %APPDATA% copy, wake word migration, Start menu + autostart rename, tray (_Req 22_)
- [x] 30. Upgrade test: real 0.5.0 portable updates itself to 0.6.0 on Windows CI (_Req 22.3_)
- [x] 31. Inno Setup installer, winget manifests, winget validate, ARP version sync (_Req 23_)
- [ ] 32. Publish dist/latest.json 0.6.0; winget submission only after his yes

## 0.7.0
- [x] 33. Mockups for his OK (design/v07, rendered on Windows); he said "Build karo" (_Req 24-28_)
- [x] 34. history.py + Settings History page + version header (_Req 24, 26.2, 27_)
- [x] 35. edgeglow.py: 4 layered click-through strips, amber while waiting (_Req 25_)
- [x] 36. Alt+Space type bar in the pill, Host replaces the chat panel, wake-word-only voice (_Req 26, 27_)
- [x] 37. sysaccess.py + list_files / delete_files / run_command with admin Allow + UAC, Recycle Bin, refusals (_Req 28_)
- [x] 38. Wake words "hi rovy, hey rovy, ok rovy" (schema 7), voice on by default
- [x] 39. Windows CI: tests, admin path, screenshots, real Alt+Space; upgrade from 0.5.0 and 0.6.0; installer; published dist/latest.json 0.7.0
- [x] 40. His extra asks: Blob buddy icon (B), anime.js mascot, first-start language/mic/screen, '–' minimises, installer asks desktop shortcut, Settings in English (UK)
- [x] 41. 0.7.1: Rovy comes back after an update; a stuck old Rovy no longer blocks opening (restart CI)

## 0.7.2
- [x] 42. The bar and History show why a task stopped (no bare "Ruk gaya"); 429 explained
- [x] 43. Crash records: faulthandler (crash-native.log), errors.log from every thread, "closed without quitting" note
- [x] 44. Mouse move stops a task only after Rovy has used the mouse/keyboard itself; Gmail skill (no MCP needed); UI Automation stops at 350 elements
- [x] 45. Diagnostics: Settings page, tray item, "kya dikkat hai"; checks key/model/quota, internet, Calendar, MCP/Node, mic/wake word, last task; Copy report (masked)
- [x] 46. Wake word: confidence 0.75, decoy words in the grammar, ignored while the speakers play (Core Audio peak meter), "stop" still works
- [x] 47. Black window: tint under the blur, no glass on battery saver, "Safe drawing" setting, bar page ping/pong and auto re-create
- [x] 48. Smaller bar (440 wide, 300 max), compact talking blob in the middle (320 wide), mouth moves while replies are spoken; stop reasons spoken
- [x] 49. Update race: a restarting old Rovy that answers the open request and then quits no longer leaves no Rovy running
- [x] 50. ✕ on the pill (hidden only while an Allow card waits); Rovy never pops up by itself: background errors go to the tray tip and Diagnose, the speaker's notes never replace an answer

## 0.8.0 (his yes: "Flow bar build karo"; design/DESIGN-0.8.md, mockups design/v08)
- [x] 51. launcher.py: fuzzy match (prefix, word start, initials, in-order letters), ranking with picks.json, safe calculator, keywords = g yt f >, request detection
- [x] 52. launcher_win.py: Start menu shortcuts + Store apps (Get-StartApps once), Settings pages, commands, files from the Windows Search index (names only, TOP 6)
- [x] 53. Bar: rows as he types, ↑↓ Enter Tab Alt+1-9 Ctrl+Enter, time and date, 520 wide while rows show; glass follows Windows light/dark
- [x] 54. CI: real Alt+Space + typing "note" against the runner's Start menu, light theme shot
