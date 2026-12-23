"""Friday 0.8: the Flow Launcher style type bar (pure parts)."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from windowsagent import VERSION  # noqa: E402
from windowsagent import launcher as L  # noqa: E402
from windowsagent import launcher_win as LW  # noqa: E402

APPS = [L.Item("app:visual studio code", "app", "Visual Studio Code"), L.Item("app:google chrome", "app", "Google Chrome"),
        L.Item("app:calculator", "app", "Calculator"), L.Item("app:notepad", "app", "Notepad"),
        L.Item("app:whatsapp", "app", "WhatsApp")]


def test_version():
    assert tuple(map(int, VERSION.split("."))) >= (0, 8, 0)


def test_fuzzy_kinds():
    assert L.fuzzy("note", "Notepad")[0] > L.fuzzy("pad", "Notepad")[0]  # prefix beats the middle
    s, hl = L.fuzzy("vsc", "Visual Studio Code")
    assert hl == [0, 7, 14]  # initials
    assert L.fuzzy("vscode", "Visual Studio Code") is not None
    assert L.fuzzy("chr", "Google Chrome")[1] == [7, 8, 9]  # start of a word
    assert L.fuzzy("xyz", "Notepad") is None
    assert L.fuzzy("", "Notepad") is None


def test_rank_uses_picks(tmp_path):
    p = L.Picks(tmp_path / "picks.json")
    items = [L.Item("app:calendar", "app", "Calendar"), L.Item("app:calculator", "app", "Calculator")]
    assert L.rank("cal", items, p)[0].title == "Calendar"  # shorter first
    for _ in range(3):
        p.add("app:calculator")
    assert L.rank("cal", items, p)[0].title == "Calculator"
    assert L.Picks(tmp_path / "picks.json").counts["app:calculator"] == 3  # kept on disk


def test_calc_is_safe():
    assert L.calc("18*24+150") == "582"
    assert L.calc("10/4") == "2.5" and L.calc("2^10") == "1024" and L.calc("3 x 4") == "12"
    assert L.calc("1/0") is None and L.calc("9**9**9") is None
    for bad in ("__import__('os')", "open('x')", "abc", "2+", ""):
        assert L.calc(bad) is None


def test_keywords_and_requests():
    assert L.parse_keyword("g gate syllabus") == ("google", "gate syllabus")
    assert L.parse_keyword("yt lofi") == ("youtube", "lofi")
    assert L.parse_keyword("= 2+2") == ("calc", "2+2")
    assert L.parse_keyword("> ipconfig") == ("command", "ipconfig")
    assert L.parse_keyword("f budget") == ("files", "budget")
    assert L.parse_keyword("golu") == ("", "golu")
    assert L.looks_like_request("mera latest mail check karo")
    assert L.looks_like_request("chrome kholo")
    assert not L.looks_like_request("chrome")


def test_results_rows():
    r = L.results("note", APPS)
    assert r[0].title == "Notepad" and r[-1].kind == "ask"
    r = L.results("mera latest mail check karo", APPS)
    assert r[0].kind == "ask" and r[0].target == "mera latest mail check karo"  # Enter = ask Friday, like before
    r = L.results("12*7", APPS)
    assert r[0].kind == "calc" and r[0].title == "84"
    assert L.results("g gate 2027", APPS)[0].target.startswith("https://www.google.com/search?q=gate+2027")
    assert L.results("> ipconfig", APPS)[0].id == "cmd:run"
    files = [L.Item("file:c:/x/ecg paper.pdf", "file", "ecg paper.pdf", target="C:/x/ecg paper.pdf")]
    r = L.results("f ecg", APPS, files=files)
    assert r[0].kind == "file" and r[-1].kind == "ask"
    assert L.results("", APPS) == []
    assert L.results("zzzz", APPS)[0].kind == "ask"  # nothing found: Enter asks Friday
    assert all(len(L.results(q, APPS)) <= L.MAX_ROWS + 1 for q in ("a", "e", "o"))


def test_public_rows_have_no_paths():
    it = L.Item("file:c:/secret.txt", "file", "secret.txt", target="C:/secret.txt", alt="x")
    d = it.public()
    assert "target" not in d and "alt" not in d


def test_settings_and_commands():
    items = LW.settings_items()
    assert L.rank("wifi", items)[0].title == "Wi-Fi"
    assert L.rank("dark mode", items)[0].title == "Colors"  # found by its extra words
    names = {i.title for i in items}
    assert {"Lock", "Restart", "Friday Diagnose"} <= names
    assert next(i for i in items if i.title == "Restart").target.startswith("ask:")  # Friday asks first


def test_shortcut_apps(tmp_path):
    d = tmp_path / "Programs" / "Tools"
    d.mkdir(parents=True)
    for n in ("Notepad++.lnk", "Uninstall Notepad++.lnk", "VLC media player.lnk", "readme.txt"):
        (d / n).write_text("x")
    names = [i.title for i in LW.shortcut_apps([tmp_path / "Programs"])]
    assert sorted(names) == ["Notepad++", "VLC media player"]


def test_sql_text_is_quoted():
    assert LW._sql_text("o'brien 50%_x") == "o''brien 50 x"


def test_page_has_rows_ui():
    web = Path(__file__).resolve().parents[1] / "windowsagent" / "web"
    html, js = (web / "rovy.html").read_text("utf-8"), (web / "rovy.js").read_text("utf-8")
    assert 'id="rows"' in html and 'id="btime"' in html
    assert 'send({ a: "query", q: q })' in js and 'send({ a: "pick", id: r.id' in js
    assert 'e.key === "Tab"' in js and "barSubmit" in js


def test_scattered_letters_are_not_results():
    assert L.fuzzy("note", "Inno Setup Example Scripts") is None
    assert L.fuzzy("note", "Windows Software Development Kit") is None
    assert L.fuzzy("ntpd", "Notepad") is not None  # close letters still count
