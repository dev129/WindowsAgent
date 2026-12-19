"""Google Calendar: OAuth token handling, API calls, instant commands and agent tools, with a fake HTTP layer."""
from __future__ import annotations

import datetime as dt
import json
import sys
import threading
import urllib.parse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import pytest  # noqa: E402

from test_core import FakeDevice, ScriptedLLM, el, screen  # noqa: E402
from windowsagent import gate as G  # noqa: E402
from windowsagent import instant as I  # noqa: E402
from windowsagent.agent import AgentLoop  # noqa: E402
from windowsagent.config import Settings  # noqa: E402
from windowsagent.gcal import API, TOKEN_URL, CalendarClient, CalendarError, GoogleAuth, read_client_file  # noqa: E402

NOW = dt.datetime(2026, 12, 19, 21, 50)
CLIENT = json.dumps({"installed": {"client_id": "123-abc.apps.googleusercontent.com", "client_secret": "s3cr3t"}})


def ev(i, title, start, end):
    return {"id": f"e{i}", "summary": title, "start": {"dateTime": start.astimezone().isoformat()},
            "end": {"dateTime": end.astimezone().isoformat()}}


class FakeGoogle:
    def __init__(self):
        self.calls = []
        self.events = {"e1": ev(1, "Lab meeting", dt.datetime(2026, 12, 20, 15, 0), dt.datetime(2026, 12, 20, 16, 0))}
        self.refresh_ok = True

    def __call__(self, method, url, body=None, token=None, form=None):
        self.calls.append((method, url, body, token, form))
        if url == TOKEN_URL:
            if form.get("grant_type") == "authorization_code":
                return 200, json.dumps({"access_token": "at1", "refresh_token": "rt1", "expires_in": 3600})
            if not self.refresh_ok:
                return 400, json.dumps({"error": "invalid_grant"})
            return 200, json.dumps({"access_token": "at2", "expires_in": 3600})
        assert token, "API call without a token"
        path = urllib.parse.urlsplit(url).path
        if method == "GET" and path.endswith("/events"):
            return 200, json.dumps({"items": list(self.events.values())})
        eid = path.rsplit("/", 1)[-1]
        if method == "GET":
            return (200, json.dumps(self.events[eid])) if eid in self.events else (404, json.dumps({"error": {"message": "Not Found"}}))
        if method == "POST":
            e = dict(body, id=f"e{len(self.events) + 1}")
            self.events[e["id"]] = e
            return 200, json.dumps(e)
        if method == "PATCH":
            self.events[eid].update(body)
            return 200, json.dumps(self.events[eid])
        if method == "DELETE":
            self.events.pop(eid, None)
            return 204, ""
        return 500, "?"


def connected(tmp_path, fake):
    s = Settings(tmp_path)
    a = GoogleAuth(s, http=fake, clock=lambda: 1000.0)
    a.set_client(*read_client_file(CLIENT))
    a.exchange("code", "verifier", "http://127.0.0.1:5000")
    return s, a, CalendarClient(a, http=fake)


def test_client_file_and_oauth(tmp_path):
    with pytest.raises(CalendarError):
        read_client_file(json.dumps({"installed": {"client_id": "nope"}}))
    fake = FakeGoogle()
    s, a, cal = connected(tmp_path, fake)
    assert a.connected and s.api_key("gcal_refresh") == "rt1"
    assert "rt1" not in (tmp_path / "settings.json").read_text() if (tmp_path / "settings.json").exists() else True
    url, state, verifier = a.auth_request("http://127.0.0.1:5000")
    q = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)
    assert q["scope"] == ["https://www.googleapis.com/auth/calendar.events"]
    assert q["code_challenge_method"] == ["S256"] and q["access_type"] == ["offline"] and q["state"] == [state]
    assert a.token() == "at1"  # cached
    a._expires = 0
    assert a.token() == "at2"  # refreshed
    fake.refresh_ok = False
    a._expires = 0
    with pytest.raises(CalendarError, match="expire"):
        a.token()
    assert not a.connected


def test_calendar_crud_and_clash(tmp_path):
    fake = FakeGoogle()
    _, _, cal = connected(tmp_path, fake)
    evs = cal.list(dt.datetime(2026, 12, 20), dt.datetime(2026, 12, 21))
    assert [e.title for e in evs] == ["Lab meeting"] and evs[0].line() == "Sun 20 Dec 3:00 PM-4:00 PM: Lab meeting"
    assert [c.id for c in cal.clashes(dt.datetime(2026, 12, 20, 15, 30), dt.datetime(2026, 12, 20, 16, 30))] == ["e1"]
    assert cal.clashes(dt.datetime(2026, 12, 20, 16, 0), dt.datetime(2026, 12, 20, 16, 30)) == []
    new = cal.create("Standup", dt.datetime(2026, 12, 20, 10, 0), dt.datetime(2026, 12, 20, 10, 30))
    post = [c for c in fake.calls if c[0] == "POST" and c[1].startswith(API)][-1]
    assert "sendUpdates=none" in post[1] and "attendees" not in post[2]
    cal.update(new.id, start=dt.datetime(2026, 12, 20, 11, 0), end=dt.datetime(2026, 12, 20, 11, 30))
    assert cal.get(new.id).start == dt.datetime(2026, 12, 20, 11, 0)
    cal.delete(new.id)
    assert new.id not in fake.events


def test_instant_calendar(tmp_path):
    fake = FakeGoogle()
    _, _, cal = connected(tmp_path, fake)
    asked = []
    answer = [False]

    class Sys:
        pass

    r = I.InstantRunner(Sys(), now=lambda: NOW, calendar=cal, confirm=lambda q: asked.append(q) or answer[0])
    assert r.run(I.parse("kal ki meetings", NOW)).startswith("Kal 1 cheez(ein): 3:00 PM-4:00 PM: Lab meeting")
    a = I.parse("kal 3 baje standup calendar mein daal do", NOW)
    assert a.args == {"title": "standup", "start": "2026-12-20T15:00:00", "minutes": 30}
    assert r.run(a) == "Theek hai, calendar mein kuch nahi daala."
    assert "Lab meeting" in asked[-1]  # clash warning shown before Allow
    answer[0] = True
    assert r.run(a).startswith("Calendar mein daal diya")
    assert any(e.get("summary") == "standup" for e in fake.events.values())
    r2 = I.InstantRunner(Sys(), now=lambda: NOW, calendar=None)
    assert "connect nahi" in r2.run(I.parse("aaj ka schedule", NOW))


@pytest.mark.parametrize("text,kind", [
    ("aaj ka schedule", "calendar_read"), ("what is on my calendar tomorrow", "calendar_read"),
    ("calendar mein kal subah 10 baje 1 ghante ka gym add karo", "calendar_add"),
    ("ECG paper google karo", "search"), ("youtube pe lofi search karo", "search"), ("screenshot lo", "keys"),
    ("naya tab kholo", "keys"), ("refresh karo", "keys"), ("wifi settings kholo", "uri"), ("battery kitni hai", "battery"),
    ("10 minute ka timer lagao", "timer"),
])
def test_more_instant(text, kind):
    a = I.parse(text, NOW)
    assert a is not None and a.kind == kind, (text, a)


def test_more_instant_negatives():
    for t in ("google pe IRCTC kholo", "calendar mein kuch daal do", "kal 3 baje meeting calendar mein daal do aur mail bhejo"):
        assert I.parse(t, NOW) is None, t


def test_instant_runner_extras(tmp_path):
    from windowsagent.reminders import ReminderStore
    calls = []

    class Sys:
        def keys(self, combo, focus):
            calls.append(("keys", combo, focus))
            return True

        def open_uri(self, uri):
            calls.append(("uri", uri))
            return True

        def open_url(self, url):
            calls.append(("url", url))
            return True

        def battery(self):
            return (64, True)

    rs = ReminderStore(tmp_path)
    r = I.InstantRunner(Sys(), reminder_store=rs, now=lambda: NOW)
    r.run(I.parse("naya tab kholo"))
    assert calls[-1] == ("keys", "ctrl+t", True)
    r.run(I.parse("ECG paper google karo"))
    assert calls[-1] == ("url", "https://www.google.com/search?q=ecg+paper")
    assert r.run(I.parse("battery kitni hai")) == "Battery 64% hai, charge ho rahi hai."
    r.run(I.parse("10 minute ka timer lagao"))
    assert rs.pending()[0]["when"] == "2026-12-19T22:00:00"


def test_agent_calendar_tools(tmp_path):
    fake = FakeGoogle()
    s, _, cal = connected(tmp_path, fake)
    s.set_api_key("claude", "sk-test")
    s.provider = "claude"
    calls = [("calendar_events", {"start": "2026-12-20T00:00", "end": "2026-12-21T00:00"}),
             ("calendar_create", {"title": "Paper B review", "start": "2026-12-20T15:30", "end": "2026-12-20T16:30", "details": ""}),
             ("calendar_create", {"title": "Gym", "start": "2026-12-20T07:00", "end": "2026-12-20T08:00", "details": ""}),
             ("calendar_update", {"event_id": "e1", "title": "", "start": "2026-12-20T17:00", "end": ""}),
             ("calendar_delete", {"event_id": "e1"}),
             ("finish", {"summary": "ok", "success": True})]
    answers = [G.DENY, G.ALLOW, G.ALLOW, G.ALLOW]
    waits = []
    gate = G.UserGate()

    def on_wait(kind, msg, soft):
        waits.append(msg)
        a = answers.pop(0) if answers else G.STOP
        threading.Timer(0.01, lambda: gate.press(a)).start()

    gate.on_wait = on_wait
    llm = ScriptedLLM(calls)
    loop = AgentLoop(s, FakeDevice([screen(el(1, "Button", "Save"))]), gate, log=lambda k, t: None,
                     status=lambda x: None, clients={"claude": llm, "gemini": llm}, sleep=lambda x: None,
                     now=lambda: NOW, calendar=cal)
    loop.running = True
    loop.run_task("kal ka plan set karo", from_current=False)
    results = [m for m in llm.bodies[-1]["messages"] if m["role"] == "user"][1:]
    texts = [r["content"][0]["content"][0]["text"] for r in results]
    assert "[e1] Sun 20 Dec 3:00 PM-4:00 PM: Lab meeting" in texts[0]
    assert "Lab meeting" in waits[0] and "did not approve" in texts[1]  # clash shown, user denied
    assert texts[2].startswith("Created event")
    assert "5:00 PM-6:00 PM" in texts[3]  # moved, length kept
    assert texts[4].startswith("Deleted")
    assert [e["summary"] for e in fake.events.values()] == ["Gym"]
