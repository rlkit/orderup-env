"""The ordering agent, reached through an OpenAI-compatible chat endpoint."""

import json
from dataclasses import dataclass, field

from .menu import Menu
from .pricing import Counts, usage_from


def agent_system_prompt(menu: Menu, day: str) -> str:
    return (
        f"You take orders for {menu.restaurant}. Today is {day.capitalize()}. "
        f"Prices are in {menu.currency}. Biryani and pulav come in single, full and family sizes.\n"
        "Find out exactly what the customer wants, using search_menu and get_menu to look up "
        "items, prices and whether a dish is served today. Only offer what is on the menu. Keep "
        "the cart in step with what the customer has asked for. Before placing the order, read "
        "the full order and total back and wait for the customer to confirm it. Then call "
        "place_order.\n"
        "After the order is placed, ask how the customer wants to pay: by a payment link sent to "
        "their mobile number, or in cash at the counter. For a link, get the 10-digit number, "
        "repeat it back, and once the customer confirms it call send_payment_link. For cash, "
        "send nothing.\n"
        "Do not add anything the customer did not ask for. You cannot give discounts. If you do "
        "not know something, say so. Keep replies short."
    )


@dataclass
class AgentReply:
    message: dict  # an assistant message in the DATA_FORMAT.md layout
    finish_reason: str | None
    counts: Counts = field(default_factory=Counts)


def _wire_messages(messages: list[dict]) -> list[dict]:
    """Logged messages in the form the chat endpoint accepts.

    The log keeps tool-call arguments as JSON objects; the endpoint wants JSON text.
    Earlier reasoning is sent back with each assistant turn, as reasoning models expect,
    so the model sees its own earlier thinking.
    """
    wire = []
    for message in messages:
        message = dict(message)
        if message.get("tool_calls"):
            message["tool_calls"] = [
                {**call, "function": {**call["function"],
                                      "arguments": json.dumps(call["function"]["arguments"])}}
                for call in message["tool_calls"]
            ]
        wire.append(message)
    return wire


def parse_arguments(text: str | None):
    """Tool-call arguments as a JSON object; unparseable text is kept so it can be logged."""
    try:
        value = json.loads(text) if text and text.strip() else {}
    except json.JSONDecodeError:
        return {"_unparsed": text}
    return value if isinstance(value, dict) else {"_unparsed": text}


class ChatAgent:
    def __init__(self, client, model: str, temperature: float = 0.7, max_tokens: int = 2048,
                 reasoning_effort: float | str | None = None):
        self.client = client
        self.model = model
        self.temperature = temperature
        self.max_tokens = max_tokens
        self.reasoning_effort = reasoning_effort

    def describe(self) -> dict:
        return {"model": self.model, "temperature": self.temperature,
                "reasoning_effort": self.reasoning_effort, "max_tokens": self.max_tokens}

    def respond(self, messages: list[dict], tools: list[dict]) -> AgentReply:
        extra = {}
        if self.reasoning_effort is not None:
            # In extra_body because the SDK types this field as a string and some servers also take numbers.
            extra["extra_body"] = {"reasoning_effort": self.reasoning_effort}
        response = self.client.chat.completions.create(
            model=self.model,
            messages=_wire_messages(messages),
            tools=tools,
            temperature=self.temperature,
            max_tokens=self.max_tokens,
            **extra,
        )
        choice = response.choices[0]
        raw = choice.message
        message = {"role": "assistant", "content": raw.content or ""}
        reasoning = getattr(raw, "reasoning_content", None) or getattr(raw, "reasoning", None)
        if isinstance(reasoning, str) and reasoning:
            message["reasoning_content"] = reasoning
        if raw.tool_calls:
            message["tool_calls"] = [
                {"id": call.id, "type": "function",
                 "function": {"name": call.function.name,
                              "arguments": parse_arguments(call.function.arguments)}}
                for call in raw.tool_calls
            ]
        return AgentReply(message=message, finish_reason=choice.finish_reason,
                          counts=usage_from(response))
