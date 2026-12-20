from windowsagent import telegram as T


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def msg(uid, chat, text=None, voice=None, kind="private"):
    m = {"chat": {"id": chat, "type": kind}, "from": {"first_name": "Dev"}}
    if text is not None:
        m["text"] = text
    if voice:
        m["voice"] = {"file_id": voice, "duration": 4}
    return {"update_id": uid, "message": m}


def make(paired=0, transcribe=None):
    state = {"paired": paired, "sent": [], "tasks": [], "logs": []}

    def call(tok, method, params, timeout):
        if method == "sendMessage":
            state["sent"].append((params["chat_id"], params["text"]))
            return {}
        if method == "getFile":
            return {"file_path": "voice/f.oga"}
        if method == "getMe":
            return {"username": "rovy_dev_bot"}
        return []
    clock = Clock()
    b = T.TelegramBridge(lambda: "123:ABC", lambda: state["paired"], lambda c: state.update(paired=c),
                         lambda text, reply: (state["tasks"].append(text), reply("ok: " + text)),
                         lambda: "Rok diya.", lambda: "Idle", transcribe, lambda k, m: state["logs"].append(m),
                         call=call, get_file=lambda tok, p: b"OggS...", pairing=T.Pairing(clock=clock))
    return b, state, clock


def test_strangers_are_ignored_and_pairing_works():
    b, s, clock = make()
    b.handle(msg(1, 555, "notepad kholo"))
    assert s["tasks"] == [] and s["sent"] == []
    code = b.pairing.start()
    b.handle(msg(2, 555, "000000" if code != "000000" else "111111"))
    assert s["paired"] == 0 and s["sent"] == []
    b.handle(msg(3, 555, f"/pair {code}"))
    assert s["paired"] == 555 and s["sent"][0][0] == 555 and "Jud gaya" in s["sent"][0][1]
    b.handle(msg(4, 555, "notepad kholo"))
    assert s["tasks"] == ["notepad kholo"]
    b.handle(msg(5, 777, "notepad kholo"))  # another chat, even after pairing
    assert s["tasks"] == ["notepad kholo"]


def test_code_expires_and_is_single_use():
    b, s, clock = make()
    code = b.pairing.start()
    clock.t += T.PAIR_TTL + 1
    b.handle(msg(1, 555, code))
    assert s["paired"] == 0
    code = b.pairing.start()
    assert b.pairing.check(code) and not b.pairing.check(code)


def test_groups_ignored_and_commands():
    b, s, clock = make(paired=555)
    b.handle(msg(1, 555, "hi", kind="group"))
    assert s["tasks"] == []
    b.handle(msg(2, 555, "/stop"))
    b.handle(msg(3, 555, "/status"))
    assert [t for _, t in s["sent"]] == ["Rok diya.", "Idle"]


def test_voice_note():
    b, s, _ = make(paired=555, transcribe=lambda data: "mail check karo")
    b.handle(msg(1, 555, voice="F1"))
    assert s["tasks"] == ["mail check karo"]
    assert s["sent"][0][1] == "🎙 Suna: mail check karo"
    b2, s2, _ = make(paired=555, transcribe=None)
    b2.handle(msg(1, 555, voice="F1"))
    assert s2["tasks"] == [] and "Likh ke" in s2["sent"][0][1]


def test_chunks_and_redact():
    assert len(T.chunks("x" * 8000)) == 3
    assert T._redact("https://api.telegram.org/bot123:ABC/getMe failed", "123:ABC") == \
        "https://api.telegram.org/bot<token>/getMe failed"


def test_check_gets_bot_name():
    b, s, _ = make()
    assert b.check() == "rovy_dev_bot"
