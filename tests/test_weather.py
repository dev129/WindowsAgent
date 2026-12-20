import datetime as dt
import json

import pytest

from windowsagent import weather as W

GEO = {"results": [{"name": "Jaipur", "latitude": 26.91, "longitude": 75.79, "admin1": "Rajasthan"}]}
FC = {"current": {"temperature_2m": 14.4, "apparent_temperature": 12.9, "relative_humidity_2m": 41,
                  "weather_code": 0, "wind_speed_10m": 6.1},
      "daily": {"temperature_2m_max": [24.2], "temperature_2m_min": [8.6], "precipitation_probability_max": [40]}}


def fake_get(log):
    def get(url):
        log.append(url)
        if "geocoding" in url:
            return 200, "application/json", json.dumps(GEO)
        return 200, "application/json", json.dumps(FC)
    return get


def test_service_caches_place_and_formats():
    log = []
    s = W.WeatherService(lambda: "Jaipur", fake_get(log))
    w = s.now()
    assert w.line() == "Jaipur mein abhi 14°C (saaf aasmaan), mehsoos 13°C. Aaj 24° / 9°, baarish ka chance 40%."
    s.now()
    assert sum("geocoding" in u for u in log) == 1 and len(log) == 3
    assert "latitude=26.9100" in log[1] and "timezone=auto" in log[1]


def test_unknown_city_and_errors():
    with pytest.raises(W.WeatherError):
        W.geocode("Nowhere", lambda u: (200, "", json.dumps({})))
    with pytest.raises(W.WeatherError):
        W.geocode("Jaipur", lambda u: (0, "", ""))


def test_brief_text():
    now = dt.datetime(2026, 12, 21, 8, 30)
    t = W.brief_text(now, "Devansh", "Jaipur mein abhi 14°C.", ["10:00 GATE mock"], reminders=["Paani piyo"])
    assert t.splitlines() == ["Good morning Devansh! Aaj Monday, 21 Dec.", "Jaipur mein abhi 14°C.",
                              "Calendar (1): 10:00 GATE mock", "Reminders: Paani piyo"]
    assert "kuch nahi" in W.brief_text(now, events=[])
    assert "connect" in W.brief_text(now, events=None, calendar_note="Calendar connect nahi hai.")


def test_brief_due():
    d = dt.datetime(2026, 12, 21, 8, 29)
    assert not W.brief_due(d, "08:30", "")
    assert W.brief_due(d.replace(minute=31), "08:30", "")
    assert not W.brief_due(d.replace(minute=31), "08:30", "2026-12-21")
    assert not W.brief_due(d.replace(hour=13), "08:30", "")  # missed the morning: no brief at 1 PM
    assert not W.brief_due(d, "", "")


def test_valid_time():
    assert W.valid_time("8:30") == "08:30" and W.valid_time("7") == "07:00" and W.valid_time("off") == ""
    assert W.valid_time("25:00") == "" and W.valid_time("8.15") == "08:15"


def test_quiet_event():
    d = dt.datetime
    ev = [("GATE Sunday Mock Test (3 hrs)", d(2026, 12, 21, 9, 30), d(2026, 12, 21, 12, 30)),
          ("Sanchit se baat karna", d(2026, 12, 21, 8, 0), d(2026, 12, 21, 13, 0))]
    assert W.quiet_event(ev, d(2026, 12, 21, 9, 5)) == "GATE Sunday Mock Test (3 hrs)"  # 25 min before
    assert W.quiet_event(ev, d(2026, 12, 21, 12, 0)) == "GATE Sunday Mock Test (3 hrs)"
    assert W.quiet_event(ev, d(2026, 12, 21, 8, 50)) == ""
    assert W.quiet_event(ev, d(2026, 12, 21, 12, 30)) == ""
    assert W.quiet_event([("Project review", d(2026, 12, 21, 9), d(2026, 12, 21, 10))], d(2026, 12, 21, 9, 30)) == ""
