"""0.9 restart test caught a crash: OnInit logged "updated to 0.9" before init09() ran, and
home_line() touched an attribute that didn't exist yet. These calls must be safe before init09()."""
import sys
import types

try:
    import wx  # noqa: F401  (Windows CI has it)
except ImportError:  # Linux: app09 only needs wx at call time for these checks
    sys.modules["wx"] = types.SimpleNamespace(CallAfter=lambda f, *a, **k: f(*a, **k))

from windowsagent.app09 import App09  # noqa: E402


class Early(App09):
    shots_dir = ""
    settings_win = None

    class settings:
        voiceid_on = True
        telegram_on = False
        telegram_chat = 0

        @staticmethod
        def api_key(k):
            return None


def test_calls_before_init09_are_safe():
    a = Early()
    a.home_line("system", "✓ Update ho gaya")
    a.tick09()
    assert a.stop_ask() is False
    assert a.home_visible() is False
    assert a.voiceid_status() == ""
    assert a._voice_check() is None
    assert "taiyaar" in a.weather_reply()
    assert a.telegram_status() == "No bot token yet."
    a.reply_remote("x")
    a.remote_wait_note("confirm", "x")


def test_init09_is_called_before_windows_and_logs():
    src = open("windowsagent/gui.py", encoding="utf-8").read()
    on_init = src[src.index("    def OnInit(self):"):src.index("    # --- small helpers used by both UIs")]
    i = on_init.index("self.init09()")
    for later in ("self._after_update()", "self._welcome()", 'self.open_settings("welcome")', "self.fg_timer.Start("):
        assert i < on_init.index(later), later
