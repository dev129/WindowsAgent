"""Google Calendar: read, create, move and delete events on your primary calendar through the
official Calendar API (OAuth, scope calendar.events only). You sign in yourself in your own browser;
the app never sees your Google password. The refresh token is stored encrypted with Windows DPAPI.

Setup (once): a Google Cloud "Desktop app" OAuth client JSON (see SETUP.md), picked in Settings.
Writes (create / move / delete) always need your Allow first; that check is in the callers (agent
loop and instant commands), not left to the model. Events are created without guests, so nobody
else is ever invited or emailed."""
from __future__ import annotations

import base64
import datetime as dt
import hashlib
import http.server
import json
import secrets
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Callable

SCOPE = "https://www.googleapis.com/auth/calendar.events"
AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
API = "https://www.googleapis.com/calendar/v3/calendars/primary/events"


class CalendarError(Exception):
    pass


def _http(method: str, url: str, body: dict | None = None, token: str | None = None,
          form: dict | None = None) -> tuple[int, str]:
    headers = {}
    data = None
    if token:
        headers["authorization"] = "Bearer " + token
    if form is not None:
        data = urllib.parse.urlencode(form).encode()
        headers["content-type"] = "application/x-www-form-urlencoded"
    elif body is not None:
        data = json.dumps(body).encode()
        headers["content-type"] = "application/json"
    r = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(r, timeout=30) as resp:
            return resp.status, resp.read().decode("utf-8")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")
    except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
        raise CalendarError(f"Google tak nahi pahunch paaya: {e}") from e


def read_client_file(text: str) -> tuple[str, str]:
    """(client_id, client_secret) from the JSON Google gives for a Desktop OAuth client."""
    d = json.loads(text)
    c = d.get("installed") or d.get("web") or d
    cid, sec = c.get("client_id", ""), c.get("client_secret", "")
    if not cid.endswith(".apps.googleusercontent.com"):
        raise CalendarError("Ye Google OAuth client file nahi lagti (client_id nahi mila).")
    return cid, sec


# ---------------------------------------------------------------------- OAuth (installed app + PKCE)

class GoogleAuth:
    def __init__(self, settings, http: Callable = _http, clock: Callable[[], float] = time.time):
        self.settings, self.http, self.clock = settings, http, clock
        self._access: str | None = None
        self._expires = 0.0
        self._lock = threading.Lock()

    # client id/secret and refresh token live in the DPAPI key store
    def client(self) -> tuple[str, str] | None:
        raw = self.settings.api_key("gcal_client")
        if not raw:
            return None
        try:
            cid, sec = raw.split("\n", 1)
            return cid, sec
        except ValueError:
            return None

    def set_client(self, client_id: str, client_secret: str) -> None:
        self.settings.set_api_key("gcal_client", f"{client_id}\n{client_secret}")

    @property
    def connected(self) -> bool:
        return bool(self.client() and self.settings.api_key("gcal_refresh"))

    def disconnect(self) -> None:
        self.settings.set_api_key("gcal_refresh", None)
        self._access = None

    def auth_request(self, redirect_uri: str) -> tuple[str, str, str]:
        """(url to open, state, code_verifier)."""
        c = self.client()
        if not c:
            raise CalendarError("Pehle Settings mein Google OAuth client file chuno.")
        verifier = secrets.token_urlsafe(64)
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
        state = secrets.token_urlsafe(16)
        q = {"client_id": c[0], "redirect_uri": redirect_uri, "response_type": "code", "scope": SCOPE,
             "code_challenge": challenge, "code_challenge_method": "S256", "access_type": "offline",
             "prompt": "consent", "state": state}
        return AUTH_URL + "?" + urllib.parse.urlencode(q), state, verifier

    def exchange(self, code: str, verifier: str, redirect_uri: str) -> None:
        cid, sec = self.client() or ("", "")
        status, text = self.http("POST", TOKEN_URL, form={
            "code": code, "client_id": cid, "client_secret": sec, "redirect_uri": redirect_uri,
            "grant_type": "authorization_code", "code_verifier": verifier})
        d = _json(text)
        if status != 200 or not d.get("refresh_token"):
            raise CalendarError("Google ne token nahi diya: " + str(d.get("error_description") or d.get("error") or status))
        self.settings.set_api_key("gcal_refresh", d["refresh_token"])
        with self._lock:
            self._access = d.get("access_token")
            self._expires = self.clock() + float(d.get("expires_in", 3000)) - 60

    def token(self) -> str:
        with self._lock:
            if self._access and self.clock() < self._expires:
                return self._access
        c, refresh = self.client(), self.settings.api_key("gcal_refresh")
        if not c or not refresh:
            raise CalendarError("Google Calendar connect nahi hai. Settings > Calendar > Connect.")
        status, text = self.http("POST", TOKEN_URL, form={
            "client_id": c[0], "client_secret": c[1], "refresh_token": refresh, "grant_type": "refresh_token"})
        d = _json(text)
        if status != 200 or not d.get("access_token"):
            if d.get("error") == "invalid_grant":
                self.disconnect()
                raise CalendarError("Google Calendar ka login expire ho gaya. Settings > Calendar > Connect phir se karo.")
            raise CalendarError(f"Google token error {status}: {d.get('error_description') or d.get('error')}")
        with self._lock:
            self._access = d["access_token"]
            self._expires = self.clock() + float(d.get("expires_in", 3000)) - 60
            return self._access

    def connect_interactive(self, open_browser: Callable[[str], object], timeout: float = 300) -> None:
        """Runs the sign-in: a one-shot server on 127.0.0.1 receives Google's redirect."""
        box: dict = {}

        class H(http.server.BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802
                q = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
                box.update({k: v[0] for k, v in q.items()})
                ok = "code" in q
                msg = ("WindowsAgent is connected to Google Calendar. You can close this tab."
                       if ok else "Google sign-in did not finish. You can close this tab and try again.")
                body = f"<html><body style='font-family:sans-serif'><h3>{msg}</h3></body></html>".encode()
                self.send_response(200)
                self.send_header("content-type", "text/html; charset=utf-8")
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *a):
                pass

        srv = http.server.HTTPServer(("127.0.0.1", 0), H)
        srv.timeout = 1
        redirect = f"http://127.0.0.1:{srv.server_address[1]}"
        url, state, verifier = self.auth_request(redirect)
        open_browser(url)
        end = self.clock() + timeout
        try:
            while "code" not in box and "error" not in box and self.clock() < end:
                srv.handle_request()
        finally:
            srv.server_close()
        if box.get("state") != state:
            raise CalendarError("Sign-in cancel hua ya time out ho gaya." if not box else "Sign-in state match nahi hua.")
        if "error" in box:
            raise CalendarError("Google sign-in: " + box["error"])
        self.exchange(box["code"], verifier, redirect)


def _json(text: str) -> dict:
    try:
        d = json.loads(text)
        return d if isinstance(d, dict) else {}
    except ValueError:
        return {}


# ---------------------------------------------------------------------- Calendar API

def rfc3339(t: dt.datetime) -> str:
    if t.tzinfo is None:
        t = t.astimezone()  # local zone of the laptop
    return t.replace(microsecond=0).isoformat()


def parse_event_time(d: dict) -> tuple[dt.datetime | None, bool]:
    """(start as naive local datetime, all_day)."""
    if "dateTime" in d:
        t = dt.datetime.fromisoformat(d["dateTime"].replace("Z", "+00:00"))
        return t.astimezone().replace(tzinfo=None), False
    if "date" in d:
        return dt.datetime.fromisoformat(d["date"]), True
    return None, False


class Event:
    def __init__(self, raw: dict):
        self.raw = raw
        self.id = raw.get("id", "")
        self.title = raw.get("summary") or "(no title)"
        self.start, self.all_day = parse_event_time(raw.get("start") or {})
        self.end, _ = parse_event_time(raw.get("end") or {})

    def line(self) -> str:
        if self.all_day or self.start is None:
            when = "all day"
        else:
            when = self.start.strftime("%I:%M %p").lstrip("0")
            if self.end:
                when += "-" + self.end.strftime("%I:%M %p").lstrip("0")
        day = self.start.strftime("%a %d %b") if self.start else ""
        return f"{day} {when}: {self.title}".strip()


class CalendarClient:
    def __init__(self, auth: GoogleAuth, http: Callable = _http):
        self.auth, self.http = auth, http

    def _call(self, method: str, url: str, body: dict | None = None) -> dict:
        status, text = self.http(method, url, body=body, token=self.auth.token())
        if status == 204:
            return {}
        d = _json(text)
        if not 200 <= status < 300:
            err = d.get("error") or {}
            msg = err.get("message") if isinstance(err, dict) else str(err)
            raise CalendarError(f"Calendar error {status}: {msg or text[:150]}")
        return d

    def list(self, start: dt.datetime, end: dt.datetime, limit: int = 25) -> list[Event]:
        q = {"timeMin": rfc3339(start), "timeMax": rfc3339(end), "singleEvents": "true",
             "orderBy": "startTime", "maxResults": str(limit)}
        d = self._call("GET", API + "?" + urllib.parse.urlencode(q))
        return [Event(e) for e in d.get("items") or [] if e.get("status") != "cancelled"]

    def get(self, event_id: str) -> Event:
        return Event(self._call("GET", f"{API}/{urllib.parse.quote(event_id, safe='')}"))

    def clashes(self, start: dt.datetime, end: dt.datetime, ignore_id: str = "") -> list[Event]:
        return [e for e in self.list(start - dt.timedelta(minutes=1), end + dt.timedelta(minutes=1))
                if e.id != ignore_id and not e.all_day and e.start and e.end and e.start < end and e.end > start]

    def create(self, title: str, start: dt.datetime, end: dt.datetime, details: str = "", location: str = "") -> Event:
        body = {"summary": title[:200], "start": {"dateTime": rfc3339(start)}, "end": {"dateTime": rfc3339(end)},
                "reminders": {"useDefault": True}}
        if details:
            body["description"] = details[:2000]
        if location:
            body["location"] = location[:200]
        return Event(self._call("POST", API + "?sendUpdates=none", body))

    def update(self, event_id: str, title: str = "", start: dt.datetime | None = None,
               end: dt.datetime | None = None) -> Event:
        body: dict = {}
        if title:
            body["summary"] = title[:200]
        if start:
            body["start"] = {"dateTime": rfc3339(start)}
        if end:
            body["end"] = {"dateTime": rfc3339(end)}
        return Event(self._call("PATCH", f"{API}/{urllib.parse.quote(event_id, safe='')}?sendUpdates=none", body))

    def delete(self, event_id: str) -> None:
        self._call("DELETE", f"{API}/{urllib.parse.quote(event_id, safe='')}?sendUpdates=none")


def day_range(day: dt.date) -> tuple[dt.datetime, dt.datetime]:
    s = dt.datetime.combine(day, dt.time())
    return s, s + dt.timedelta(days=1)


def summarize(events: list[Event], label: str) -> str:
    if not events:
        return f"{label} calendar khaali hai."
    items = "; ".join(e.line().split(" ", 3)[-1] for e in events[:8])
    return f"{label} {len(events)} cheez(ein): {items}" + ("…" if len(events) > 8 else "")
