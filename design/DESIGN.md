# Rovy glass UI: design (cc-sdd design phase, 19 Dec 2026)

Status: mockups waiting for Devansh's OK. Nothing in the app changed yet.

## Mockups (design/shots/)
1. Listening pill at top center: orb, waveform, live transcript, Esc / Stop.
2. Working card under the pill: steps, speaking indicator, Allow card (calendar change asks first).
3. Compact glass chat panel on the right + idle pill (Ctrl + Space).
4. Settings sheet, Look page: Glass vs Fast (solid), theme, transparency, Fast on battery, accent colour.
5. Tray: closing hides to tray with a toast; tray menu Open, Talk, Pause wake word, Settings,
   update status, Check update, Start with Windows (off by default), Quit.

## UI stack (evidence from Windows CI, run 50521788920 and 50522149638)
| Option | See-through + blur | Notes |
|---|---|---|
| wxPython (now) | No | solid only |
| pywebview + Edge WebView2 (chosen) | See-through window works; blur via Windows accent / DWM backdrop accepted (call returns OK) | CI runner draws grey or unblurred, so real blur must be checked on his laptop. CI memory: ~255 MB WebView2 + ~143 MB Python |
| wx.html2 Edge | backend available on CI | wx does not expose transparent background |
| PySide6 | same Windows blur calls needed | big download |

Fallbacks: "Fast (solid)" style, automatic on battery if enabled, and automatic when Windows
"Transparency effects" is off. Windows 10: accent blur; Windows 11: DWM backdrop.

## Rename to Rovy (his ask, 19 Dec)
Window titles, Start menu shortcut, tray, icon, docs say Rovy. Data folder migrates from
%APPDATA%\WindowsAgent (key, settings, memory). GitHub repo name and update URL stay.
Wake phrases default becomes "hey rovy, ok rovy" only if he hasn't changed them.
