"""Stop switches during a task (OpenUltron Pilot idea): Esc twice within a second, or you moving the
mouse yourself. 0.7.2: a mouse move counts only once Friday has used the mouse or keyboard itself in this
task; before that (it is still thinking, or only reading) the mouse is simply yours and moving it
doesn't stop anything. Esc twice always stops. The agent's own mouse moves and Esc presses are announced first, so they don't count.
Pure logic; the Windows poller in winapi feeds it key state and cursor position."""
from __future__ import annotations

import threading
import time
from typing import Callable

MOVED_PX = 40
ESC_WINDOW = 1.0
OWN_GRACE = 0.6  # seconds after our own input during which moves / Esc are ignored


class InterruptWatcher:
    def __init__(self, esc_down: Callable[[], bool], cursor: Callable[[], tuple[int, int]],
                 clock: Callable[[], float] = time.monotonic, poll: float = 0.03):
        self.esc_down, self.cursor, self.clock, self.poll = esc_down, cursor, clock, poll
        self.reason: str | None = None
        self._armed = False
        self._presses: list[float] = []
        self._was_down = False
        self._anchor: tuple[int, int] | None = None
        self._quiet_until = 0.0
        self._acted = False  # Friday has moved the mouse / pressed keys in this task
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()

    # --- control
    def arm(self) -> None:
        with self._lock:
            self.reason = None
            self._presses = []
            self._anchor = self.cursor()
            self._quiet_until = self.clock() + OWN_GRACE
            self._acted = False
            self._armed = True

    def disarm(self) -> None:
        with self._lock:
            self._armed = False

    def note_own_input(self, x: int | None = None, y: int | None = None) -> None:
        """Call before/after the agent moves the mouse or presses keys."""
        with self._lock:
            self._quiet_until = self.clock() + OWN_GRACE
            self._acted = True
            if x is not None and y is not None:
                self._anchor = (x, y)

    def triggered(self) -> str | None:
        return self.reason

    # --- one poll step (also used by tests)
    def step(self) -> None:
        with self._lock:
            if not self._armed or self.reason:
                return
            now = self.clock()
            quiet = now < self._quiet_until
            down = bool(self.esc_down())
            if down and not self._was_down and not quiet:
                self._presses = [p for p in self._presses if now - p < ESC_WINDOW] + [now]
                if len(self._presses) >= 2:
                    self.reason = "Stopped: you pressed Esc twice."
            self._was_down = down
            pos = self.cursor()
            if quiet or self._anchor is None or not self._acted:
                self._anchor = pos
            elif abs(pos[0] - self._anchor[0]) + abs(pos[1] - self._anchor[1]) > MOVED_PX:
                self.reason = "Stopped: you moved the mouse, so I let go."

    def start(self) -> None:
        if self._thread:
            return

        def run():
            # fast polling only while a task runs; a slow idle tick keeps a 2-core CPU quiet
            while not self._stop.wait(self.poll if self._armed else 0.5):
                try:
                    self.step()
                except Exception:
                    pass
        self._thread = threading.Thread(target=run, name="interrupt-watch", daemon=True)
        self._thread.start()

    def close(self) -> None:
        self._stop.set()
