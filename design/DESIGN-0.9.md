# Rovy 0.9 design (approved plan: "Plan theek hai, banao", 20 Dec 2026)

## Scope (his picks)
| Part | What | Cloud? | Default |
|---|---|---|---|
| NVIDIA (option B) | Plain questions + web search only; screen/mail/system tasks stay on Gemini | NVIDIA build.nvidia.com (trial terms) | On when a key is saved |
| Secret masking | Keys, card/Aadhaar/PAN numbers, OTPs, passwords hidden before any cloud call | none | On |
| Model backup chain | Ask: NVIDIA -> Gemini -> Ollama (if installed). Screen: Gemini model -> Gemini lite model -> Ollama (if installed) | as above | On |
| AI cursor | Blue ring shows where Rovy is about to click or type | none | On |
| Weather + morning brief | Open-Meteo (no key); brief = date, weather, Calendar, reminders | Open-Meteo gets only the city | Brief off until he picks a time |
| Telegram-to-Rovy | His own BotFather bot; only his paired chat; text + voice notes | Telegram | Off |
| Voice ID | WeSpeaker ResNet34 ONNX (CC-BY-4.0), downloaded on first use with pinned checksums; wake word accepted only for his voice | none (download only) | Off until he sets it up |
| Calm blue HUD | Main window Home (tray click): transcript left, orb centre, system panel right, command bar bottom; glass or solid | none | On |
| Mini orb | Small corner orb while working | none | Off (Settings) |

## Routing (ask.py)
- `is_plain_question(text)`: question words / "batao" / "search" and NO desktop words (open, click, type, mail, file, window, this, calendar, bhejo, delete...). Unsure -> desktop loop (old behaviour).
- `?` prefix in the bar forces a plain answer.
- Answer path tools: `web_search` (DuckDuckGo HTML, top 5) and `read_page` (text of one result, 6000 chars). Gemini fallback uses Google Search grounding instead.
- NVIDIA terms: trial use, content may be used by NVIDIA, no personal data -> masking always on for NVIDIA, Settings says so.

## Safety
- Nothing new can delete, run commands or change system settings; Telegram tasks go through the same Allow + UAC gate on the laptop.
- Telegram: messages from any chat but the paired one are ignored; pairing needs a 6-digit code shown on the laptop.
- Voice ID only rejects wake words; Ctrl+Alt+J and typing are unaffected. The voice print is stored DPAPI-encrypted.
- Extras (numpy, onnxruntime, model) download only when he presses Set up, each file checked against a pinned SHA-256.

## Tests
- Linux unit tests for every pure part; Windows CI: real HUD/orb shots, cursor overlay, Open-Meteo / DuckDuckGo / NVIDIA reachability, Voice ID model download + same/different speaker check.
