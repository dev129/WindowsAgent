import json

from windowsagent import backup, gate as G
from windowsagent.agent import AgentLoop
from windowsagent.config import Settings
from windowsagent.llm import ApiError

from test_core import FakeDevice, ScriptedLLM, el, screen


class Failing:
    name = "Gemini"

    def __init__(self, status=429, type_="RESOURCE_EXHAUSTED"):
        self.status, self.type = status, type_
        self.calls = 0

    def create_message(self, body):
        self.calls += 1
        raise ApiError(self.status, self.type, "quota")

    def cancel(self):
        pass


def gemini_settings(tmp_path):
    s = Settings(tmp_path)
    s.set_api_key("gemini", "AIzaTEST")
    s.provider = "gemini"
    return s


def test_chain_order():
    assert backup.chain("gemini", "gemini-helium", "gemini-3.8-flash", True, True) == ["gemini-backup", "ollama"]
    assert backup.chain("gemini", "gemini-3.8-flash", "gemini-3.8-flash", False, True) == []
    assert backup.chain("claude", "x", "y", True, True) == []
    assert backup.chain("gemini", "a", "b", True, False) == []


def test_should_fall_back():
    assert backup.should_fall_back(ApiError(429, "x", ""))
    assert backup.should_fall_back(ApiError(503, "x", ""))
    assert backup.should_fall_back(ApiError(0, "connection_error", ""))
    assert not backup.should_fall_back(ApiError(401, "x", ""))
    assert not backup.should_fall_back(ApiError(400, "x", ""))
    assert not backup.should_fall_back(ApiError(0, "no_api_key", ""))


def test_strip_gemini_parts():
    msgs = [{"role": "assistant", "content": [{"type": "gemini_part", "_gpart": {"thought": True}},
                                              {"type": "tool_use", "id": "a", "name": "x", "input": {}, "_gpart": {"f": 1}}]},
            {"role": "user", "content": "hi"}]
    assert backup.strip_gemini_parts(msgs) == 2
    assert msgs[0]["content"] == [{"type": "tool_use", "id": "a", "name": "x", "input": {}}]


def test_agent_moves_to_backup_model_and_masks(tmp_path, monkeypatch):
    s = gemini_settings(tmp_path)
    primary = Failing()
    backup_llm = ScriptedLLM([("finish", {"summary": "ho gaya", "success": True})])
    backup_llm.name = "Gemini"
    import windowsagent.agent as agent_mod
    monkeypatch.setattr(agent_mod, "GeminiClient", lambda *a, **k: backup_llm)
    monkeypatch.setattr(agent_mod.OllamaClient, "installed_models", staticmethod(lambda url: []))
    logs, done = [], []
    loop = AgentLoop(s, FakeDevice([screen(el(1, "Edit", "Text editor"))]), G.UserGate(),
                     log=lambda k, t: logs.append((k, t)), status=lambda x: None,
                     clients={"gemini": primary}, sleep=lambda x: None)
    loop.on_finished = lambda summary, ok: done.append((summary, ok))
    loop.running = True
    loop.run_task("notepad mein likho, mera OTP is 482913")
    assert done == [("ho gaya", True)]
    assert primary.calls == 1 and loop.backup_used == "Gemini (gemini-3.8-flash)"
    assert any("limit poori" in t for k, t in logs)
    sent = json.dumps(backup_llm.bodies)
    assert "482913" not in sent and "[hidden code]" in sent and loop.masked >= 1


def test_agent_no_backup_on_bad_key(tmp_path, monkeypatch):
    s = gemini_settings(tmp_path)
    primary = Failing(401, "UNAUTHENTICATED")
    import windowsagent.agent as agent_mod
    monkeypatch.setattr(agent_mod, "GeminiClient", lambda *a, **k: (_ for _ in ()).throw(AssertionError("no backup")))
    loop = AgentLoop(s, FakeDevice([screen(el(1, "Edit", "Text editor"))]), G.UserGate(),
                     log=lambda k, t: None, status=lambda x: None, clients={"gemini": primary}, sleep=lambda x: None)
    loop.running = True
    loop.run_task("x")
    assert "rejected" in loop.last_reason


def test_cursor_points_before_click(tmp_path):
    s = Settings(tmp_path)
    s.set_api_key("claude", "sk-test")
    s.provider = "claude"
    llm = ScriptedLLM([("click", {"element_id": 1}), ("finish", {"summary": "ok"})])
    seen = []
    dev = FakeDevice([screen(el(1, "Button", "Bold"))] * 3)
    loop = AgentLoop(s, dev, G.UserGate(), log=lambda k, t: None, status=lambda x: None,
                     clients={"claude": llm}, sleep=lambda x: None)
    loop.cursor = lambda x, y, kind: seen.append((x, y, kind))
    loop.running = True
    loop.run_task("bold dabao")
    assert seen == [(105, 115, "click")]
    s.ai_cursor = False
    seen.clear()
    llm2 = ScriptedLLM([("click", {"element_id": 1}), ("finish", {"summary": "ok"})])
    loop.clients = {"claude": llm2}
    loop.running = True
    loop.run_task("bold dabao")
    assert seen == []


def test_new_settings_defaults(tmp_path):
    s = Settings(tmp_path)
    assert s.plain_answers and s.mask_secrets and s.backup_chain and s.ai_cursor and s.home_view
    assert not s.telegram_on and not s.voiceid_on and not s.mini_orb
    assert s.weather_city == "Jaipur" and s.brief_time == "" and s.backup_model == "gemini-3.8-flash"
    s.set_api_key("telegram", "123:ABC")
    assert Settings(tmp_path).api_key("telegram") == "123:ABC"
