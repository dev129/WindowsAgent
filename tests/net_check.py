"""CI only (0.9): the real services the new features talk to, with no keys on the runner.
- Open-Meteo: real weather for Jaipur, parsed by weather.py
- DuckDuckGo HTML: real results parsed by ask.parse_ddg
- NVIDIA: the real endpoint answers our request shape with 401/403 for a fake key
- Telegram: the real Bot API answers getMe for a fake token with 401/404 (our error path)"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
from windowsagent import ask as A, telegram as T, weather as W  # noqa: E402
from windowsagent.llm import ApiError, OpenAICompatClient  # noqa: E402

ok = True
w = W.WeatherService(lambda: "Jaipur", A.http_get).now()
print("WEATHER", w.line())
assert -20 < w.temp < 55 and w.hi >= w.lo

try:
    hits = A.web_search("capital of australia")
    print("SEARCH", len(hits), [(h.title[:40], h.url[:60]) for h in hits[:3]])
    if not hits:
        print("SEARCH WARN: no results parsed (DuckDuckGo may be blocking CI IPs)")
except ApiError as e:
    print("SEARCH WARN:", e)

nv = OpenAICompatClient("NVIDIA", lambda: "https://integrate.api.nvidia.com/v1", lambda: "nvapi-fake-ci-key-000000000000",
                        lambda: "nvidia/nemotron-3.5-super-vl-120b-a12b")
nv.MAX_ATTEMPTS = 1
try:
    nv.create_message({"system": "hi", "messages": [{"role": "user", "content": [{"type": "text", "text": "hi"}]}]})
    print("NVIDIA unexpected success")
    ok = False
except ApiError as e:
    print("NVIDIA", e.status, str(e)[:200])
    ok = ok and e.status in (401, 403)

try:
    T.http_call("123456789:AAfakefakefakefakefakefakefakefake", "getMe", {}, 20)
    ok = False
except T.TelegramError as e:
    print("TELEGRAM", e)
    ok = ok and ("401" in str(e) or "404" in str(e) or "Unauthorized" in str(e) or "Not Found" in str(e))
    assert "AAfake" not in str(e)

print("NET CHECK", "OK" if ok else "FAILED")
sys.exit(0 if ok else 1)
