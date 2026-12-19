"""Look of the chat window: light/dark palettes, chat bubbles as simple HTML (wx.html), status chip
colours. Pure functions, so they're tested without a screen."""
from __future__ import annotations

import html
import re

LIGHT = {
    "bg": "#F4F5F9", "panel": "#FFFFFF", "text": "#1F2328", "muted": "#6B7280", "border": "#E3E6EE",
    "user_bg": "#4F46E5", "user_text": "#FFFFFF", "agent_bg": "#FFFFFF", "agent_text": "#1F2328",
    "error_bg": "#FDECEC", "error_text": "#9B1C1C", "link": "#2563EB", "input_bg": "#FFFFFF",
}
DARK = {
    "bg": "#15171C", "panel": "#1D2027", "text": "#E7E9EE", "muted": "#9AA3B2", "border": "#2C313B",
    "user_bg": "#6366F1", "user_text": "#FFFFFF", "agent_bg": "#262A33", "agent_text": "#E7E9EE",
    "error_bg": "#4A1F25", "error_text": "#FFC9C9", "link": "#7DB3FF", "input_bg": "#232731",
}
# status chip: (light bg, dark bg, label)
STATES = {
    "ready": ("#16A34A", "#22C55E", "Ready"),
    "listening": ("#2563EB", "#3B82F6", "Sun raha hoon"),
    "thinking": ("#D97706", "#F59E0B", "Soch raha hoon"),
    "speaking": ("#7C3AED", "#A78BFA", "Bol raha hoon"),
    "working": ("#4F46E5", "#818CF8", "Kaam chalu"),
    "waiting": ("#EA580C", "#FB923C", "Tumhari baari"),
    "error": ("#DC2626", "#F87171", "Problem"),
}
_URL = re.compile(r"(https?://[^\s<>\"']+)")


def palette(theme: str, system_dark: bool) -> dict:
    dark = theme == "dark" or (theme == "auto" and system_dark)
    return dict(DARK if dark else LIGHT, dark=dark)


def chip(state: str, pal: dict) -> tuple[str, str]:
    light, dark, label = STATES.get(state, STATES["ready"])
    return (dark if pal.get("dark") else light), label


def voice_state(status_text: str) -> str:
    """VoiceController / Live status text -> chip state."""
    t = status_text.lower()
    if t.startswith(("sun raha", "aur kuch")):
        return "listening"
    if t.startswith(("samajh", "jud raha", "kar raha", "kaam chalu")):
        return "thinking"
    if t.startswith("bol raha"):
        return "speaking"
    return "ready"


def _body(text: str, pal: dict, color: str) -> str:
    t = html.escape(text.rstrip()).replace("\n", "<br>")
    t = _URL.sub(lambda m: f'<a href="{m.group(1)}"><font color="{pal["link"]}">{m.group(1)}</font></a>', t)
    return f'<font color="{color}">{t}</font>'


def message_html(kind: str, text: str, pal: dict) -> str:
    if kind == "user":
        return ('<table width="100%" cellspacing="0" cellpadding="3"><tr><td width="18%"></td><td align="right">'
                f'<table bgcolor="{pal["user_bg"]}" cellspacing="0" cellpadding="8"><tr><td>'
                f'{_body(text, pal, pal["user_text"])}</td></tr></table></td></tr></table>')
    if kind == "agent":
        return ('<table width="100%" cellspacing="0" cellpadding="3"><tr><td>'
                f'<table bgcolor="{pal["border"]}" cellspacing="0" cellpadding="1"><tr><td>'
                f'<table bgcolor="{pal["agent_bg"]}" cellspacing="0" cellpadding="8"><tr><td>'
                f'{_body(text, pal, pal["agent_text"])}</td></tr></table></td></tr></table>'
                '</td><td width="18%"></td></tr></table>')
    if kind == "error":
        return ('<table width="100%" cellspacing="0" cellpadding="3"><tr><td>'
                f'<table width="100%" bgcolor="{pal["error_bg"]}" cellspacing="0" cellpadding="7"><tr><td>'
                f'{_body("⚠ " + text, pal, pal["error_text"])}</td></tr></table></td></tr></table>')
    mark = "›" if kind == "action" else "·"
    return f'<p><font size="-1">{_body(mark + " " + text, pal, pal["muted"])}</font></p>'


def page_html(messages: list[tuple[str, str]], pal: dict) -> str:
    body = "".join(message_html(k, t, pal) for k, t in messages)
    return (f'<html><body bgcolor="{pal["bg"]}" text="{pal["text"]}" link="{pal["link"]}">'
            f'<font face="Segoe UI">{body}</font></body></html>')


def system_prefers_dark() -> bool:  # pragma: no cover - Windows registry
    try:
        import winreg
        k = r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, k) as key:
            return winreg.QueryValueEx(key, "AppsUseLightTheme")[0] == 0
    except OSError:
        return False
