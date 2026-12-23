"""Weather and the morning brief (0.9, OpenUltron idea). Weather comes from Open-Meteo, which needs
no key and gets only the city's coordinates. The brief puts together the date, the weather, today's
Calendar events and today's reminders in a few lines. Pure apart from `http_get`."""
from __future__ import annotations

import datetime as dt
import json
import urllib.parse
from dataclasses import dataclass
from typing import Callable

GEO = "https://geocoding-api.open-meteo.com/v1/search"
FORECAST = "https://api.open-meteo.com/v1/forecast"

# WMO weather codes -> Hinglish
CODES = {0: "saaf aasmaan", 1: "zyadatar saaf", 2: "thode baadal", 3: "baadal", 45: "kohra", 48: "kohra (paala)",
         51: "halki boonda-baandi", 53: "boonda-baandi", 55: "tez boonda-baandi", 56: "thandi boonda-baandi",
         57: "thandi boonda-baandi", 61: "halki baarish", 63: "baarish", 65: "tez baarish", 66: "thandi baarish",
         67: "tez thandi baarish", 71: "halki barf", 73: "barf", 75: "tez barf", 77: "barf ke daane",
         80: "halki bauchhar", 81: "bauchhar", 82: "tez bauchhar", 85: "barf ki bauchhar", 86: "tez barf ki bauchhar",
         95: "aandhi-toofan", 96: "toofan aur ole", 99: "tez toofan aur ole"}


@dataclass
class Place:
    name: str
    lat: float
    lon: float
    admin: str = ""


@dataclass
class Weather:
    place: str
    temp: float
    feels: float
    humidity: int
    wind: float
    code: int
    hi: float
    lo: float
    rain_pct: int

    @property
    def sky(self) -> str:
        return CODES.get(self.code, "mausam")

    def line(self) -> str:
        s = (f"{self.place} mein abhi {round(self.temp)}°C ({self.sky}), mehsoos {round(self.feels)}°C. "
             f"Aaj {round(self.hi)}° / {round(self.lo)}°")
        if self.rain_pct >= 30:
            s += f", baarish ka chance {self.rain_pct}%"
        return s + "."


def _get_json(get: Callable, url: str) -> dict:
    code, _, text = get(url)
    if code != 200:
        raise WeatherError(f"weather service error ({code or 'no internet'})")
    try:
        return json.loads(text)
    except ValueError as e:
        raise WeatherError("weather service sent something unexpected") from e


class WeatherError(Exception):
    pass


def geocode(city: str, get: Callable) -> Place:
    q = urllib.parse.urlencode({"name": city.strip(), "count": 1, "language": "en", "format": "json"})
    d = _get_json(get, f"{GEO}?{q}")
    r = (d.get("results") or [None])[0]
    if not r:
        raise WeatherError(f'"{city}" naam ki jagah nahi mili. Settings > Morning brief mein city check karo.')
    return Place(r.get("name", city), float(r["latitude"]), float(r["longitude"]), r.get("admin1", ""))


def forecast(p: Place, get: Callable) -> Weather:
    q = urllib.parse.urlencode({
        "latitude": f"{p.lat:.4f}", "longitude": f"{p.lon:.4f}", "timezone": "auto", "forecast_days": 1,
        "current": "temperature_2m,apparent_temperature,relative_humidity_2m,weather_code,wind_speed_10m",
        "daily": "temperature_2m_max,temperature_2m_min,precipitation_probability_max"})
    d = _get_json(get, f"{FORECAST}?{q}")
    c, day = d.get("current") or {}, d.get("daily") or {}

    def first(k, default=0):
        v = day.get(k) or [default]
        return v[0] if v[0] is not None else default
    return Weather(p.name, float(c.get("temperature_2m", 0)), float(c.get("apparent_temperature", c.get("temperature_2m", 0))),
                   int(c.get("relative_humidity_2m", 0)), float(c.get("wind_speed_10m", 0)), int(c.get("weather_code", 0)),
                   float(first("temperature_2m_max")), float(first("temperature_2m_min")),
                   int(first("precipitation_probability_max")))


class WeatherService:
    """Remembers the city's coordinates so each check is one request."""

    def __init__(self, city: Callable[[], str], get: Callable):
        self._city, self._get = city, get
        self._place: Place | None = None
        self._for = ""

    def now(self) -> Weather:
        city = (self._city() or "Jaipur").strip()
        if self._place is None or self._for != city.lower():
            self._place, self._for = geocode(city, self._get), city.lower()
        return forecast(self._place, self._get)


# ------------------------------------------------------------------ morning brief

DAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


def greeting(now: dt.datetime) -> str:
    h = now.hour
    return "Good morning" if h < 12 else ("Good afternoon" if h < 17 else "Good evening")


def brief_text(now: dt.datetime, name: str = "", weather: str = "", events: list[str] | None = None,
               calendar_note: str = "", reminders: list[str] | None = None) -> str:
    """The brief as short lines. `events` are already formatted lines; None means Calendar isn't connected."""
    who = f" {name}" if name else ""
    lines = [f"{greeting(now)}{who}! Aaj {DAYS[now.weekday()]}, {now.day} {now:%b}."]
    if weather:
        lines.append(weather)
    if events is None:
        if calendar_note:
            lines.append(calendar_note)
    elif events:
        lines.append(f"Calendar ({len(events)}): " + "; ".join(events[:5]) + (" …" if len(events) > 5 else ""))
    else:
        lines.append("Calendar mein aaj kuch nahi hai.")
    if reminders:
        lines.append("Reminders: " + "; ".join(reminders[:5]))
    return "\n".join(lines)


def brief_due(now: dt.datetime, at: str, last_day: str) -> bool:
    """True once a day, at or after the brief time (HH:MM), until 12:00 noon. `last_day` is the ISO
    date the brief last ran. If the laptop was off at that time, the brief comes when Friday starts."""
    try:
        h, m = (int(x) for x in at.split(":"))
    except (ValueError, AttributeError):
        return False
    if last_day == now.date().isoformat():
        return False
    start = now.replace(hour=h, minute=m, second=0, microsecond=0)
    return start <= now < now.replace(hour=12, minute=0, second=0, microsecond=0) or (h >= 12 and start <= now)


def valid_time(s: str) -> str:
    """'8:30' -> '08:30'; '' or 'off' -> ''."""
    s = (s or "").strip().lower()
    if s in ("", "off", "band"):
        return ""
    try:
        h, m = s.replace(".", ":").split(":") if (":" in s or "." in s) else (s, "0")
        h, m = int(h), int(m)
    except ValueError:
        return ""
    return f"{h:02d}:{m:02d}" if 0 <= h < 24 and 0 <= m < 60 else ""


# ------------------------------------------------------------------ quiet time (0.9)

import re as _re

QUIET_WORDS = _re.compile(r"\b(mock|test|exam|examination|gate|interview|viva|quiz|paper|pariksha)\b", _re.I)


def quiet_event(events, now: dt.datetime, before_min: int = 30) -> str:
    """events: (title, start, end) with aware datetimes. Returns the title of a test-like event that is
    under way or starts within `before_min` minutes ('' if none). Pure (tested)."""
    for title, start, end in events:
        if not title or start is None or end is None or not QUIET_WORDS.search(title):
            continue
        if start - dt.timedelta(minutes=before_min) <= now < end:
            return title
    return ""
