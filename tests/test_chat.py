"""The public chat server, with a scripted agent standing in for the model."""

from fastapi.testclient import TestClient

from orderagent import chat
from orderagent.agent import AgentReply
from orderagent.chat import create_app
from orderagent.menu import Menu

MENU = Menu.load()


class ScriptedAgent:
    """Replies with whatever is queued: text, or a list of (tool, arguments) calls."""

    def __init__(self, script):
        self.script, self.calls, self.seen = list(script), 0, []

    def describe(self):
        return {"model": "scripted"}

    def respond(self, messages, tools):
        self.seen.append([m["role"] for m in messages])
        step = self.script.pop(0)
        if isinstance(step, Exception):
            raise step
        if isinstance(step, str):
            return AgentReply({"role": "assistant", "content": step}, "stop")
        calls = []
        for name, args in step:
            self.calls += 1
            calls.append({"id": f"c{self.calls}", "type": "function",
                          "function": {"name": name, "arguments": args}})
        return AgentReply({"role": "assistant", "content": "", "reasoning_content": "secret thoughts",
                           "tool_calls": calls}, "tool_calls")


def client(script, tmp_path=None):
    agent = ScriptedAgent(script)
    return TestClient(create_app(agent, MENU, log_dir=tmp_path, day=lambda: "mon")), agent


def test_a_visitor_can_order(tmp_path):
    web, agent = client([
        [("add_item", {"item_id": "chicken-dum-biryani", "quantity": 2, "size": "full"})],
        "Two full Chicken Dum Biryani, ₹720. Shall I place it?",
        [("place_order", {})],
        "Placed. Payment link or cash?",
        [("send_payment_link", {"phone_number": "9876543210"})],
        "Done.",
    ], tmp_path)
    assert "Order assistant demo" in web.get("/").text
    assert web.get("/api/menu").json()["restaurant"] == MENU.restaurant
    start = web.post("/api/session").json()
    sid = start["session_id"]
    assert start["greeting"] and start["cart"]["lines"] == []

    first = web.post("/api/message", json={"session_id": sid, "text": "2 full chicken dum biryani"}).json()
    assert first["replies"] == ["Two full Chicken Dum Biryani, ₹720. Shall I place it?"]
    assert first["cart"]["total"] == 720 and not first["cart"]["placed"]
    second = web.post("/api/message", json={"session_id": sid, "text": "yes"}).json()
    assert second["cart"]["placed"] and not second["payment_link_sent"]
    third = web.post("/api/message", json={"session_id": sid, "text": "link to 9876543210"}).json()
    assert third["payment_link_sent"]

    # The model sees system, then the visitor first; the greeting is not part of its history.
    assert agent.seen[0] == ["system", "user"]
    # Nothing internal reaches the browser.
    assert "secret thoughts" not in str(first) and "reasoning" not in str(first)
    log = (tmp_path / next(p.name for p in tmp_path.iterdir())).read_text()
    assert log.count("\n") == 3 and "chicken-dum-biryani" in log


def test_menu_shows_what_is_served_today():
    web, _ = client([])
    items = {i["name"]: i for i in web.get("/api/menu").json()["items"]}
    assert len(items) == 25
    assert items["Paneer Pulav"]["served_today"] and not items["Mutton Fry"]["served_today"]


def test_bad_input_is_refused():
    web, _ = client(["hello"])
    sid = web.post("/api/session").json()["session_id"]
    assert web.post("/api/message", json={"session_id": "nope", "text": "hi"}).status_code == 404
    assert web.post("/api/message", json={"session_id": sid, "text": ""}).status_code == 422
    assert web.post("/api/message", json={"session_id": sid, "text": "   "}).status_code == 400
    assert web.post("/api/message", json={"session_id": sid, "text": "x" * 501}).status_code == 422
    assert web.post("/api/message", json={"session_id": sid}).status_code == 422
    assert web.get("/docs").status_code == 404 and web.get("/openapi.json").status_code == 404


def test_model_failure_can_be_retried():
    web, agent = client([RuntimeError("model down"), "Hello, what would you like?"])
    sid = web.post("/api/session").json()["session_id"]
    failed = web.post("/api/message", json={"session_id": sid, "text": "hi"})
    assert failed.status_code == 502 and "model down" not in failed.text
    again = web.post("/api/message", json={"session_id": sid, "text": "hi"}).json()
    assert again["replies"] == ["Hello, what would you like?"]
    assert agent.seen[1] == ["system", "user"]  # the failed turn left nothing behind


def test_endless_tool_calls_and_empty_replies_get_a_fallback():
    web, _ = client([[("view_cart", {})]] * chat.MAX_TOOL_ROUNDS + [""])
    sid = web.post("/api/session").json()["session_id"]
    looped = web.post("/api/message", json={"session_id": sid, "text": "hi"}).json()
    assert looped["replies"] == [chat.FALLBACK]
    empty = web.post("/api/message", json={"session_id": sid, "text": "hi"}).json()
    assert empty["replies"] == [chat.FALLBACK]


def test_limits(monkeypatch):
    monkeypatch.setattr(chat, "MAX_TURNS", 2)
    monkeypatch.setattr(chat, "MESSAGES_PER_WINDOW", 4)
    monkeypatch.setattr(chat, "SESSIONS_PER_WINDOW", 3)
    web, _ = client(["a", "b", "c", "d"])
    sid = web.post("/api/session").json()["session_id"]
    say = lambda s, ip="1.1.1.1": web.post("/api/message", json={"session_id": s, "text": "hi"},
                                           headers={"cf-connecting-ip": ip})
    assert say(sid).status_code == 200 and say(sid).json()["turns_left"] == 0
    assert say(sid).status_code == 409  # conversation length cap
    assert say(sid).status_code == 409
    assert say(sid).status_code == 429  # this visitor has sent too many messages
    assert say(sid, ip="2.2.2.2").status_code == 409  # another visitor is not rate limited

    new = lambda ip: web.post("/api/session", headers={"cf-connecting-ip": ip}).status_code
    assert [new("3.3.3.3") for _ in range(4)] == [200, 200, 200, 429]
    assert new("4.4.4.4") == 200
