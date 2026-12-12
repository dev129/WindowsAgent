"""L3: the agent loop. One API call per step:
observe (through the safety gate) -> model picks one tool -> gate checks it -> act -> observe ...
History is append-only: the model's content blocks (thinking included) are sent back unchanged.
"""
from __future__ import annotations

import datetime as _dt
import json
import threading
import time
from dataclasses import dataclass
from typing import Callable, Protocol

from . import gate as G
from . import safety, tools
from .llm import ApiError, Cancelled, ClaudeClient, GeminiClient, LlmClient, OllamaClient
from .screen import Screen, UiElement


class Device(Protocol):  # implemented by uia.WindowsDevice (and tests' FakeDevice)
    def snapshot(self) -> Screen | None: ...
    def wait_idle(self) -> None: ...
    def capture(self, screen: Screen) -> str | None: ...
    def find_app(self, name: str): ...
    def launch(self, app) -> bool: ...
    def open_url(self, url: str) -> bool: ...
    def list_windows(self) -> list[tuple[int, str, str]]: ...
    def switch_window(self, hwnd: int) -> bool: ...
    def click(self, el: UiElement, button: str, double: bool) -> bool: ...
    def click_xy(self, x: int, y: int, button: str, double: bool) -> bool: ...
    def type_text(self, el: UiElement | None, text: str, enter: bool) -> bool: ...
    def press_keys(self, keys: str) -> bool: ...
    def scroll(self, x: int, y: int, direction: str, amount: int) -> bool: ...
    def focused_element(self) -> UiElement | None: ...
    def failsafe_triggered(self) -> bool: ...


FALLBACK_MODELS = {"claude-opus-5-5", "claude-opus-5", "claude-fable-5-1", "claude-fable-5-2", "claude-sonnet-5-5"}


class Stopped(Exception):
    pass


@dataclass
class Observation:
    text: str
    image_b64: str | None = None


@dataclass
class Result:
    text: str
    image_b64: str | None = None
    is_error: bool = False


class AgentLoop:
    def __init__(self, settings, device: Device, gate: G.UserGate,
                 log: Callable[[str, str], None], status: Callable[[str], None],
                 clients: dict[str, LlmClient] | None = None, sleep: Callable[[float], None] = time.sleep):
        self.settings = settings
        self.device = device
        self.gate = gate
        self.log = log  # log(kind, text) kind in user/agent/action/system/error
        self.status = status
        self.sleep = sleep
        self.clients = clients or {
            "claude": ClaudeClient(lambda: settings.api_key("claude")),
            "gemini": GeminiClient(lambda: settings.api_key("gemini"), lambda: settings.model("gemini"),
                                   lambda: settings.effort),
            "ollama": OllamaClient(lambda: settings.ollama_url, lambda: settings.model("ollama"),
                                   lambda: settings.num_ctx),
        }
        self.client: LlmClient = next(iter(self.clients.values()))
        self.running = False
        self._stop_reason: str | None = None
        self._thread: threading.Thread | None = None
        self.on_finished: Callable[[str, bool], None] = lambda s, ok: None

    # ------------------------------------------------------------------ control

    def start(self, task: str, from_current_window: bool = True) -> bool:
        if self.running:
            return False
        self.running = True
        self._stop_reason = None
        self.log("user", task)
        self._thread = threading.Thread(target=self._run_thread, args=(task, from_current_window),
                                        name="agent", daemon=True)
        self._thread.start()
        return True

    def stop(self, reason: str = "Stopped by you") -> None:
        if not self.running:
            return
        self._stop_reason = reason
        self.gate.press(G.STOP)
        try:
            self.client.cancel()
        except Exception:
            pass

    def _check_stop(self) -> None:
        if self._stop_reason:
            raise Stopped(self._stop_reason)
        if self.device.failsafe_triggered():
            self._stop_reason = "Stopped: mouse moved to the top-left corner (emergency stop)."
            raise Stopped(self._stop_reason)

    def _run_thread(self, task: str, from_current: bool) -> None:
        init = getattr(self.device, "thread_init", None)
        if init:
            init()  # COM init for UI Automation on this thread
        self.run_task(task, from_current)

    # ------------------------------------------------------------------ main loop

    def run_task(self, task: str, from_current: bool = True) -> None:
        self.task = task
        self.last_screen: Screen | None = None
        self.soft_override: tuple[int, str] | None = None
        self.pending_note = ""
        self.last_sig = ""
        self.repeat = 0
        self.usage = {"input_tokens": 0, "output_tokens": 0, "cache_read_input_tokens": 0,
                      "cache_creation_input_tokens": 0}
        summary, ok = "Stopped", False
        try:
            provider = self.settings.provider
            self.client = self.clients[provider]
            if provider != "ollama" and not self.settings.api_key(provider):
                raise Stopped(f"Add your {self.client.name} API key in Settings first.")
            self._status("Starting")
            now = _dt.datetime.now().strftime("%a %d %b %Y, %H:%M")
            first = self.observe()
            intro = (f"Task from the user: {task}\n"
                     + ("(Asked with the hotkey while this window was open; \"this\" or \"here\" means this window.)\n"
                        if from_current else "")
                     + f"Laptop time: {now}\n\nCurrent window:\n{first.text}")
            content = [_text(intro)]
            if first.image_b64:
                content.append(_image(first.image_b64))
            messages: list[dict] = [{"role": "user", "content": content}]

            max_steps = self.settings.max_steps
            for step in range(1, max_steps + 1):
                self._check_stop()
                self._status(f"Thinking · step {step}/{max_steps}")
                resp = self.client.create_message(self.request_body(messages))
                self._check_stop()
                self._track(resp.get("usage") or {})
                content = sanitize_for_replay(resp.get("content") or [])
                messages.append({"role": "assistant", "content": content})
                for b in content:
                    if b.get("type") == "text" and (b.get("text") or "").strip():
                        self.log("agent", b["text"].strip())

                stop = resp.get("stop_reason")
                if stop == "refusal":
                    summary, ok = "The model declined this task, so I stopped.", False
                    return
                if stop == "max_tokens":
                    summary, ok = "The model's reply was cut off, so I stopped. Try a shorter task.", False
                    return
                uses = [b for b in content if b.get("type") == "tool_use"]
                if stop == "end_turn" or not uses:
                    summary, ok = ("Done." if last_text(content) else "Finished."), True
                    return

                results = []
                finished = False
                for idx, tu in enumerate(uses):
                    if idx > 0 or finished:
                        results.append(_tool_result(tu["id"], "Skipped: only one desktop action per turn. Re-plan from the latest screen.", None, True))
                        continue
                    name, inp = tu.get("name"), tu.get("input") or {}
                    if name == "finish":
                        finished = True
                        summary, ok = str(inp.get("summary") or "Done."), bool(inp.get("success", True))
                        continue
                    r = self.execute(name, inp)
                    results.append(_tool_result(tu["id"], r.text, r.image_b64, r.is_error))
                if finished:
                    return
                messages.append({"role": "user", "content": results})
            summary, ok = f"I hit the step limit ({max_steps}) before finishing. You can raise it in Settings.", False
        except Stopped as s:
            summary, ok = str(s) or "Stopped", False
            self.log("system", summary)
            summary = ""
        except Cancelled:
            summary, ok = self._stop_reason or "Stopped", False
            self.log("system", summary)
            summary = ""
        except ApiError as e:
            name = self.client.name
            bad_key = e.status in (401, 403) or (e.status == 400 and "api key" in str(e).lower())
            if bad_key:
                msg = f"The {name} API key was rejected ({e.status}). Check it in Settings."
            elif e.status == 400 and "credit balance" in str(e).lower():
                msg = f"{name} says the credit balance is too low. Add credit, or switch to Gemini in Settings."
            elif e.status == 0 or name == "Ollama":
                msg = str(e)
            else:
                msg = f"{name} API error {e.status} ({e.type}): {e}"
            self.log("error", msg)
            summary = ""
        except Exception as e:  # keep the app alive whatever happens
            msg = self._stop_reason or f"Error: {type(e).__name__}: {e}"
            self.log("system" if self._stop_reason else "error", msg)
            summary = ""
        finally:
            if summary:
                self.log("agent", ("✅ " if ok else "⚠️ ") + summary)
            self._log_usage()
            self.running = False
            self.status("Idle")
            try:
                self.on_finished(summary, ok)
            except Exception:
                pass

    def request_body(self, messages: list[dict]) -> dict:
        body = {
            "model": self.settings.model(self.settings.provider),
            "max_tokens": 16000,
            "system": [{"type": "text", "text": tools.SYSTEM_PROMPT, "cache_control": {"type": "ephemeral"}}],
            "cache_control": {"type": "ephemeral"},
            "tools": tools.definitions(),
            "tool_choice": {"type": "auto", "disable_parallel_tool_use": True},
            "output_config": {"effort": self.settings.effort},
            "messages": messages,
        }
        if body["model"] in FALLBACK_MODELS:
            body["fallbacks"] = "default"  # server-side fallback if a safety classifier declines
        return body

    # ------------------------------------------------------------------ observing

    def observe(self) -> Observation:
        """Reads the target window through the safety gate. If it is sensitive, nothing about it is
        returned: the loop waits for you (hand-off) and reads again after you press Continue."""
        while True:
            self._check_stop()
            self.device.wait_idle()
            screen = self.device.snapshot()
            if screen is None:
                self.last_screen = None
                return Observation(self._take_note() + "(Could not read the window. Try wait, list_windows or open_app.)")
            if self.soft_override and self.soft_override[0] != screen.hwnd:
                self.soft_override = None
            verdict = safety.classify(screen, self.settings.extra_hard_sites)
            if verdict.level == safety.SOFT and self.soft_override and self.soft_override[1] == verdict.category:
                verdict = safety.SAFE_VERDICT

            if not verdict.sensitive:
                self.last_screen = screen
                image = self.device.capture(screen) if self.settings.screenshots else None
                self._status(f"Working · {screen.app_label}")
                return Observation(self._take_note() + screen.to_prompt_text(), image)

            # Sensitive: hand off. Nothing from this window goes to the model.
            self.last_screen = None
            self._status(f"Your turn · {verdict.reason}")
            ans = self.gate.handoff(verdict.reason, verdict.level == safety.SOFT)
            if ans == G.CONTINUE:
                self.pending_note = f"(The user handled a sensitive step themselves: {verdict.category}. Continue from the new window.)\n"
            elif ans == G.SAFE_OVERRIDE:
                self.soft_override = (screen.hwnd, verdict.category)
                self.log("system", f"You marked this {verdict.category} screen as safe. Secret fields stay hidden.")
            elif ans == G.STOP:
                raise Stopped(self._stop_reason or "Stopped by you")
            else:
                raise Stopped("No answer for 30 minutes, so I stopped.")

    def _take_note(self) -> str:
        n, self.pending_note = self.pending_note, ""
        return n

    # ------------------------------------------------------------------ acting

    def execute(self, name: str, inp: dict) -> Result:
        dev = self.device
        screen = self.last_screen

        sig = name + json.dumps(inp, sort_keys=True) + str(hash(screen.to_prompt_text()) if screen else 0)
        self.repeat = self.repeat + 1 if sig == self.last_sig else 0
        self.last_sig = sig
        repeat_note = ("\nNote: you repeated the same action on an unchanged window "
                       f"{self.repeat + 1} times. Try something different, ask_user, or finish.") if self.repeat >= 2 else ""

        def after(prefix: str, settle: float = 0.0) -> Result:
            if settle:
                self.sleep(settle)
            o = self.observe()
            return Result(prefix + repeat_note + "\n" + o.text, o.image_b64)

        def element(key: str = "element_id") -> UiElement | None:
            try:
                eid = int(inp.get(key, 0))
            except (TypeError, ValueError):
                return None
            return screen.element(eid) if screen else None

        def bad_id() -> Result:
            return Result(f"Unknown element_id {inp.get('element_id')}. Use an id from the latest screen.\n"
                          + (screen.to_prompt_text() if screen else ""), is_error=True)

        def approve(what: str) -> bool:
            self._status("Waiting for your Allow")
            ans = self.gate.confirm(f"{what}\nTask: {self.task}")
            if ans == G.ALLOW:
                self.log("system", "You allowed it.")
                return True
            if ans == G.STOP:
                raise Stopped(self._stop_reason or "Stopped by you")
            self.log("system", "You denied it.")
            return False

        denied = Result("The user did not approve this action. Do not retry it. Use ask_user or finish.", is_error=True)
        app_label = screen.app_label if screen else "the window"

        if name == "open_app":
            q = str(inp.get("app_name", "")).strip()
            app = dev.find_app(q)
            if app is None:
                return Result(f"No installed program matches '{q}'. Check the name, try open_url for websites, or ask_user.", is_error=True)
            proc_hint = getattr(app, "name", q)
            if safety.HARD_TITLE_WORDS.search(proc_hint):
                return Result(f"Refused: {proc_hint} is a password/credential app, which the user operates themselves. Use handoff_to_user if the task needs it.", is_error=True)
            self._act(f"Open {proc_hint}")
            if not dev.launch(app):
                return Result(f"Could not launch {proc_hint}.", is_error=True)
            return after(f"Opened {proc_hint}.", 2.0)

        if name == "open_url":
            url = str(inp.get("url", "")).strip()
            host = safety.host_of(url)
            if not host:
                return Result(f"'{url}' is not a web address.", is_error=True)
            if safety.is_hard_host(host, self.settings.extra_hard_sites):
                return Result(f"Refused: {host} is a banking/payment site, which the user operates themselves. Use handoff_to_user if the task needs it.", is_error=True)
            if "://" not in url:
                url = "https://" + url
            self._act(f"Open {safety.mask_secrets(url)[:120]}")
            if not dev.open_url(url):
                return Result(f"Could not open {url}.", is_error=True)
            return after(f"Opened {host} in the browser.", 2.5)

        if name == "list_windows":
            wins = dev.list_windows()
            lines = [f"[{wid}] {safety.mask_secrets(title)[:100]} ({proc})" for wid, title, proc in wins
                     if not safety.is_hard_process(proc)]
            return Result("Open windows (window_id, title, program):\n" + ("\n".join(lines) or "(none)"))

        if name == "switch_window":
            try:
                wid = int(inp.get("window_id", 0))
            except (TypeError, ValueError):
                wid = 0
            known = {w[0]: w for w in dev.list_windows()}
            if wid not in known:
                return Result(f"Unknown window_id {wid}. Call list_windows first.", is_error=True)
            self._act(f"Switch to {known[wid][1][:60]}")
            if not dev.switch_window(wid):
                return after("Windows did not let me bring that window to the front. Try alt+tab or click it in the taskbar.", 0.5)
            return after("Switched window.", 0.6)

        if name == "click":
            el = element()
            if el is None:
                return bad_id()
            if safety.confirmation_for(el.label) and not approve(f'Click "{el.label}" in {app_label}?'):
                return denied
            button = "right" if inp.get("button") == "right" else "left"
            double = bool(inp.get("double"))
            self._act(f"{'Double-click' if double else 'Click'} [{el.id}] {el.ctype} {safety.mask_secrets(el.label)[:60]}")
            ok = dev.click(el, button, double)
            return after(f"Done: click [{el.id}]." if ok else f"The click on [{el.id}] may have failed.", 0.3)

        if name == "click_xy":
            try:
                vx, vy = int(inp.get("x", 0)), int(inp.get("y", 0))
            except (TypeError, ValueError):
                return Result("x and y must be integers.", is_error=True)
            if screen is None:
                return Result("No readable window. Use read_screen or open_app first.", is_error=True)
            vw, vh = screen.view_size
            if not (0 <= vx <= vw and 0 <= vy <= vh):
                return Result(f"({vx},{vy}) is outside the view ({vw}x{vh}).", is_error=True)
            hits = screen.elements_at_view(vx, vy)
            labels = [h.label for h in hits if h.label]
            if any(safety.confirmation_for(lbl) for lbl in labels[:2]):
                if not approve(f'Click "{labels[0]}" at ({vx},{vy}) in {app_label}?'):
                    return denied
            x, y = screen.to_screen(vx, vy)
            button = "right" if inp.get("button") == "right" else "left"
            self._act(f"Click at ({vx},{vy})")
            ok = dev.click_xy(x, y, button, bool(inp.get("double")))
            return after(f"Clicked ({vx},{vy})." if ok else f"Click at ({vx},{vy}) failed.", 0.3)

        if name == "type_text":
            eid = int(inp.get("element_id", 0) or 0)
            el = None
            if eid:
                el = element()
                if el is None:
                    return bad_id()
            else:
                el = dev.focused_element()
                if el is None:
                    return Result("No text field has focus. Click a text field first or give its element_id.", is_error=True)
            err = safety.check_type(el)
            if err:
                return Result(err, is_error=True)
            text = str(inp.get("text", ""))
            enter = bool(inp.get("press_enter"))
            if enter and safety.is_message_field(el.label):
                if not approve(f'Send "{text[:200]}" in {app_label}?'):
                    return denied
            self._act(f"Type into [{el.id}]: {safety.mask_secrets(text)[:80]}")
            if not dev.type_text(el if eid else None, text, enter):
                return after(f"Could not type into [{el.id}]. Try clicking it first.", 0.2)
            return after(f"Typed into [{el.id}]." + (" Pressed Enter." if enter else ""), 0.5)

        if name == "press_keys":
            keys = str(inp.get("keys", "")).strip().lower().replace(" ", "")
            if not keys:
                return Result("No keys given.", is_error=True)
            if keys in safety.SUBMIT_KEYS:
                f = dev.focused_element()
                lbl = f.label if f else ""
                if f is not None and (f.is_password or f.is_secret):
                    return Result("Refused: the focused field is a password/OTP/PIN/card field. Use handoff_to_user.", is_error=True)
                if lbl and (safety.confirmation_for(lbl) or safety.is_message_field(lbl)):
                    if not approve(f'Press {keys} on "{lbl}" in {app_label}?'):
                        return denied
            self._act(f"Press {keys}")
            if not dev.press_keys(keys):
                return Result(f"Unknown key in '{keys}'. Use names like enter, esc, tab, ctrl+l, alt+f4, f5, pagedown.", is_error=True)
            return after(f"Pressed {keys}.", 0.5)

        if name == "scroll":
            direction = str(inp.get("direction", "down"))
            amount = max(1, min(15, int(inp.get("amount", 5) or 5)))
            el = element()
            if screen is None:
                return Result("No readable window to scroll.", is_error=True)
            if el is not None:
                x, y = el.center
            else:
                l, t, r, b = screen.rect
                x, y = (l + r) // 2, (t + b) // 2
            self._act(f"Scroll {direction} x{amount}")
            dev.scroll(x, y, direction, amount)
            return after(f"Scrolled {direction}.", 0.4)

        if name == "wait":
            s = max(1, min(10, int(inp.get("seconds", 2) or 2)))
            self._status(f"Waiting {s}s")
            for _ in range(s * 4):
                self._check_stop()
                self.sleep(0.25)
            return after(f"Waited {s}s.")

        if name == "read_screen":
            return after("Current window:")

        if name == "ask_user":
            q = str(inp.get("question", ""))
            self._status("Waiting for your reply")
            self.log("agent", "❓ " + q)
            ans = self.gate.ask(q)
            if ans is None:
                raise Stopped(self._stop_reason or "No reply, so I stopped.")
            self.log("user", ans)
            return after(f"The user replied: {ans}\nCurrent window:")

        if name == "handoff_to_user":
            reason = str(inp.get("reason", "a step only you can do"))
            self._status("Your turn")
            ans = self.gate.handoff(reason, False)
            if ans == G.STOP:
                raise Stopped(self._stop_reason or "Stopped by you")
            if ans != G.CONTINUE:
                raise Stopped("No answer for 30 minutes, so I stopped.")
            return after(f"The user finished: {reason}. Current window:")

        return Result(f"Unknown tool {name}.", is_error=True)

    # ------------------------------------------------------------------ helpers

    def _act(self, what: str) -> None:
        self.log("action", what)

    def _status(self, s: str) -> None:
        self.status(s)

    def _track(self, u: dict) -> None:
        for k in self.usage:
            try:
                self.usage[k] += int(u.get(k) or 0)
            except (TypeError, ValueError):
                pass

    def _log_usage(self) -> None:
        u = self.usage
        if not any(u.values()):
            return
        line = (f"Tokens: {u['input_tokens']} in, {u['cache_read_input_tokens']} cached, "
                f"{u['cache_creation_input_tokens']} cache-write, {u['output_tokens']} out.")
        if self.settings.provider == "claude" and self.settings.model("claude") == "claude-opus-5-5":
            # Claude Opus 5.5 list prices per million tokens: $4 in, $20 out, $0.20 cache read, $5 cache write (5 min).
            usd = (u["input_tokens"] * 4 + u["output_tokens"] * 20 + u["cache_read_input_tokens"] * 0.2
                   + u["cache_creation_input_tokens"] * 5) / 1_000_000
            line += f" About ${usd:.3f}."
        self.log("system", line)


# ---------------------------------------------------------------------- message helpers

def _text(t: str) -> dict:
    return {"type": "text", "text": t}


def _image(b64: str) -> dict:
    return {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": b64}}


def _tool_result(tid: str, text: str, image_b64: str | None, is_error: bool) -> dict:
    content = [_text(text)]
    if image_b64:
        content.append(_image(image_b64))
    r = {"type": "tool_result", "tool_use_id": tid, "content": content}
    if is_error:
        r["is_error"] = True
    return r


def last_text(content: list[dict]) -> str:
    for b in reversed(content):
        if b.get("type") == "text":
            return (b.get("text") or "").strip()
    return ""


def sanitize_for_replay(content: list[dict]) -> list[dict]:
    """Echo rule for server-side fallbacks: if the response has a `fallback` block, drop the
    thinking / tool_use (and unknown) blocks before the last one; otherwise replay unchanged."""
    last_fb = -1
    for i, b in enumerate(content):
        if b.get("type") == "fallback":
            last_fb = i
    if last_fb < 0:
        return content
    return [b for i, b in enumerate(content) if i >= last_fb or b.get("type") in ("text", "fallback")]
