"""Friday's own check-up (0.7.2): "kya dikkat hai?" in plain words, plus the crash records it reads.

Pure logic (no wx), so it is tested on Linux. gui.py fills an Env with what the running app knows
and the network probes; run() turns it into checks, report() into text he can copy and send.
Secrets never appear: the API key is only *used* for the probe, and every log line is masked."""
from __future__ import annotations

import datetime as dt
import json
import time
import re
import sys
import threading
import traceback
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

OK, WARN, FAIL, INFO = "ok", "warn", "fail", "info"
MARK = {OK: "✓", WARN: "⚠", FAIL: "✗", INFO: "·"}

LOG_FILES = ("crash.log", "crash-native.log", "errors.log", "webui-error.log")
RUN_FLAG = "running.flag"
MAX_LOG = 200_000  # bytes; older lines are dropped

GEMINI_BASE = "https://generativelanguage.googleapis.com/v1beta/models"

_SECRETS = [
    (re.compile(r"AIza[0-9A-Za-z_\-]{20,}"), "AIza…(hidden)"),
    (re.compile(r"sk-[A-Za-z0-9_\-]{16,}"), "sk-…(hidden)"),
    (re.compile(r"ya29\.[0-9A-Za-z_\-\.]+"), "ya29.…(hidden)"),
    (re.compile(r"1//[0-9A-Za-z_\-]{20,}"), "1//…(hidden)"),
    (re.compile(r"GOCSPX-[0-9A-Za-z_\-]+"), "GOCSPX-…(hidden)"),
    (re.compile(r"(?i)bearer\s+[0-9A-Za-z_\-\.=]+"), "Bearer (hidden)"),
    (re.compile(r"(?i)\b(key|token|secret|password|passwd|pwd|otp)\b(\s*[=:]\s*)[^\s,;&\"']{8,}"), r"\1\2(hidden)"),
]


def mask(text: str) -> str:
    out = text or ""
    for rx, rep in _SECRETS:
        out = rx.sub(rep, out)
    return out


@dataclass
class Check:
    name: str
    status: str
    detail: str
    fix: str = ""

    def line(self) -> str:
        s = f"{MARK[self.status]} {self.name}: {self.detail}"
        return s + (f"\n    → {self.fix}" if self.fix else "")


# ------------------------------------------------------------------ crash and error records

def _append(path: Path, text: str) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        old = path.read_text("utf-8", "replace") if path.exists() else ""
        new = (old + text)[-MAX_LOG:]
        path.write_text(new, "utf-8")
    except OSError:
        pass


def stamp() -> str:
    return dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def record_error(folder: Path, where: str, text: str) -> None:
    """One entry in errors.log: time, where, the (masked) traceback or message."""
    _append(Path(folder) / "errors.log", f"\n[{stamp()}] {where}\n{mask(text).rstrip()}\n")


_native_file = None


def install_crash_logging(folder: Path, version: str) -> None:
    """faulthandler for hard crashes (the process just vanishes: no Python traceback otherwise),
    plus sys/threading excepthooks so an error in any thread is written down."""
    global _native_file
    folder = Path(folder)
    try:
        import faulthandler
        p = folder / "crash-native.log"
        if p.exists() and p.stat().st_size > MAX_LOG:
            p.write_text(p.read_text("utf-8", "replace")[-MAX_LOG // 2:], "utf-8")
        _native_file = open(p, "a", encoding="utf-8")  # noqa: SIM115 - must stay open for faulthandler
        _native_file.write(f"\n--- Friday {version} started {stamp()} ---\n")
        _native_file.flush()
        faulthandler.enable(file=_native_file, all_threads=True)
    except Exception:  # noqa: BLE001 - logging must never stop Friday
        pass

    def hook(et, ev, tb):
        record_error(folder, f"Unhandled error ({et.__name__})", "".join(traceback.format_exception(et, ev, tb)))
        sys.__excepthook__(et, ev, tb)

    def thook(args):
        if args.exc_type is SystemExit:
            return
        name = args.thread.name if args.thread else "?"
        record_error(folder, f"Unhandled error in thread '{name}' ({args.exc_type.__name__})",
                     "".join(traceback.format_exception(args.exc_type, args.exc_value, args.exc_traceback)))

    sys.excepthook = hook
    threading.excepthook = thook


def native_crash_seen(folder: Path) -> str:
    """The last hard-crash dump in crash-native.log (after the last start line), or ''."""
    p = Path(folder) / "crash-native.log"
    try:
        text = p.read_text("utf-8", "replace")
    except OSError:
        return ""
    runs = text.split("\n--- Friday ")
    for run in reversed(runs):
        body = run.split("\n", 1)[1] if "\n" in run else ""
        if "Fatal Python error" in body or "Windows fatal exception" in body or "Current thread" in body:
            head = run.split("\n", 1)[0]
            return mask(f"Friday {head}\n{body.strip()}")[-1500:]
    return ""


def mark_running(folder: Path, version: str) -> str:
    """Called at start. If the last run never reached a clean exit, returns what it was doing
    (written down so Diagnose can say "Friday closed by itself at 11:02 while: check my mail")."""
    p = Path(folder) / RUN_FLAG
    prev = ""
    try:
        if p.exists():
            d = json.loads(p.read_text("utf-8") or "{}")
            prev = (f"Friday {d.get('version', '?')} closed without quitting (started {d.get('started', '?')}"
                    + (f", last task at {d.get('task_at')}: \"{d.get('task')}\"" if d.get("task") else "") + ")")
            record_error(folder, "Previous run ended suddenly", prev)
    except (OSError, ValueError):
        prev = "Friday closed without quitting last time."
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps({"version": version, "started": stamp()}), "utf-8")
    except OSError:
        pass
    return prev


def mark_task(folder: Path, task: str) -> None:
    p = Path(folder) / RUN_FLAG
    try:
        d = json.loads(p.read_text("utf-8") or "{}") if p.exists() else {}
        d.update(task=mask(task)[:120], task_at=stamp())
        p.write_text(json.dumps(d), "utf-8")
    except (OSError, ValueError):
        pass


def mark_clean_exit(folder: Path) -> None:
    try:
        (Path(folder) / RUN_FLAG).unlink()
    except OSError:
        pass


def tail(path: Path, lines: int = 12, max_chars: int = 1400) -> str:
    try:
        text = Path(path).read_text("utf-8", "replace")
    except OSError:
        return ""
    out = "\n".join(text.rstrip().splitlines()[-lines:])
    return mask(out)[-max_chars:]


# ------------------------------------------------------------------ network probes

def http_get(url: str, headers: dict | None = None, data: bytes | None = None, timeout: float = 15):
    """(status, body). status 0 means no connection."""
    r = urllib.request.Request(url, data=data, method="POST" if data else "GET", headers=headers or {})
    try:
        with urllib.request.urlopen(r, timeout=timeout) as resp:
            return resp.status, resp.read(4000).decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read(4000).decode("utf-8", "replace")
    except Exception as e:  # noqa: BLE001 - URLError, timeout, proxy trouble: all mean "can't reach"
        return 0, str(e)


def gemini_probe(key: str, model: str, get: Callable = http_get):
    """A 1-word generateContent: tests the key, the model name and the quota in one go. 1.0.2: asks for
    minimal thinking (as Friday's tasks do), so its time shows how fast Gemini answers right now."""
    url = f"{GEMINI_BASE}/{urllib.parse.quote(model, safe='')}:generateContent"
    headers = {"content-type": "application/json", "x-goog-api-key": key}
    gen: dict = {"maxOutputTokens": 16, "thinkingConfig": {"thinkingLevel": "minimal"}}
    body = {"contents": [{"role": "user", "parts": [{"text": "Reply with the word OK."}]}], "generationConfig": gen}
    code, text = get(url, headers, json.dumps(body).encode())
    if code == 400 and "thinking" in text.lower():  # a model without thinking levels
        gen.pop("thinkingConfig", None)
        PROBE_TOOK["s"] = None
        t0 = time.monotonic()
        code, text = get(url, headers, json.dumps(body).encode())
        PROBE_TOOK["s"] = time.monotonic() - t0  # time only the call that answered
    return code, text


PROBE_TOOK: dict = {"s": None}


SLOW_PING_S = 8.0  # a one-word answer slower than this means Gemini (or the internet) is slow right now


def internet_probe(get: Callable = http_get):
    return get("https://www.google.com/generate_204", timeout=10)


def _api_message(body: str) -> str:
    try:
        err = json.loads(body).get("error") or {}
        return str(err.get("message") or err.get("status") or "")[:200]
    except (ValueError, AttributeError):
        return (body or "")[:200]


def gemini_check(key_present: bool, model: str, probe: Callable[[], tuple[int, str]] | None,
                 clock: Callable[[], float] = time.monotonic) -> list[Check]:
    if not key_present:
        return [Check("Gemini key", FAIL, "not saved", "Settings > General: paste your key from aistudio.google.com, then Save.")]
    if probe is None:
        return [Check("Gemini key", INFO, "saved (not tested)")]
    PROBE_TOOK["s"] = None
    t0 = clock()
    code, body = probe()
    took = max(0.0, clock() - t0)
    if PROBE_TOOK["s"] is not None:  # the probe asked twice (no thinking levels): count the answering call
        took = max(0.0, PROBE_TOOK["s"])
    msg = mask(_api_message(body))
    if 200 <= code < 300:
        if took > SLOW_PING_S:
            return [Check("Gemini key", OK, "saved and working"),
                    Check("Gemini speed", WARN, f"{model} took {took:.1f} s for a one-word reply",
                          "Gemini or the internet is slow right now, so tasks will be slow too. "
                          "Try again in a few minutes, or check the Wi-Fi.")]
        return [Check("Gemini key", OK, "saved and working"),
                Check("Gemini model", OK, f"{model} answers in {took:.1f} s")]
    if code == 0:
        return [Check("Gemini", FAIL, f"can't reach Google's servers ({mask(body)[:120]})",
                      "Check the internet / Wi-Fi, a VPN or proxy, then run the check again.")]
    low = msg.lower()
    if code in (401, 403) or "api key" in low or "api_key" in low:
        return [Check("Gemini key", FAIL, f"rejected by Google ({code}: {msg})",
                      "Make a new key at aistudio.google.com, paste it in Settings > General, Save.")]
    if code == 404 or ("not found" in low and "model" in low):
        return [Check("Gemini key", OK, "works"),
                Check("Gemini model", FAIL, f"\"{model}\" not found ({msg})",
                      "Settings > General > Gemini model: clear it (Friday then uses its default) and Save.")]
    if code == 429:
        return [Check("Gemini key", OK, "works"),
                Check("Gemini quota", FAIL, f"limit reached (429: {msg})",
                      "Free-tier limit for now. Wait a minute (or till tomorrow for the daily limit), "
                      "or pick a lighter model in Settings.")]
    return [Check("Gemini", WARN, f"error {code}: {msg}", "Run the check again in a minute.")]


# ------------------------------------------------------------------ the check-up

@dataclass
class Env:
    version: str
    windows: str = ""
    webview: str = ""
    provider: str = "gemini"
    key_present: bool = False
    model: str = ""
    gemini: Callable[[], tuple[int, str]] | None = None
    internet: Callable[[], tuple[int, str]] | None = None
    calendar: str = ""  # "connected" / "client" / "none"
    calendar_token: Callable[[], str] | None = None  # returns "" when OK, else the error
    mcp_file: bool = False
    mcp_started: bool = False
    mcp: list = field(default_factory=list)  # (name, running, error, tools)
    node: str = ""
    mic: str = "unknown"
    voice_on: bool = True
    wake_error: str = ""
    wake_phrases: str = ""
    wake_ignored: int = 0
    wake_recent: list = field(default_factory=list)  # 0.10.1: last wake decisions
    meter_ok: bool = True
    meter_error: str = ""
    screen_read: bool = True
    system_tools: bool = True
    user_stop: bool = True
    alt_space: bool = True
    edge_glow: bool = True
    folder: Path | None = None
    last_task: str = ""
    last_reason: str = ""
    recent: list = field(default_factory=list)  # recent error/system lines of this run
    previous_run: str = ""  # "closed without quitting" note from start-up
    timing: str = ""  # 0.10: average of the last 10 AI tasks (timings.jsonl)


def run(env: Env) -> list[Check]:
    c: list[Check] = []
    c.append(Check("Friday", INFO, f"{env.version} on {env.windows or 'Windows'}"
                   + (f" · WebView2 {env.webview}" if env.webview else "")))

    if env.internet is not None:
        code, body = env.internet()
        c.append(Check("Internet", OK, "connected") if code and code < 500 else
                 Check("Internet", FAIL, f"no connection ({mask(body)[:100]})", "Connect to Wi-Fi, then run the check again."))

    if env.provider == "gemini":
        c += gemini_check(env.key_present, env.model, env.gemini)
    else:
        c.append(Check("AI provider", INFO, f"{env.provider} (Gemini checks skipped)"))

    # Calendar
    if env.calendar == "connected":
        err = env.calendar_token() if env.calendar_token else ""
        c.append(Check("Google Calendar", OK, "connected, sign-in still valid") if not err else
                 Check("Google Calendar", FAIL, f"sign-in expired or refused ({mask(err)[:140]})",
                       "Settings > Google Calendar: Disconnect, then Connect and sign in again."))
    elif env.calendar == "client":
        c.append(Check("Google Calendar", WARN, "client file saved, not signed in", "Settings > Google Calendar > Connect."))
    else:
        c.append(Check("Google Calendar", INFO, "not set up (optional)"))

    # MCP: optional extras; Friday works without any
    if not env.mcp_file or not env.mcp:
        c.append(Check("MCP tools", INFO, "none added. That's fine: mail, browser and apps work without MCP."))
    else:
        if not env.mcp_started:
            c.append(Check("MCP tools", INFO, "still starting"))
        for name, running, error, tools in env.mcp:
            if running:
                c.append(Check(f"MCP '{name}'", OK, f"running, {tools} tools"))
            else:
                fix = ("Install Node.js LTS from nodejs.org, restart Friday." if not env.node else
                       "Settings > MCP tools > Reload. If it fails again, remove it from mcp.json (it's optional).")
                c.append(Check(f"MCP '{name}'", FAIL, f"didn't start ({mask(error)[:140]})", fix))
        c.append(Check("Node.js", OK if env.node else WARN, env.node or "not found",
                       "" if env.node else "MCP servers need Node.js LTS (nodejs.org)."))

    # voice
    if not env.voice_on:
        c.append(Check("Wake word", INFO, "off (Alt+Space to type)"))
    elif env.mic == "off":
        c.append(Check("Microphone", FAIL, "Windows blocks the mic for Friday",
                       "Windows Settings > Privacy > Microphone: turn on \"Let desktop apps access your microphone\"."))
    elif env.wake_error:
        c.append(Check("Wake word", FAIL, f"not listening ({mask(env.wake_error)[:140]})",
                       "Check the mic is plugged in / not used by another app, then Settings > Voice > Save to restart it."))
    else:
        c.append(Check("Wake word", OK, f"listening for {env.wake_phrases or 'friday'}"
                       + (f" · ignored {env.wake_ignored} times (video playing or not clear)" if env.wake_ignored else "")))
        if not env.meter_ok:
            c.append(Check("Video check", WARN, "can't see the speakers' sound" + (f" ({mask(env.meter_error)[:80]})"
                           if env.meter_error else "") + ", so \"friday\" must be said very clearly",
                           "Settings > Voice > Voice ID: set it up so only your voice wakes Friday."))
        for ln in env.wake_recent[-5:]:
            c.append(Check("Wake heard", INFO, ln))

    c.append(Check("Type bar", OK if env.alt_space else WARN, "Alt+Space ready" if env.alt_space else
                   "Alt+Space is taken by another app", "" if env.alt_space else "Use Ctrl+Alt+Space instead."))
    c.append(Check("Screen access", OK if env.screen_read else FAIL, "on" if env.screen_read else "off",
                   "" if env.screen_read else "Settings > System access: turn on Screen access, or Friday can't do tasks in apps."))
    c.append(Check("Stop on mouse move", INFO, "on: moving the mouse after Friday starts clicking stops the task"
                   if env.user_stop else "off"))

    if env.timing:
        c.append(Check("Speed", INFO, env.timing))

    # last task and errors of this run
    if env.last_task:
        if env.last_reason:
            c.append(Check("Last task", WARN, f"\"{mask(env.last_task)[:80]}\" stopped: {mask(env.last_reason)[:200]}"))
        else:
            c.append(Check("Last task", OK, f"\"{mask(env.last_task)[:80]}\" finished"))
    if env.previous_run:
        c.append(Check("Last run", FAIL, mask(env.previous_run),
                       "If it happens again, send this report; the crash details are below."))
    crash = native_crash_seen(env.folder) if env.folder else ""
    if crash:
        c.append(Check("Crash record", FAIL, "a hard crash was written down (details below)"))
    return c


def report(env: Env, checks: list[Check]) -> str:
    bad = [x for x in checks if x.status == FAIL]
    warn = [x for x in checks if x.status == WARN]
    head = ("All good ✓" if not bad and not warn else
            f"{len(bad)} problem(s), {len(warn)} warning(s)")
    lines = [f"Friday check-up · {stamp()} · {head}", ""] + [x.line() for x in checks]
    if env.recent:
        lines += ["", "Recent messages:"] + [f"  {mask(r)[:240]}" for r in env.recent[-8:]]
    if env.folder:
        for name in LOG_FILES:
            if name == "crash-native.log":
                t = native_crash_seen(env.folder)
            else:
                t = tail(Path(env.folder) / name)
            if t.strip():
                lines += ["", f"--- {name} (last lines) ---", t]
    lines += ["", "Keys and passwords are never in this report."]
    return "\n".join(lines)


def windows_version() -> str:
    try:
        import platform
        return f"Windows {platform.release()} ({platform.version()})"
    except Exception:  # noqa: BLE001
        return ""


_ASK = re.compile(r"^\s*((?:rovy|friday)\s*,?\s*)?(diagnos\w*|check[\s-]?up|self[\s-]?check|kya dikkat( hai)?|dikkat kya hai|"
                  r"kya problem( hai)?|problem kya hai|what'?s wrong)\s*\??\s*$", re.I)


def is_diagnose_ask(text: str) -> bool:
    """"kya dikkat hai", "diagnose", "check-up": open the check-up instead of starting a task."""
    return bool(_ASK.match(text or ""))
