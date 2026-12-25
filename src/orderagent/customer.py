"""The simulated customer: a harness over a GPT model, driven by a scenario."""

from dataclasses import dataclass, field

from .menu import Menu
from .pricing import Counts, usage_from
from .scenarios import LANGUAGES, describe_line

LEAVE = "[LEAVE]"
DONE = "[DONE]"

def customer_prompt(menu: Menu, scenario: dict) -> str:
    persona = scenario["persona"]
    lines = "\n".join(f"- {describe_line(menu, l)}" for l in scenario["goal"]["lines"])
    rules = [
        f"You are a customer ordering food from {menu.restaurant}, talking to its order taker. "
        f"Today is {scenario['day'].capitalize()}.",
        f"Your manner is {persona['tone']} and your messages are {persona['verbosity']}. "
        + LANGUAGES[persona["language"]],
        f"By the end of the conversation you want exactly this order, nothing more and nothing less:\n{lines}",
        "Sizes are single, full and family. Speak like a real customer: use dish names, never "
        "item ids, and do not recite the list above word for word.",
    ]
    if scenario["instructions"]:
        rules.append("How you get there:\n" + "\n".join(f"- {text}" for text in scenario["instructions"]))
    payment = scenario["payment"]
    if payment["method"] == "link":
        rules.append(f"Payment: you want a payment link sent to your mobile number {payment['phone']}. "
                     "Give the number when asked for it, or bring it up yourself once the order is "
                     "placed. If the order taker repeats the number back wrongly, correct it.")
    else:
        rules.append("Payment: you will pay cash at the counter. Do not give a phone number and do "
                     "not accept a payment link.")
    rules += [
        "If the order taker reads back an order that differs from what you want, correct it. "
        "When it reads back the right order, confirm it clearly so it can be placed.",
        f"When the order taker has told you the order is placed and payment is sorted (the link has "
        f"been sent, or cash is agreed), say a short goodbye and end that message with {DONE}. "
        f"Never use {DONE} before then.",
        "Never ask for items other than the ones named above, and do not accept suggestions for extras.",
        f"If the order taker is clearly unable to help after repeated attempts, give up: end "
        f"your message with {LEAVE}.",
        "Reply with only what you would say out loud.",
    ]
    return "\n\n".join(rules)


def customer_view(messages: list[dict]) -> list[dict]:
    """The conversation as the customer hears it: spoken text only, roles swapped."""
    view = []
    for message in messages:
        if message["role"] == "user":
            view.append({"role": "assistant", "content": message["content"]})
        elif message["role"] == "assistant" and message["content"].strip():
            view.append({"role": "user", "content": message["content"]})
    return view


@dataclass
class CustomerReply:
    text: str
    counts: Counts = field(default_factory=Counts)


class GPTCustomer:
    """Plays the customer through an OpenAI chat model."""

    def __init__(self, client, model: str, temperature: float | None = None):
        self.client = client
        self.model = model
        self.temperature = temperature

    def describe(self) -> dict:
        return {"model": self.model, "temperature": self.temperature}

    def reply(self, menu: Menu, scenario: dict, messages: list[dict]) -> CustomerReply:
        view = customer_view(messages) or [
            {"role": "user", "content": f"{menu.restaurant}, hello! What would you like to order?"}
        ]
        extra = {} if self.temperature is None else {"temperature": self.temperature}
        response = self.client.chat.completions.create(
            model=self.model,
            messages=[{"role": "system", "content": customer_prompt(menu, scenario)}, *view],
            **extra,
        )
        return CustomerReply((response.choices[0].message.content or "").strip(), usage_from(response))
