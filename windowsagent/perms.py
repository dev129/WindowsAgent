"""First start (0.7.0): what Windows allows today, so Friday can ask instead of assuming.

Microphone: Windows' own privacy switches ("Microphone access" and "Let desktop apps access your
microphone"). Friday can't turn them on; it shows their state and opens the Settings page.
Screen access is Friday's own consent (settings.screen_read / settings.screenshots)."""
from __future__ import annotations

import sys

MIC_KEY = r"Software\Microsoft\Windows\CurrentVersion\CapabilityAccessManager\ConsentStore\microphone"
MIC_PAGE = "ms-settings:privacy-microphone"


def _value(root, path: str) -> str | None:  # pragma: no cover - Windows
    import winreg
    try:
        with winreg.OpenKey(root, path) as k:
            return str(winreg.QueryValueEx(k, "Value")[0])
    except OSError:
        return None


def mic_state(read=None) -> str:
    """"on", "off" or "unknown". read(root_name, path) -> "Allow"/"Deny"/None (for tests)."""
    if read is None:
        if sys.platform != "win32":
            return "unknown"
        import winreg
        roots = {"HKLM": winreg.HKEY_LOCAL_MACHINE, "HKCU": winreg.HKEY_CURRENT_USER}
        read = lambda r, p: _value(roots[r], p)  # noqa: E731
    device = read("HKLM", MIC_KEY)          # "Microphone access" for this device
    apps = read("HKCU", MIC_KEY)            # "Microphone access" for this user
    desktop = read("HKCU", MIC_KEY + r"\NonPackaged")  # "Let desktop apps access your microphone"
    vals = [v for v in (device, apps, desktop) if v is not None]
    if any(v.lower() == "deny" for v in vals):
        return "off"
    if vals:
        return "on"
    return "unknown"


def open_mic_settings() -> bool:  # pragma: no cover - Windows
    import os
    try:
        os.startfile(MIC_PAGE)
        return True
    except OSError:
        return False


LANG_CHOICES = (("hinglish", "Hinglish", "\"Ho gaya, Chrome left mein hai.\""),
                ("english", "English (UK)", "\"Done. Chrome is on the left.\""),
                ("hindi", "Hindi", "\"हो गया, Chrome बाईं ओर है।\""),
                ("auto", "Auto", "Answers in whatever language you use"))
SCREEN_CHOICES = (("window", "Read the window I'm working in", "Button and text names only. Recommended."),
                  ("screenshots", "Read the window and send screenshots", "More accurate on charts and pictures; costs a bit more."),
                  ("off", "Not now", "Friday only does quick commands, files and Calendar; it won't work inside apps."))


def screen_choice(st) -> str:
    if not st.screen_read:
        return "off"
    return "screenshots" if st.screenshots else "window"


def apply_screen(st, choice: str) -> None:
    st.screen_read = choice != "off"
    st.screenshots = choice == "screenshots"


def welcome_state(st, step: int, mic: str) -> dict:
    return {"step": max(1, min(4, int(step))), "lang": st.reply_language, "mic": mic, "voice_on": st.voice_on,
            "screen": screen_choice(st),
            "langs": [{"v": v, "label": a, "sub": b} for v, a, b in LANG_CHOICES],
            "screens": [{"v": v, "label": a, "sub": b} for v, a, b in SCREEN_CHOICES]}
