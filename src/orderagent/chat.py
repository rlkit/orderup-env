"""A public chat page where a person orders from the agent.

This is a demo front end for the trained model: a real person plays the customer,
the model plays the order taker, and the same cart and tools as the training
environment run behind it. Nothing real happens: no order reaches a kitchen and
`send_payment_link` sends nothing.

It is built to sit behind a tunnel. It listens on localhost only, exposes nothing
but the chat page and its small API, never exposes the model server, and limits
how much any one visitor can send.
"""

import datetime
import json
import secrets
import threading
import time
from collections import defaultdict, deque
from pathlib import Path
from zoneinfo import ZoneInfo

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

from .agent import agent_system_prompt
from .config import ROOT
from .menu import DAYS, Menu
from .order import Cart
from .tools import TOOLS, run_tool

MAX_MESSAGE_CHARS = 500
MAX_TURNS = 40  # customer messages per conversation
MAX_TOOL_ROUNDS = 8
MAX_SESSIONS = 500
SESSION_IDLE_SECONDS = 30 * 60
MESSAGES_PER_WINDOW = 30  # per visitor
SESSIONS_PER_WINDOW = 10  # per visitor
WINDOW_SECONDS = 5 * 60
MODEL_SLOTS = 8  # conversations the model serves at once; the rest wait their turn

GREETING = "Welcome to {restaurant}! What would you like to order today?"
FALLBACK = "Sorry, I didn't catch that. Could you say it again?"
UI = Path(__file__).with_name("chat_ui.html")


class Session:
    def __init__(self, menu: Menu, day: str):
        self.id = secrets.token_urlsafe(24)
        self.cart = Cart(menu, day)
        self.messages = [{"role": "system", "content": agent_system_prompt(menu, day)}]
        self.turns = 0
        self.touched = time.monotonic()
        self.lock = threading.Lock()


class RateLimiter:
    """At most `limit` events per visitor in any `window` seconds."""

    def __init__(self, limit: int, window: float):
        self.limit, self.window = limit, window
        self.events: dict[str, deque] = defaultdict(deque)
        self.lock = threading.Lock()

    def allow(self, who: str) -> bool:
        now = time.monotonic()
        with self.lock:
            events = self.events[who]
            while events and now - events[0] > self.window:
                events.popleft()
            if len(events) >= self.limit:
                return False
            events.append(now)
            if len(self.events) > 10_000:  # forget visitors who have gone quiet
                for key in [k for k, v in self.events.items() if not v or now - v[-1] > self.window]:
                    del self.events[key]
            return True


class NewMessage(BaseModel):
    session_id: str = Field(max_length=64)
    text: str = Field(min_length=1, max_length=MAX_MESSAGE_CHARS)


def today() -> str:
    """The day of the week at the restaurant, which decides what is served."""
    return DAYS[datetime.datetime.now(ZoneInfo("Asia/Kolkata")).weekday()]


def create_app(agent, menu: Menu | None = None, log_dir: Path | None = ROOT / "data" / "chat",
               day=today) -> FastAPI:
    menu = menu or Menu.load()
    app = FastAPI(title="Order agent chat", docs_url=None, redoc_url=None, openapi_url=None)
    sessions: dict[str, Session] = {}
    sessions_lock = threading.Lock()
    message_limit = RateLimiter(MESSAGES_PER_WINDOW, WINDOW_SECONDS)
    session_limit = RateLimiter(SESSIONS_PER_WINDOW, WINDOW_SECONDS)
    model_slots = threading.BoundedSemaphore(MODEL_SLOTS)
    log_lock = threading.Lock()

    def visitor(request: Request) -> str:
        # Behind a Cloudflare tunnel every request arrives from localhost; the real
        # visitor address is in this header.
        return request.headers.get("cf-connecting-ip") or (request.client.host if request.client else "?")

    def state(session: Session) -> dict:
        return {
            "cart": session.cart.view(),
            "payment_link_sent": bool(session.cart.payment_links),
            "turns_left": MAX_TURNS - session.turns,
        }

    def record(session: Session, said: str, replies: list[str], added: list[dict]) -> None:
        if log_dir is None:
            return
        log_dir.mkdir(parents=True, exist_ok=True)
        now = datetime.datetime.now(datetime.timezone.utc)
        line = {"session_id": session.id, "time": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "turn": session.turns, "model": agent.describe()["model"], "day": session.cart.day,
                "customer": said, "replies": replies, "messages": added,
                "cart": session.cart.as_order(), "placed": session.cart.placed}
        with log_lock, (log_dir / f"chat-{now:%Y-%m-%d}.jsonl").open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(line, ensure_ascii=False) + "\n")

    @app.get("/", response_class=HTMLResponse)
    def page() -> str:
        return UI.read_text(encoding="utf-8")

    @app.get("/healthz")
    def health() -> dict:
        return {"ok": True}

    @app.get("/api/menu")
    def get_menu() -> dict:
        current = day()
        return {
            "restaurant": menu.restaurant,
            "currency": menu.currency,
            "day": current,
            "items": [
                {"name": item.name, "category": item.category,
                 **({"prices": item.prices} if item.sized else {"price": item.price}),
                 "served_today": menu.available(item.id, current)}
                for item in menu.items.values()
            ],
        }

    @app.post("/api/session")
    def new_session(request: Request) -> dict:
        if not session_limit.allow(visitor(request)):
            raise HTTPException(429, "Too many new conversations. Please wait a few minutes.")
        now = time.monotonic()
        with sessions_lock:
            for key in [k for k, s in sessions.items() if now - s.touched > SESSION_IDLE_SECONDS]:
                del sessions[key]
            if len(sessions) >= MAX_SESSIONS:
                raise HTTPException(503, "The demo is busy right now. Please try again in a few minutes.")
            session = Session(menu, day())
            sessions[session.id] = session
        return {"session_id": session.id, "greeting": GREETING.format(restaurant=menu.restaurant), **state(session)}

    @app.post("/api/message")
    def message(body: NewMessage, request: Request) -> dict:
        said = body.text.strip()
        if not said:
            raise HTTPException(400, "Say something first.")
        if not message_limit.allow(visitor(request)):
            raise HTTPException(429, "You're sending messages very quickly. Please wait a moment.")
        with sessions_lock:
            session = sessions.get(body.session_id)
        if session is None:
            raise HTTPException(404, "This conversation has expired. Start a new order.")

        with session.lock:
            if session.turns >= MAX_TURNS:
                raise HTTPException(409, "This conversation has reached its limit. Start a new order.")
            before = len(session.messages)
            session.messages.append({"role": "user", "content": said})
            replies: list[str] = []
            try:
                with model_slots:
                    for _ in range(MAX_TOOL_ROUNDS):
                        reply = agent.respond(session.messages, TOOLS)
                        session.messages.append(reply.message)
                        if reply.message["content"].strip():
                            replies.append(reply.message["content"].strip())
                        calls = reply.message.get("tool_calls")
                        if not calls:
                            break
                        for call in calls:
                            args = call["function"]["arguments"]
                            if "_unparsed" in args:
                                result = json.dumps({"error": "Arguments were not valid JSON."})
                            else:
                                result, _ = run_tool(session.cart, call["function"]["name"], args)
                            session.messages.append({"role": "tool", "tool_call_id": call["id"],
                                                     "name": call["function"]["name"], "content": result})
            except Exception:
                # Model server down or the conversation outgrew its context: undo this turn
                # so the visitor can try again. Cart changes made by tools are kept.
                del session.messages[before:]
                raise HTTPException(502, "The order taker is not responding right now. Please try again.")
            if session.messages[-1]["role"] == "tool":
                # Ran out of tool rounds without a closing reply.
                session.messages.append({"role": "assistant", "content": FALLBACK})
                replies.append(FALLBACK)
            elif not replies:
                session.messages[-1]["content"] = FALLBACK
                replies.append(FALLBACK)
            session.turns += 1
            session.touched = time.monotonic()
            record(session, said, replies, session.messages[before:])
            return {"replies": replies, **state(session)}

    return app
