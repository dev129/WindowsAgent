"""UserGate: the agent thread waits here for you (hand-off, Allow/Deny, a reply). The UI presses."""
from __future__ import annotations

import threading
from typing import Callable

CONTINUE, SAFE_OVERRIDE, ALLOW, DENY, STOP, TIMEOUT, REPLY = (
    "continue", "safe", "allow", "deny", "stop", "timeout", "reply")

HANDOFF_TIMEOUT = 30 * 60
CONFIRM_TIMEOUT = 5 * 60
ASK_TIMEOUT = 30 * 60


class UserGate:
    def __init__(self, on_wait: Callable[[str, str, bool], None] | None = None,
                 on_done: Callable[[], None] | None = None):
        """on_wait(kind, message, soft) is called on the agent thread when a wait starts;
        kind is "handoff", "confirm", "admin" (a system action that then needs Windows' admin prompt;
        only a click or a typed answer counts, never a spoken "haan") or "ask". on_done() when it ends."""
        self.on_wait = on_wait or (lambda k, m, s: None)
        self.on_done = on_done or (lambda: None)
        self._cv = threading.Condition()
        self._answer: str | None = None
        self._text: str | None = None
        self.waiting: str | None = None  # current wait kind, for the UI
        # 1.0: a second way to answer an ordinary Allow card (PhoneBox on his phone). Returns "allow", "deny"
        # or None. Never used for admin cards: those need a click on the laptop and Windows' prompt.
        self.phone: Callable[[str], str | None] | None = None

    def _wait(self, kind: str, message: str, soft: bool, timeout: float, allowed: set[str]) -> tuple[str, str | None]:
        with self._cv:
            self._answer, self._text = None, None
            self.waiting = kind
            self.gen = getattr(self, "gen", 0) + 1
        self.on_wait(kind, message, soft)
        try:
            with self._cv:
                ok = self._cv.wait_for(lambda: self._answer in allowed or self._answer == STOP, timeout)
                if not ok:
                    return TIMEOUT, None
                return self._answer, self._text
        finally:
            with self._cv:
                self.waiting = None
            self.on_done()

    def handoff(self, reason: str, soft: bool) -> str:
        allowed = {CONTINUE, SAFE_OVERRIDE} if soft else {CONTINUE}
        return self._wait("handoff", reason, soft, HANDOFF_TIMEOUT, allowed)[0]

    def confirm(self, what: str, kind: str = "confirm") -> str:
        kind = "admin" if kind == "admin" else "confirm"
        if kind == "confirm" and self.phone is not None:
            phone, gen = self.phone, getattr(self, "gen", 0) + 1  # the wait that starts just below

            def from_phone():
                a = phone(what)
                if a in (ALLOW, DENY):
                    with self._cv:  # only the same card: never a later one
                        if self.waiting == "confirm" and self.gen == gen:
                            self._answer, self._text = a, None
                            self._cv.notify_all()
            threading.Timer(0.3, from_phone).start()
        ans = self._wait(kind, what, False, CONFIRM_TIMEOUT, {ALLOW, DENY})[0]
        return DENY if ans == TIMEOUT else ans

    def ask(self, question: str) -> str | None:
        ans, text = self._wait("ask", question, False, ASK_TIMEOUT, {REPLY})
        return text if ans == REPLY else None

    def press(self, answer: str, text: str | None = None) -> None:
        with self._cv:
            if answer != STOP and self.waiting is None:
                return
            self._answer, self._text = answer, text
            self._cv.notify_all()
