"""Instant commands (OpenUltron idea): common one-liners run at once with no AI call, so they are fast
and free. Anything with more than one part, or not matched exactly, goes to the Gemini loop instead.

parse(text) -> InstantAction | None is pure; InstantRunner.run(action) does it through a small
`system` object (WindowsSystem in gui.py, a fake in tests) and returns a short Hinglish reply,
or None when it can't (then the caller sends the text to the AI loop)."""
from __future__ import annotations

import datetime as dt
import re
import time
from dataclasses import dataclass, field
from typing import Callable, Protocol

from . import reminders, safety


@dataclass
class InstantAction:
    kind: str
    args: dict = field(default_factory=dict)


WAKE = re.compile(r"^(?:(?:hey|hi|ok|okay|hello)\s+)?(?:jarvis|jaarvis|jarwis)\b[\s,!.]*", re.I)
POLITE = re.compile(r"\b(please|plz|pls|zara|jara|jaldi|bhai|yaar|na)\b", re.I)
_DO = r"(?:\s+(?:karo|kar do|kardo|kar dijiye|karna|kijiye|do|de do))?"
_CONNECT = re.compile(r"\b(aur|and|then|phir|fir|pe|par|me|mein|main|in|on|se|ko|ka|ki|ke|search|likho|type|"
                      r"play|bhejo|send|with|for|about|baje|minute|ghante)\b")

SITES = {
    "youtube": "https://www.youtube.com", "google": "https://www.google.com", "gmail": "https://mail.google.com",
    "chatgpt": "https://chatgpt.com", "github": "https://github.com", "instagram": "https://www.instagram.com",
    "linkedin": "https://www.linkedin.com", "irctc": "https://www.irctc.co.in", "kaggle": "https://www.kaggle.com",
    "wikipedia": "https://www.wikipedia.org", "amazon": "https://www.amazon.in", "flipkart": "https://www.flipkart.com",
    "google maps": "https://maps.google.com", "maps": "https://maps.google.com",
    "ai studio": "https://aistudio.google.com", "whatsapp web": "https://web.whatsapp.com",
    "weather": "https://www.google.com/search?q=weather", "calendar": "https://calendar.google.com",
    "google calendar": "https://calendar.google.com", "news": "https://news.google.com", "drive": "https://drive.google.com",
}
_DOMAIN = re.compile(r"^[a-z0-9-]+(\.[a-z0-9-]+)+(/\S*)?$")


def normalize(text: str) -> str:
    t = (text or "").strip()
    t = WAKE.sub("", t)
    t = t.lower().replace("’", "'")
    t = re.sub(r"[!?।]+", " ", t)
    t = re.sub(r"(?<!\d),(?!\d)", " aur ", t)  # "chrome, notepad and paint" -> list
    t = re.sub(r"\.+(?=\s|$)", " ", t)  # sentence dots, not the ones inside "irctc.co.in"
    t = POLITE.sub(" ", t)
    return " ".join(t.split())


def _names(s: str) -> list[str]:
    parts = re.split(r"\s*(?:,|\baur\b|\band\b|&|\+)\s*", s.strip())
    return [p.strip() for p in parts if p.strip()]


def _app_ok(name: str) -> bool:
    return 0 < len(name.split()) <= 4 and not _CONNECT.search(name)


_P: list[tuple[re.Pattern, Callable[[re.Match], InstantAction | None]]] = []


def rule(pattern: str):
    def deco(fn):
        _P.append((re.compile(pattern), fn))
        return fn
    return deco


_VOL = r"(?:volume|awaaz|awaz|aawaz|aawaaz|awaj|sound)"


@rule(rf"(?:set )?(?:the )?{_VOL}\s*(?:to|at|ko)?\s*(\d{{1,3}})\s*(?:%|percent|pe|par)?{_DO}(?:\s+(?:set karo|rakho))?")
def _vol_set(m):
    n = int(m.group(1))
    return InstantAction("volume_set", {"level": n}) if 0 <= n <= 100 else None


@rule(rf"{_VOL}\s*(?:up|badhao|badhaao|badha do|tez karo|tez kar do|zyada karo|jyada karo|increase karo|increase|"
      r"bada karo|upar karo)|(?:increase|raise|turn up)(?: the)? (?:volume|sound)|louder")
def _vol_up(m):
    return InstantAction("volume_up")


@rule(rf"{_VOL}\s*(?:down|kam karo|kam kar do|ghatao|ghata do|dheere karo|dhima karo|decrease karo|decrease|"
      r"neeche karo|kam)|(?:decrease|lower|reduce|turn down)(?: the)? (?:volume|sound)|quieter")
def _vol_down(m):
    return InstantAction("volume_down")


@rule(rf"(?:un)?mute(?: the)?(?: sound| audio| volume)?{_DO}|{_VOL} (?:band|chalu|on|off){_DO}")
def _mute(m):
    return InstantAction("mute")


@rule(r"(?:play|pause|resume)(?: (?:music|song|gaana|gana|video))?{d}|(?:music|song|gaana|gana|video) "
      r"(?:play|pause|roko|rok do|chalao|chala do|resume)(?: karo| kar do)?|(?:play|pause) (?:music|song)".format(d=_DO))
def _playpause(m):
    return InstantAction("media", {"key": "playpause"})


@rule(r"next|next (?:song|track|video)|agla (?:gaana|gana|song|video)|skip(?: (?:song|track))?|"
      r"(?:next|agla) (?:gaana|gana|song)? ?(?:chalao|lagao|karo)")
def _next(m):
    return InstantAction("media", {"key": "nexttrack"})


@rule(r"previous|prev|previous (?:song|track|video)|pichla (?:gaana|gana|song|video)(?: chalao| lagao)?")
def _prev(m):
    return InstantAction("media", {"key": "prevtrack"})


@rule(rf"(?:set )?(?:the )?(?:screen )?(?:brightness|roshni)\s*(?:to|at|ko)?\s*(\d{{1,3}})\s*(?:%|percent)?{_DO}"
      r"(?:\s+(?:set karo|rakho))?")
def _bright(m):
    n = int(m.group(1))
    return InstantAction("brightness", {"level": n}) if 0 <= n <= 100 else None


@rule(r"lock(?: the)? (?:pc|laptop|computer|screen)|(?:pc|laptop|computer|screen) (?:lock|lock karo|lock kar do)|"
      r"lock karo|lock kar do")
def _lock(m):
    return InstantAction("lock")


@rule(r"what(?:'?s| is) the time|time kya (?:hai|hua|ho gaya)|kitne baje (?:hain|hai|hue|gaye)|kya time (?:hai|hua)|"
      r"time batao|samay kya hai|abhi kya time (?:hai|hua)|abhi kitne baje (?:hain|hai)|time")
def _time(m):
    return InstantAction("time")


@rule(r"what(?:'?s| is) (?:the )?date(?: today)?|aaj (?:ki )?(?:date|tareekh|tarikh)(?: kya hai)?|aaj kya date hai|"
      r"aaj kaunsa din hai|aaj kya din hai|what day is (?:it )?today|date batao|date")
def _date(m):
    return InstantAction("date")


@rule(r"(?:scroll(?: down)?|neeche scroll|niche scroll|scroll neeche|scroll niche|neeche jao|niche jao|page down)"
      r"(?: karo| kar do)?")
def _sdown(m):
    return InstantAction("scroll", {"direction": "down"})


@rule(r"(?:scroll up|upar scroll|oopar scroll|scroll upar|upar jao|oopar jao|page up)(?: karo| kar do)?")
def _sup(m):
    return InstantAction("scroll", {"direction": "up"})


@rule(r"thoda aur|aur thoda|thoda or|aur neeche|aur niche|aur upar|(?:aur|or|more|bas thoda aur)|"
      r"thoda aur (?:neeche|niche|upar|oopar)")
def _more(m):
    t = m.group(0)
    return InstantAction("more", {"hint": "up" if ("upar" in t or "oopar" in t) else ("down" if ("neeche" in t or "niche" in t) else "")})


@rule(r"(?:again|once more|one more time|repeat(?: that| it)?|phir se|fir se|phirse|firse|dobara|dubara|"
      r"ek baar aur|ek bar aur|ek baar phir|ek baar fir|wahi phir se|wapas se)(?: karo| kar do)?")
def _again(m):
    return InstantAction("again")


@rule(r"swap(?: sides| windows)?|swap (?:karo|kar do)|(?:jagah|side|sides) badlo|(?:jagah|side|sides) badal do")
def _swap(m):
    return InstantAction("swap")


@rule(r"undo(?: last)? layout|layout undo(?: karo| kar do)?|pehle jaisa(?: karo| kar do)?|windows pehle jaisi(?: karo| kar do)?")
def _undo(m):
    return InstantAction("undo_layout")


@rule(r"(?:side by side|side-by-side)\s+(.+)|(.+?)\s+(?:ko\s+)?(?:side by side|side-by-side)"
      r"(?:\s+(?:laga do|lagao|laga|karo|kar do|rakho|set karo|khol do))?")
def _sbs(m):
    names = _names(m.group(1) or m.group(2))
    names = [re.sub(r"^(?:put|place|arrange)\s+", "", n) for n in names]
    if len(names) == 2 and all(_app_ok(n) for n in names):
        return InstantAction("layout", {"kind": "side_by_side", "names": names})
    return None


@rule(r"tile\s+(.+)|(.+?)\s+(?:ko\s+)?tile(?:\s+(?:karo|kar do|lagao))?")
def _tile(m):
    raw = (m.group(1) or m.group(2)).strip()
    if re.fullmatch(r"(?:all |sab |saari |sari )?(?:windows|khidkiyan)", raw):
        return InstantAction("layout", {"kind": "tile", "names": [], "all": True})
    names = _names(raw)
    if 2 <= len(names) <= 4 and all(_app_ok(n) for n in names):
        return InstantAction("layout", {"kind": "tile", "names": names})
    return None


@rule(r"(.+?)\s+(?:ko\s+)?(left|right|baayein|bayen|baye|daayein|dayen|daye)(?:\s+side)?(?:\s+(?:mein|me|pe|par))?"
      r"(?:\s+(?:laga do|lagao|karo|kar do|rakho|bhejo))?")
def _side(m):
    name = re.sub(r"^(?:move|put|snap)\s+", "", m.group(1)).strip()
    if name in ("scroll", "swipe") or not _app_ok(name):
        return None
    kind = "left" if m.group(2) in ("left", "baayein", "bayen", "baye") else "right"
    return InstantAction("layout", {"kind": kind, "names": [name]})


@rule(r"(?:maximize|maximise)\s+(.+)|(.+?)\s+(?:ko\s+)?(?:maximize|maximise|full screen|fullscreen)(?:\s+(?:karo|kar do))?")
def _max(m):
    name = (m.group(1) or m.group(2)).strip()
    return InstantAction("layout", {"kind": "maximize", "names": [name]}) if _app_ok(name) else None


@rule(r"(?:ye|yeh|yah|ye sab) (?:mujhe |main |mai )?pata hai[:\- ]+(.+)|(?:mujhe|main|mai) (.+?) (?:pata hai|aata hai|jaanta hu|janta hu|jaanta hoon|janta hoon)|"
      r"i (?:already )?know (.+?)(?: well| already)?|(?:skip|no need to explain) (?:the )?basics(?: of)? (.+)")
def _known(m):  # 1.0: "mujhe python aata hai" -> a topic he already knows
    topic = next((g for g in m.groups() if g), "").strip(" .!?")
    topic = re.sub(r"^(?:ki |ke |ka |that |about )", "", topic)
    if not topic or len(topic) > 40 or re.search(r"\b(kya|kaise|kab|kahan|kyun|kaun|what|how|where|when|why)\b", topic):
        return None
    return InstantAction("known_add", {"topic": topic})


@rule(r"(?:mera |my )?phone (?:ki )?(?:screen )?(?:dikhao|dikha do|laptop pe dikhao|mirror karo|mirror)|"
      r"(?:mirror|show) (?:my )?phone(?: screen)?(?: on (?:the )?laptop)?|scrcpy(?: kholo| chalao| open)?")
def _phone_mirror(m):  # 1.0: scrcpy (Apache-2.0) shows the phone's screen on the laptop
    return InstantAction("phone_mirror", {})


@rule(r"(?:yaad rakhna|yaad rakho|yaad rakh lo|remember(?: that)?)\s*[:\-]?\s+(.+)|(.+?)\s+yaad rakh(?:na|o|lo)(?: ki)?")
def _remember(m):
    note = (m.group(1) or m.group(2)).strip()
    return InstantAction("remember", {"note": note}) if len(note) > 2 else None


@rule(r"(?:aaj|today|kal|tomorrow)(?:'s| ka| ki| ke)? (?:schedule|calendar|meetings?|plan|events?)(?: (?:kya hai|batao|dikhao|bolo))?|"
      r"(?:aaj|kal) (?:calendar mein|ke liye|ka) kya (?:hai|plan hai)|what(?:'s| is) on my calendar(?: (?:today|tomorrow))?|"
      r"(?:my )?(?:schedule|calendar|agenda)(?: for)? (?:today|tomorrow)|(?:schedule|calendar) (?:dikhao|batao)")
def _cal_read(m):
    return InstantAction("calendar_read", {"day": 1 if re.search(r"\b(kal|tomorrow)\b", m.group(0)) else 0})


@rule(r"(?:google |search |google pe |google par )?(.+?) (?:google karo|google pe search karo|google par search karo|search karo|dhundo|dhoondo)|"
      r"(?:google|search)(?: for)? (.+?)(?: on google)?")
def _google(m):
    q = (m.group(1) or m.group(2) or "").strip()
    if not q or q in ("karo", "kar do") or re.match(r"^(youtube|yt)\b", q):
        return None
    q = re.sub(r"^(?:(?:google|youtube) )?(?:pe|par|mein|me) ", "", q)
    if re.search(r"\b(kholo|khol|open|chalao|bhejo|likho|karo)\b", q):
        return None
    return InstantAction("search", {"site": "google", "q": q}) if 0 < len(q) <= 80 else None


@rule(r"(?:aaj ka |abhi ka |kal ka )?(?:mausam|weather|temperature|temp)(?: kaisa hai| kya hai| batao| bata| btao| today| now| outside)*|"
      r"(?:how is|what is|whats|what's) the weather(?: today| now| outside)?|bahar kitni (?:thand|garmi) hai")
def _weather(m):
    return InstantAction("weather", {})


@rule(r"(?:good morning(?: rovy| friday)?|(?:aaj ka |morning |mera )?brief(?: do| batao| sunao| dikhao)?|aaj ka plan(?: batao| kya hai)?|"
      r"aaj kya hai|daily brief|morning brief(?: do| sunao)?)")
def _brief(m):
    return InstantAction("brief", {})


@rule(r"(?:youtube|yt) (?:pe|par|mein|me) (.+?) (?:search karo|dhundo|dhoondo|search)|search (.+?) on youtube")
def _yt(m):
    q = (m.group(1) or m.group(2)).strip()
    return InstantAction("search", {"site": "youtube", "q": q}) if q else None


@rule(r"(?:screenshot|screen ?shot|ss)(?: lo| le lo| leke rakho| save karo)?|take (?:a )?screenshot")
def _shot(m):
    return InstantAction("keys", {"combo": "win+printscreen", "say": "Screenshot Pictures > Screenshots mein save ho gaya.", "focus": False})


@rule(r"(?:desktop dikhao|show desktop|sab minimize(?: karo| kar do)?|minimize all|saari windows chhota karo)")
def _desktop(m):
    return InstantAction("keys", {"combo": "win+d", "say": "Desktop dikha diya.", "focus": False})


@rule(r"(?:naya tab|new tab)(?: kholo| khol do| open karo)?|open (?:a )?new tab")
def _newtab(m):
    return InstantAction("keys", {"combo": "ctrl+t", "say": "Naya tab khol diya.", "focus": True})


@rule(r"(?:tab band karo|tab band kar do|close (?:the )?tab|ye tab band karo)")
def _closetab(m):
    return InstantAction("keys", {"combo": "ctrl+w", "say": "Tab band kar diya (wapas chahiye toh: closed tab wapas lao).", "focus": True})


@rule(r"(?:closed tab wapas lao|reopen (?:closed )?tab|band tab wapas kholo)")
def _reopentab(m):
    return InstantAction("keys", {"combo": "ctrl+shift+t", "say": "Band tab wapas khol diya.", "focus": True})


@rule(r"(?:refresh|reload)(?: karo| kar do| page)?|page refresh(?: karo)?")
def _refresh(m):
    return InstantAction("keys", {"combo": "f5", "say": "Refresh kar diya.", "focus": True})


@rule(r"(?:go back|back jao|pichle page pe jao|pichla page)")
def _back(m):
    return InstantAction("keys", {"combo": "alt+left", "say": "Pichle page pe gaya.", "focus": True})


@rule(r"(?:task manager)(?: kholo| khol do| open karo)?|open task manager")
def _taskmgr(m):
    return InstantAction("keys", {"combo": "ctrl+shift+esc", "say": "Task Manager khol diya.", "focus": False})


_SETTINGS = {"wifi": "ms-settings:network-wifi", "wi-fi": "ms-settings:network-wifi", "bluetooth": "ms-settings:bluetooth",
             "display": "ms-settings:display", "sound": "ms-settings:sound", "battery": "ms-settings:batterysaver",
             "update": "ms-settings:windowsupdate", "windows update": "ms-settings:windowsupdate",
             "apps": "ms-settings:appsfeatures", "storage": "ms-settings:storagesense", "mic": "ms-settings:privacy-microphone",
             "microphone": "ms-settings:privacy-microphone", "notification": "ms-settings:notifications",
             "notifications": "ms-settings:notifications", "network": "ms-settings:network-status"}


@rule(r"(wifi|wi-fi|bluetooth|display|sound|battery|windows update|update|apps|storage|mic|microphone|notifications?|network) "
      r"settings?(?: kholo| khol do| open karo| dikhao)?|open (wifi|wi-fi|bluetooth|display|sound|battery|update|storage|network) settings")
def _settings(m):
    k = m.group(1) or m.group(2)
    return InstantAction("uri", {"uri": _SETTINGS[k], "say": f"{k} settings khol di."})


@rule(r"(?:battery|charging) (?:kitni|kitna|status|level)(?: hai| bachi hai| bacha hai)?|how much battery(?: is left)?|battery kitni bachi")
def _battery(m):
    return InstantAction("battery")


@rule(r"(\d{1,3}) (?:min|mins|minute|minutes|ghante|ghanta|hour|hours) ka timer(?: lagao| laga do| set karo)?|"
      r"(?:set )?(?:a )?timer (?:for )?(\d{1,3}) (?:min|mins|minute|minutes|ghante|ghanta|hour|hours)(?: ka)?(?: lagao| laga do)?")
def _timer(m):
    n = int(m.group(1) or m.group(2))
    hours = bool(re.search(r"ghant|hour", m.group(0)))
    return InstantAction("timer", {"minutes": n * 60 if hours else n}) if n > 0 else None

_W = r"(?:(?:ye|yeh|is|iss|this|the|current) )?window"


@rule(r"(?:drawing|drawings|nishaan|nishan|markings?) (?:hatao|hata do|mitao|mita do|clear karo|saaf karo)|clear (?:the )?drawings?|"
      r"screen (?:saaf|clear) (?:karo|kar do)")
def _clear_drawing(m):
    return InstantAction("clear_drawing")
_BIG = r"(?:bada|badha|bade|badi|badhao|bigger|larger)"
_SMALL = r"(?:chhota|chota|chhoti|choti|smaller)"


@rule(rf"(?:text|font|zoom|page|screen ka text|likhai) {_BIG}(?: karo| kar do)?|zoom in(?: karo)?|make (?:the )?text bigger")
def _zoom_in(m):
    return InstantAction("keys", {"combo": "ctrl+plus", "say": "Text bada kar diya.", "focus": True})


@rule(rf"(?:text|font|zoom|page|likhai) {_SMALL}(?: karo| kar do)?|zoom out(?: karo)?|make (?:the )?text smaller")
def _zoom_out(m):
    return InstantAction("keys", {"combo": "ctrl+minus", "say": "Text chhota kar diya.", "focus": True})


@rule(r"(?:zoom reset|reset zoom|text normal(?: karo| kar do)?|zoom normal(?: karo| kar do)?|normal size(?: karo)?)")
def _zoom_reset(m):
    return InstantAction("keys", {"combo": "ctrl+0", "say": "Zoom normal kar diya.", "focus": True})


@rule(rf"(?:{_W} (?:ka|ki) )?(?:screenshot|ss)(?: (?:of )?{_W})(?: lo| le lo| leke kholo| lo aur kholo| save karo)?|"
      rf"{_W} (?:ka|ki) (?:screenshot|ss)(?: lo| le lo| leke kholo| lo aur kholo| save karo)?")
def _window_shot(m):
    return InstantAction("window_shot")


@rule(r"(.+?) (?:ko )?(?:grid mein|grid me|grid main|in a grid|in grid|alag alag windows? (?:mein|me)|"
      r"alag windows? (?:mein|me)|separate windows? (?:mein|me)|in separate windows)(?: kholo| khol do| open karo| lagao| laga do)?|"
      r"open (.+?) (?:in a grid|in grid|in separate windows)")
def _grid(m):
    raw = re.sub(r"^(?:open|kholo)\s+", "", (m.group(1) or m.group(2)).strip())
    names = _names(raw)
    if not 2 <= len(names) <= 4:
        return None
    urls = []
    for n in names:
        n = re.sub(r"^(?:google )?(weather|mausam)$", "weather", n)
        if n in SITES:
            urls.append(SITES[n])
        elif _DOMAIN.match(n):
            urls.append("https://" + n)
        else:
            return None
    return InstantAction("grid", {"urls": urls})


@rule(r"move (?:(.+?) )?to (?:the )?(?:other|next|second) (?:screen|monitor|display)|"
      r"(?:(.+?) (?:ko )?)?(?:dusri|doosri|dusre|doosre|other|next|second|agli) (?:screen|monitor|display)"
      r"(?: (?:pe|par|mein|me|on))?(?: (?:bhejo|bhej do|le jao|daalo|daal do|move karo|karo|shift karo))?")
def _monitor(m):
    name = (m.group(1) or m.group(2) or "").strip()
    return InstantAction("window", {"action": "next_monitor", "name": name}) if not name or _app_ok(name) else None


@rule(r"(?:(.+?) (?:ko )?)?(?:minimize|minimise|neeche kar do|chhupa do|hide)(?: karo| kar do)?|minimize (.+)")
def _minimize(m):
    name = (m.group(1) or m.group(2) or "").strip()
    if name in ("sab", "all", "saari windows", "sab windows"):
        return None
    return InstantAction("window", {"action": "minimize", "name": name}) if not name or _app_ok(name) else None


@rule(r"(?:(.+?) (?:ko |wali )?)?(?:window )?(?:wapas lao|wapas le aao|wapas kholo|restore(?: karo| kar do)?)|restore (.+)")
def _restore(m):
    name = (m.group(1) or m.group(2) or "").strip()
    return InstantAction("window", {"action": "restore", "name": name}) if not name or _app_ok(name) else None


@rule(rf"{_W} (?:band karo|band kar do|close karo|close kar do)|close (?:this |the )?window|"
      r"(.+?) (?:ki |wali )?window (?:band karo|band kar do|close karo|close kar do)|(.+?) (?:band karo|band kar do|close karo|close kar do)")
def _close(m):
    name = (m.group(1) or m.group(2) or "").strip()
    if name in ("tab", "ye tab", "volume", "awaaz", "wifi", "bluetooth", "laptop", "pc", "computer", "music", "gaana", "sound"):
        return None
    return InstantAction("window", {"action": "close", "name": name}) if not name or _app_ok(name) else None


@rule(r"(?:open|start|launch)\s+(.+)|(.+?)\s+(?:kholo|khol do|kholiye|kholna|open karo|open kar do|open|chalu karo|"
      r"start karo|launch karo)")
def _open(m):
    name = (m.group(1) or m.group(2)).strip()
    return InstantAction("open", {"name": name}) if _app_ok(name) or name in SITES else None


# 1.0.1: greetings and thanks get a reply at once, with no AI call (the "hi" that took minutes on 23 Dec)
_SMALL = [
    ("greet", re.compile(r"(?:hi+|hello+|hey+|helo|hlo|namaste|namaskar|ram ram|jai shree krishna|salaam|"
                         r"good (?:morning|afternoon|evening)|gm|suprabhat)(?: (?:friday|rovy|dost|ji|sir))?")),
    ("thanks", re.compile(r"(?:thanks?|thank you|thank u|thx|ty|shukriya|dhanyavaad|dhanyawad|bahut badhiya|"
                          r"badhiya|nice|great|awesome|perfect|good job|well done)(?: (?:friday|rovy|dost|ji|sir))?")),
    ("how", re.compile(r"(?:kaise ho|kaisa hai|kya haal hai|kya haal|how are you|how r u|sab theek|sab badhiya)"
                       r"(?: (?:friday|rovy|dost|ji|sir))?")),
    ("ack", re.compile(r"(?:ok|okay|okk+|theek hai|thik hai|accha|achha|acha|hmm+|haan theek|cool|done)")),
    ("bye", re.compile(r"(?:bye|bye bye|good night|gn|alvida|chalo bye|tata|see you)(?: (?:friday|rovy|dost|ji|sir))?")),
]


def smalltalk(t: str) -> str | None:
    """Kind of small talk for an already-normalized line, or None."""
    t = " ".join(re.sub(r"[^\w\s]", " ", t).split())
    for kind, pat in _SMALL:
        if pat.fullmatch(t):
            return kind
    return None


def smalltalk_reply(kind: str, now: dt.datetime | None = None) -> str:
    h = (now or dt.datetime.now()).hour
    part = "Good morning" if 4 <= h < 12 else ("Good afternoon" if 12 <= h < 17 else "Good evening")
    return {
        "greet": f"{part}! Bolo, kya karna hai?",
        "thanks": "Koi baat nahi! Aur kuch?",
        "how": "Main badhiya, tum batao. Kya karna hai?",
        "ack": "👍",
        "bye": "Theek hai, bye! Zaroorat ho toh Alt+Space dabao ya \"friday\" bolo.",
    }.get(kind, "Haan, bolo?")


def parse(text: str, now: dt.datetime | None = None) -> InstantAction | None:
    """Instant command for the text, else small talk (1.0.1), else None."""
    a = _parse(text, now)
    if a is not None:
        return a
    t = normalize(text)
    small = smalltalk(t) if t and len(t) <= 120 else None
    return InstantAction("smalltalk", {"kind": small}) if small else None


def _parse(text: str, now: dt.datetime | None = None) -> InstantAction | None:
    t = normalize(text)
    if not t or len(t) > 120:
        return None
    if re.search(r"\bcalendar\b", t) and re.search(r"\b(daal|dal|add|bana|banao|laga|lagao|set|rakh|rakho|schedule|block)\b", t):
        r = reminders.parse_when(t, now or dt.datetime.now(), daytime=True)
        if r and not re.search(r"\b(aur|and|then|phir)\b.*\b(kholo|open|search|bhejo|mail)\b", t):
            dur = 30
            dm = re.search(r"(\d{1,3})\s*(ghante|ghanta|hour|hours|hr|min|mins|minute|minutes)\s*(?:ka|ki|ke|long)?", t[:r[1][0]] + " " + t[r[1][1]:])
            if dm and not re.search(r"\b(baad|later)\b", dm.group(0)):
                dur = int(dm.group(1)) * (60 if dm.group(2).startswith(("gh", "h")) else 1)
            rest = t[:r[1][0]] + " | " + t[r[1][1]:]
            if dm:
                rest = rest.replace(dm.group(0), " ")
            rest = re.sub(r"\b(google |mere |my )?calendar\b|\b(mein|me|main|pe|par|in|to|on)\b|\b(daal|dal|add|bana|banao|laga|lagao|set|"
                          r"rakh|rakho|schedule|block|do|dena|de|karo|kar|event|meeting ka|ka|ki|ke|ek|a|an)\b", " ", rest)
            title = " ".join(w for w in rest.replace("|", " ").split() if w not in ("baje", "bje", "at", "for"))
            if title and 0 < dur <= 600:
                return InstantAction("calendar_add", {"title": title[:80], "start": r[0].isoformat(), "minutes": dur})
        return None
    if re.search(r"\b(remind|yaad dila|yaad dilana|reminder)\b", t):
        r = reminders.parse_when(t, now or dt.datetime.now())
        if r and not re.search(r"\b(aur|and|then|phir)\b.*\b(kholo|open|search|bhejo)\b", t):
            what = reminders.clean_text(t, r[1])
            what = re.sub(r"\b(remind|reminder|yaad dila\w*|yaad)\b", " ", what)
            return InstantAction("reminder", {"when": r[0].isoformat(), "text": " ".join(what.split()) or "Reminder"})
        return None
    for pat, fn in _P:
        m = pat.fullmatch(t)
        if m:
            a = fn(m)
            if a is not None:
                return a
    return None


# ---------------------------------------------------------------------- runner

class System(Protocol):
    def media_key(self, key: str, times: int = 1) -> bool: ...
    def set_brightness(self, level: int) -> bool: ...
    def lock(self) -> bool: ...
    def scroll(self, direction: str) -> bool: ...
    def find_app(self, name: str): ...
    def launch(self, app) -> bool: ...
    def open_url(self, url: str) -> bool: ...
    def top_windows(self, n: int) -> list[int]: ...
    def keys(self, combo: str, focus_target: bool) -> bool: ...
    def open_uri(self, uri: str) -> bool: ...
    def battery(self) -> tuple[int, bool] | None: ...  # (percent, charging)
    def open_new_window(self, url: str) -> bool: ...  # the URL in a new browser window
    def window_screenshot(self) -> str | None: ...  # saves the front window as a PNG, returns its path
    def open_file(self, path: str) -> bool: ...
    def clear_drawing(self) -> None: ...


class InstantRunner:
    def __init__(self, system: System, arranger=None, memory=None, reminder_store=None,
                 now: Callable[[], dt.datetime] = dt.datetime.now, calendar=None,
                 confirm: Callable[[str], bool] = lambda q: False,
                 sleep: Callable[[float], None] = time.sleep, clock: Callable[[], float] = time.monotonic):
        self.sys, self.arranger, self.memory, self.reminders, self.now = system, arranger, memory, reminder_store, now
        self.calendar, self.confirm = calendar, confirm
        self.weather: Callable[[], str] | None = None  # 0.9 (set by the app)
        self.brief: Callable[[], str] | None = None
        self.hooks: dict[str, Callable[[dict], str | None]] = {}  # 1.0: actions the app answers (known_add, phone_mirror)
        self.sleep, self.clock = sleep, clock
        self.last_scroll = ""
        self.last_repeat: tuple[InstantAction, float] | None = None  # 0.10: "again" / "thoda aur"

    # 0.10 (Freefall's instant "again"): small commands that make sense to do once more
    REPEAT_WINDOW = 30.0
    REPEATABLE_KEYS = {"ctrl+plus", "ctrl+minus", "alt+left", "f5", "ctrl+tab", "ctrl+shift+tab"}

    def _repeatable(self, a: InstantAction) -> bool:
        if a.kind in ("scroll", "volume_up", "volume_down"):
            return True
        if a.kind == "media":
            return a.args.get("key") in ("nexttrack", "prevtrack")
        return a.kind == "keys" and a.args.get("combo") in self.REPEATABLE_KEYS

    def _recent(self) -> InstantAction | None:
        if self.last_repeat and 0 <= self.clock() - self.last_repeat[1] <= self.REPEAT_WINDOW:
            return self.last_repeat[0]
        return None

    def run(self, a: InstantAction) -> str | None:
        if a.kind == "again":
            prev = self._recent()
            if prev is None:
                return "Dobara kya karun? Pichle 30 second mein koi chhota kaam (scroll, volume, gaana, zoom) nahi hua."
            reply = self._run(prev)
            return ("Phir se: " + reply) if reply else reply
        if a.kind == "more" and not a.args.get("hint"):
            prev = self._recent()
            if prev is not None and prev.kind != "scroll":
                reply = self._run(prev)
                return ("Thoda aur: " + reply) if reply else reply
        return self._run(a)

    def _run(self, a: InstantAction) -> str | None:
        reply = self._run1(a)
        if reply is not None and self._repeatable(a):
            self.last_repeat = (a, self.clock())
        elif reply is not None and a.kind == "more":
            self.last_repeat = (InstantAction("scroll", {"direction": self.last_scroll}), self.clock())
        return reply

    def _run1(self, a: InstantAction) -> str | None:
        k, g = a.kind, a.args
        if k == "smalltalk":
            return smalltalk_reply(g.get("kind", ""))
        if k in self.hooks:
            return self.hooks[k](g)
        if k == "weather":
            return self.weather() if self.weather else None
        if k == "brief":
            return self.brief() if self.brief else None
        if k == "volume_up":
            self.sys.media_key("volumeup", 5)
            return "Volume badha diya."
        if k == "volume_down":
            self.sys.media_key("volumedown", 5)
            return "Volume kam kar diya."
        if k == "volume_set":
            self.sys.media_key("volumedown", 50)  # each press is 2%; to zero first
            if g["level"]:
                self.sys.media_key("volumeup", round(g["level"] / 2))
            return f"Volume {g['level']}% kar diya."
        if k == "mute":
            self.sys.media_key("volumemute")
            return "Mute on/off kar diya."
        if k == "media":
            self.sys.media_key(g["key"])
            return {"playpause": "Play/pause kar diya.", "nexttrack": "Agla gaana.", "prevtrack": "Pichla gaana."}[g["key"]]
        if k == "brightness":
            ok = self.sys.set_brightness(g["level"])
            return f"Brightness {g['level']}% kar di." if ok else "Is screen ki brightness main set nahi kar paaya (external monitor pe ye nahi chalta)."
        if k == "lock":
            self.sys.lock()
            return "Laptop lock kar diya."
        if k == "time":
            return "Abhi " + self.now().strftime("%I:%M %p").lstrip("0") + " hue hain."
        if k == "date":
            return "Aaj " + self.now().strftime("%A, %d %b %Y") + " hai."
        if k == "scroll":
            self.last_scroll = g["direction"]
            self.sys.scroll(g["direction"])
            return "Neeche scroll kiya." if g["direction"] == "down" else "Upar scroll kiya."
        if k == "more":
            d = g.get("hint") or self.last_scroll
            if not d:
                return None
            self.last_scroll = d
            self.sys.scroll(d)
            return "Thoda aur."
        if k in ("layout", "swap", "undo_layout"):
            if self.arranger is None:
                return None
            if k == "swap":
                return self.arranger.swap()
            if k == "undo_layout":
                return self.arranger.undo()
            targets = self.sys.top_windows(4) if g.get("all") else g["names"]
            if g.get("all") and len(targets) < 2:
                return "Tile karne ke liye kam se kam 2 windows khuli honi chahiye."
            if not g.get("all") and g["kind"] in ("left", "right", "maximize"):
                if self.arranger.resolve(targets)[1]:
                    return None  # not an open app name: let the AI loop read it
            return self.arranger.arrange(targets, g["kind"])
        if k == "remember":
            if self.memory is None:
                return None
            return self.memory.add(g["note"])[1]
        if k == "reminder":
            if self.reminders is None:
                return None
            when = dt.datetime.fromisoformat(g["when"])
            self.reminders.add(g["text"], when)
            return f"Theek hai, {reminders.say_when(when, self.now())} pe yaad dilaunga: {g['text']}"
        if k == "keys":
            self.sys.keys(g["combo"], g.get("focus", True))
            return g["say"]
        if k == "uri":
            return g["say"] if self.sys.open_uri(g["uri"]) else None
        if k == "search":
            from urllib.parse import quote_plus
            base = ("https://www.youtube.com/results?search_query=" if g["site"] == "youtube"
                    else "https://www.google.com/search?q=")
            self.sys.open_url(base + quote_plus(g["q"]))
            return f"{'YouTube' if g['site'] == 'youtube' else 'Google'} pe \"{g['q']}\" search kar diya."
        if k == "window":
            if self.arranger is None:
                return None
            return self.arranger.window_action(g["action"], g.get("name", ""))
        if k == "grid":
            if self.arranger is None:
                return None
            for u in g["urls"]:
                if safety.is_hard_host(safety.host_of(u)):
                    return f"{safety.host_of(u)} banking/payment site hai, use tum khud kholo."
            return self.arranger.open_grid(self.sys.open_new_window, g["urls"], self.sleep, self.clock)
        if k == "clear_drawing":
            self.sys.clear_drawing()
            return "Drawing hata di."
        if k == "window_shot":
            path = self.sys.window_screenshot()
            if not path:
                return "Is window ka screenshot nahi le paaya."
            self.sys.open_file(path)
            return f"Screenshot save karke khol diya: {path}"
        if k == "battery":
            b = self.sys.battery()
            if not b:
                return "Battery ki info nahi mili (desktop PC?)."
            return f"Battery {b[0]}% hai" + (", charge ho rahi hai." if b[1] else ".")
        if k == "timer":
            if self.reminders is None:
                return None
            mins = g["minutes"]
            self.reminders.add(f"{mins} minute ka timer khatam", self.now() + dt.timedelta(minutes=mins))
            return f"{mins} minute ka timer laga diya."
        if k in ("calendar_read", "calendar_add"):
            return self._calendar(k, g)
        if k == "open":
            name = g["name"].strip()
            if safety.HARD_TITLE_WORDS.search(name):
                return f"{name} password/credential wala app hai, use tum khud kholo."
            url = SITES.get(name)
            if url is None and _DOMAIN.match(name):
                url = "https://" + name
            if url:
                host = safety.host_of(url)
                if safety.is_hard_host(host):
                    return f"{host} banking/payment site hai, use tum khud kholo."
                self.sys.open_url(url)
                return f"{name} khol diya."
            app = self.sys.find_app(name)
            if app is None:
                return None  # let the AI loop try (maybe it's a website or a typo)
            self.sys.launch(app)
            return f"{getattr(app, 'name', name)} khol diya."
        return None

    def _calendar(self, k: str, g: dict) -> str | None:
        from .gcal import CalendarError, day_range, summarize
        cal = self.calendar
        if cal is None or not cal.auth.connected:
            return "Google Calendar abhi connect nahi hai: Settings > Calendar > Connect."
        try:
            if k == "calendar_read":
                day = self.now().date() + dt.timedelta(days=g["day"])
                return summarize(cal.list(*day_range(day)), "Aaj" if g["day"] == 0 else "Kal")
            start = dt.datetime.fromisoformat(g["start"])
            end = start + dt.timedelta(minutes=g["minutes"])
            clash = cal.clashes(start, end)
            q = f'Calendar mein "{g["title"]}" banau? {start:%a %d %b, %I:%M %p}-{end:%I:%M %p}'
            if clash:
                q += "\nDhyan do, us time pe already: " + "; ".join(c.line() for c in clash[:3])
            if not self.confirm(q):
                return "Theek hai, calendar mein kuch nahi daala."
            ev = cal.create(g["title"], start, end)
            return f"Calendar mein daal diya: {ev.line()}."
        except CalendarError as e:
            return str(e)
