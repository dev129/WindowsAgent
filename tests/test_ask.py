import json

import pytest

from windowsagent import ask as A
from windowsagent.llm import ApiError, OpenAICompatClient


@pytest.mark.parametrize("t", [
    "Python mein list comprehension kya hai", "what is the capital of Australia", "GATE 2027 exam kab hai",
    "transformer aur RNN mein difference batao", "aaj ki latest AI news", "how does DPAPI work?",
    "? open source licence kaunsa best hai", "photosynthesis samjhao"])
def test_plain(t):
    assert A.is_plain_question(t)


@pytest.mark.parametrize("t", [
    "mera latest mail check karo", "notepad kholo", "yeh kya hai", "is page ka summary batao",
    "downloads folder mein pdf kahan hai", "calendar mein kal kya hai", "chrome mein youtube kholo",
    "volume kitna hai", "aaj ka mausam kaisa hai", "Prof ko mail bhejo", "temp files delete karo",
    "what is on my screen", "", "hello"])
def test_desktop(t):
    assert not A.is_plain_question(t)


DDG = """
<a rel="nofollow" class="result__a" href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fen.wikipedia.org%2Fwiki%2FCanberra&amp;rut=x">Canberra - <b>Wikipedia</b></a>
<a class="result__snippet" href="x">Canberra is the <b>capital</b> city of Australia.</a>
<a rel="nofollow" class="result__a" href="https://duckduckgo.com/y.js?ad_domain=x">Ad</a>
<a rel="nofollow" class="result__a" href="https://www.britannica.com/place/Canberra">Canberra | Britannica</a>
<a class="result__snippet" href="y">Federal capital &amp; more</a>
"""


def test_parse_ddg():
    hits = A.parse_ddg(DDG)
    assert [h.url for h in hits] == ["https://en.wikipedia.org/wiki/Canberra", "https://www.britannica.com/place/Canberra"]
    assert hits[0].title == "Canberra - Wikipedia"
    assert hits[0].snippet == "Canberra is the capital city of Australia."
    assert hits[1].snippet == "Federal capital & more"


def test_page_text():
    t = A.page_text("<html><script>x=1</script><h1>Title</h1><p>Hello <b>world</b></p><nav>menu</nav></html>")
    assert "Title" in t and "Hello world" in t and "x=1" not in t and "menu" not in t


def test_public_url():
    assert not A.public_url("file:///c:/x")
    assert not A.public_url("http://127.0.0.1:11434/api")
    assert not A.public_url("http://localhost/")
    assert not A.public_url("http://192.168.1.5/")


def openai_reply(content=None, calls=None, finish="stop"):
    msg = {"role": "assistant", "content": content}
    if calls:
        msg["tool_calls"] = [{"id": f"c{i}", "type": "function",
                              "function": {"name": n, "arguments": json.dumps(a)}} for i, (n, a) in enumerate(calls)]
    return 200, json.dumps({"choices": [{"message": msg, "finish_reason": finish}],
                            "usage": {"prompt_tokens": 10, "completion_tokens": 5}}), None


def nvidia(script, seen):
    def post(key, req):
        seen.append(req)
        return script.pop(0)
    return OpenAICompatClient("NVIDIA", lambda: "https://x/v1", lambda: "nvapi-test", lambda: "m", post=post)


def test_nvidia_search_then_answer_and_masking():
    seen = []
    script = [openai_reply(calls=[("web_search", {"query": "capital of australia"})]),
              openai_reply(calls=[("read_page", {"url": "https://en.wikipedia.org/wiki/Canberra"})]),
              openai_reply(content="<think>hmm</think>Canberra hai, Australia ki capital.")]
    pages = {"https://en.wikipedia.org/wiki/Canberra": (200, "text/html", "<p>Canberra is the capital.</p>")}
    asker = A.Asker(nvidia(script, seen), None, None, search=lambda q: A.parse_ddg(DDG),
                    get=lambda u: pages.get(u, (404, "", "")), today="Sun 20 Dec 2026")
    a = asker.answer("capital of australia kya hai, my OTP is 482913")
    assert a.by == "NVIDIA" and a.text == "Canberra hai, Australia ki capital."
    assert a.sources == ["https://en.wikipedia.org/wiki/Canberra"]
    assert a.hidden == 1
    first_user = seen[0]["messages"][-1]["content"]
    assert "482913" not in first_user and "[hidden code]" in first_user
    assert seen[0]["tools"][0]["function"]["name"] == "web_search"
    assert seen[2]["messages"][-1]["role"] == "tool" and "Canberra is the capital" in seen[2]["messages"][-1]["content"]
    assert A.format_answer(a).endswith("Source: en.wikipedia.org")


def test_read_page_only_from_results():
    seen = []
    script = [openai_reply(calls=[("read_page", {"url": "https://evil.example/steal?x=1"})]),
              openai_reply(content="ok")]
    got = []
    asker = A.Asker(nvidia(script, seen), None, None, search=lambda q: [], get=lambda u: got.append(u) or (200, "", ""))
    asker.answer("? kuch bhi")
    assert got == []
    assert "Only URLs" in seen[1]["messages"][-1]["content"]


def test_chain_falls_back_to_gemini_then_ollama():
    def bad_post(key, req):
        return 429, json.dumps({"error": {"message": "rate"}}), "1"
    nv = OpenAICompatClient("NVIDIA", lambda: "x", lambda: "k", lambda: "m", post=bad_post)
    nv.MAX_ATTEMPTS = 1
    asker = A.Asker(nv, lambda s, q: ("Gemini says hi", ["Wikipedia"]), None)
    a = asker.answer("what is ram?")
    assert a.by == "Gemini" and a.notes == ["NVIDIA: limit reached"] and a.sources == ["Wikipedia"]

    def gem_fail(s, q):
        raise ApiError(429, "x", "quota")

    class Oll:
        name = "Ollama"

        def create_message(self, body):
            return {"content": [{"type": "text", "text": "local answer"}]}

        def cancel(self):
            pass
    a = A.Asker(None, gem_fail, Oll()).answer("what is ram?")
    assert a.by == "Ollama" and "Gemini: limit reached" in a.notes
    with pytest.raises(ApiError):
        A.Asker(None, gem_fail, None).answer("what is ram?")


def test_gemini_grounded_parse():
    resp = {"candidates": [{"content": {"parts": [{"text": "think", "thought": True}, {"text": "Jawab"}]},
                            "groundingMetadata": {"groundingChunks": [{"web": {"uri": "https://x", "title": "isro.gov.in"}}]}}]}
    sent = {}

    def post(model, key, req):
        sent.update(req)
        return 200, json.dumps(resp), None
    f = A.gemini_grounded(post, lambda: "gemini-helium", lambda: "AIzaX")
    assert f("sys", "q") == ("Jawab", ["isro.gov.in"])
    assert sent["tools"] == [{"google_search": {}}]


LITE = """<table><tr><td><a rel="nofollow" href="https://en.wikipedia.org/wiki/Canberra" class='result-link'>Canberra - Wikipedia</a></td></tr>
<tr><td class='result-snippet'>Canberra is the <b>capital</b> of Australia.</td></tr>
<tr><td><a rel="nofollow" href="https://www.britannica.com/place/Canberra" class='result-link'>Canberra | Britannica</a></td></tr></table>"""


def test_search_falls_back_to_lite_then_raises():
    calls = []

    def get(url):
        calls.append(url)
        return (202, "", "") if "html.duck" in url else (200, "text/html", LITE)
    hits = A.web_search("capital", get=get)
    assert [h.url for h in hits] == ["https://en.wikipedia.org/wiki/Canberra", "https://www.britannica.com/place/Canberra"]
    assert hits[0].snippet == "Canberra is the capital of Australia."
    with pytest.raises(ApiError):
        A.web_search("capital", get=lambda u: (202, "", ""))


def test_blocked_search_moves_to_gemini():
    seen = []
    script = [openai_reply(calls=[("web_search", {"query": "x"})]), openai_reply(content="should not be used")]

    def blocked(q):
        raise ApiError(202, "search_failed", "web search failed (202/202)")
    asker = A.Asker(nvidia(script, seen), lambda s, q: ("Gemini answer", []), None, search=blocked)
    a = asker.answer("latest news?")
    assert a.by == "Gemini" and a.notes == ["NVIDIA: web search blocked"]


def test_no_models_says_add_a_key():
    with pytest.raises(ApiError) as e:
        A.Asker(None, None, None).answer("what is ram?")
    assert "API key" in str(e.value)
