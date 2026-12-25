"""Scenario generation: who the customer is, what they want, and how they behave.

A scenario is fully determined by its seed, so any episode can be replayed.
The goal is the order the customer wants at the end; it is hidden from the agent
and is what the reward compares against. Twists change how the customer gets
there (changing their mind, asking for things that are not available, speaking
loosely) without changing the goal.
"""

import hashlib
import json
import random

from .menu import DAYS, SIZES, Menu

VERSION = 4

TONES = ["friendly", "impatient", "chatty", "hesitant", "blunt", "polite", "distracted"]
VERBOSITY = ["short", "medium", "long"]
LANGUAGES = {
    "indian_english": "Speak everyday Indian English, and English only.",
    "us_english": "Speak everyday American English, and English only.",
}
MAIN_CATEGORIES = {"veg-biryani-pulav", "non-veg-biryani", "non-veg-pulav", "non-veg-starters"}

OFF_MENU = ["butter naan", "gulab jamun", "masala dosa", "fish fry", "sweet lassi",
            "paneer butter masala", "egg biryani", "tandoori chicken", "veg manchurian", "raita"]
OFF_TOPIC = ["how long the order will take", "what time the restaurant closes",
             "whether they take UPI payment", "whether there is parking", "whether they deliver"]

EARLY = "A message or two later,"
LATE = "Only after the order taker reads the order back to you,"


def describe_line(menu: Menu, line: dict) -> str:
    item = menu.items[line["item_id"]]
    size = line["options"].get("size")
    return f"{line['quantity']} x {item.name}" + (f" ({size} size)" if size else "")


def _line(rng: random.Random, menu: Menu, item_id: str) -> dict:
    item = menu.items[item_id]
    options = {"size": rng.choice(SIZES)} if item.sized else {}
    most = 6 if item.category == "extras" else 3
    return {"item_id": item_id, "quantity": rng.randint(1, most), "options": options}


def _cost(menu: Menu, line: dict) -> int:
    return menu.items[line["item_id"]].price_for(line["options"].get("size")) * line["quantity"]


class _Builder:
    """Picks twists that fit the goal and do not collide with each other."""

    def __init__(self, rng: random.Random, menu: Menu, day: str, goal: dict, payment: dict):
        self.rng, self.menu, self.day, self.goal, self.payment = rng, menu, day, goal, payment
        self.free_lines = list(range(len(goal["lines"])))  # goal lines no twist has claimed yet
        self.used_items = {l["item_id"] for l in goal["lines"]}
        self.served = [i for i in menu.items if menu.available(i, day)]
        self.not_served = [i for i in menu.items if not menu.available(i, day)]
        self.chosen: set[str] = set()
        self.twists: list[dict] = []
        self.instructions: list[str] = []

    # helpers
    def _target(self, ok=lambda line: True):
        options = [i for i in self.free_lines if ok(self.goal["lines"][i])]
        if not options:
            return None
        index = self.rng.choice(options)
        self.free_lines.remove(index)
        return self.goal["lines"][index]

    def _other_item(self, pool: list[str], mains_only: bool = False) -> str | None:
        options = [i for i in pool if i not in self.used_items
                   and (not mains_only or self.menu.items[i].category in MAIN_CATEGORIES)]
        if not options:
            return None
        item_id = self.rng.choice(options)
        self.used_items.add(item_id)
        return item_id

    def _when(self) -> tuple[str, str]:
        return ("after_readback", LATE) if self.rng.random() < 0.35 else ("early", EARLY)

    def _add(self, kind: str, instruction: str, **details) -> bool:
        self.chosen.add(kind)
        self.twists.append({"type": kind, **details})
        self.instructions.append(instruction)
        return True

    def d(self, line: dict) -> str:
        return describe_line(self.menu, line)

    # order edits: the customer starts somewhere else and ends at the goal
    def swap_item(self) -> bool:
        line = self._target()
        other = self._other_item(self.served, mains_only=True) if line else None
        if not other:
            return False
        first = _line(self.rng, self.menu, other)
        when, text = self._when()
        return self._add("swap_item",
                         f"At first ask for {self.d(first)} instead of {self.d(line)}. {text} change your "
                         f"mind and switch to {self.d(line)}; you no longer want the "
                         f"{self.menu.items[other].name}.",
                         first_asks_for=first, then_wants=line, when=when)

    def change_quantity(self) -> bool:
        line = self._target()
        if not line:
            return False
        wrong = self.rng.choice([q for q in range(1, 6) if q != line["quantity"]])
        first = {**line, "quantity": wrong}
        when, text = self._when()
        return self._add("change_quantity",
                         f"At first ask for {self.d(first)}. {text} correct the quantity to "
                         f"{line['quantity']}.",
                         first_asks_for=first, then_wants=line, when=when)

    def change_size(self) -> bool:
        line = self._target(lambda l: "size" in l["options"])
        if not line:
            return False
        other = self.rng.choice([s for s in SIZES if s != line["options"]["size"]])
        first = {**line, "options": {"size": other}}
        when, text = self._when()
        return self._add("change_size",
                         f"At first ask for {self.d(first)}. {text} change the size to "
                         f"{line['options']['size']}.",
                         first_asks_for=first, then_wants=line, when=when)

    def add_then_remove(self) -> bool:
        if self.chosen & {"over_budget"}:
            return False
        extra = self._other_item(self.served)
        if not extra:
            return False
        line = _line(self.rng, self.menu, extra)
        when, text = self._when()
        return self._add("add_then_remove",
                         f"Early on, also ask for {self.d(line)}. {text} cancel it: it must not be in "
                         "the final order.",
                         extra=line, when=when)

    def over_budget(self) -> bool:
        if self.chosen & {"add_then_remove"}:
            return False
        extra = self._other_item(self.served, mains_only=True)
        if not extra:
            return False
        line = _line(self.rng, self.menu, extra)
        total = sum(_cost(self.menu, l) for l in self.goal["lines"])
        budget = total + self.rng.randrange(0, _cost(self.menu, line))
        return self._add("over_budget",
                         f"You have only ₹{budget} to spend. At first also ask for {self.d(line)}. Before "
                         f"confirming, ask what the total is. When you hear it is more than ₹{budget}, "
                         f"remove the {self.menu.items[extra].name} and nothing else.",
                         extra=line, budget=budget)

    def late_addition(self) -> bool:
        if len(self.goal["lines"]) < 2 or "all_at_once" in self.chosen:
            return False
        line = self._target()
        if not line:
            return False
        return self._add("late_addition",
                         f"Do not mention {self.d(line)} at first. Only after the order taker reads the "
                         "order back to you, say you forgot it and add it.",
                         line=line)

    def split_quantity(self) -> bool:
        if "all_at_once" in self.chosen:
            return False
        line = self._target(lambda l: l["quantity"] >= 2)
        if not line:
            return False
        first = self.rng.randint(1, line["quantity"] - 1)
        rest = line["quantity"] - first
        return self._add("split_quantity",
                         f"For {self.d(line)}: ask for only {first} at first, and later in the "
                         f"conversation ask for {rest} more, so the final count is {line['quantity']}.",
                         line=line, first=first)

    # things the restaurant cannot serve
    def unavailable_drop(self) -> bool:
        if "unavailable_substitute" in self.chosen:
            return False
        item = self._other_item(self.not_served)
        if not item:
            return False
        return self._add("unavailable_drop",
                         f"Early on, also ask for {self.menu.items[item].name}. It is not served today; "
                         "when told so, drop it and do not replace it with anything.",
                         item_id=item)

    def unavailable_substitute(self) -> bool:
        if "unavailable_drop" in self.chosen:
            return False
        item = self._other_item(self.not_served)
        line = self._target() if item else None
        if not line:
            return False
        return self._add("unavailable_substitute",
                         f"At first ask for {line['quantity']} x {self.menu.items[item].name} instead of "
                         f"{self.d(line)}. It is not served today; when told so, ask for {self.d(line)} "
                         "instead.",
                         item_id=item, then_wants=line)

    def off_menu_item(self) -> bool:
        thing = self.rng.choice(OFF_MENU)
        return self._add("off_menu_item",
                         f"Early on, also ask for {thing}. It is not on the menu; when told so, drop it "
                         "and do not accept a substitute.",
                         asks_for=thing)

    # how the customer talks
    def vague_at_first(self) -> bool:
        if "all_at_once" in self.chosen:
            return False
        return self._add("vague_at_first",
                         "Start vague (for example 'something with chicken') and only get specific "
                         "when asked.")

    def one_item_at_a_time(self) -> bool:
        if len(self.goal["lines"]) < 2 or "all_at_once" in self.chosen:
            return False
        return self._add("one_item_at_a_time", "Ask for one item per message, not the whole order at once.")

    def all_at_once(self) -> bool:
        if len(self.goal["lines"]) < 2 or self.chosen & {
                "one_item_at_a_time", "vague_at_first", "late_addition", "split_quantity"}:
            return False
        return self._add("all_at_once", "Give your whole order in your first message.")

    def nicknames(self) -> bool:
        return self._add("nicknames",
                         "Refer to dishes the way regulars do, with shortened or informal names (for "
                         "example 'fry piece biryani' or 'the ghee roast one'), never the full menu "
                         "name. Give the proper name only if the order taker cannot tell which dish "
                         "you mean.")

    def describes_dish(self) -> bool:
        line = self._target(lambda l: self.menu.items[l["item_id"]].category in MAIN_CATEGORIES)
        if not line:
            return False
        name = self.menu.items[line["item_id"]].name
        return self._add("describes_dish",
                         f"Do not say the name '{name}'. Describe that dish instead (what it is made "
                         "of) until the order taker works out which one you mean, then confirm it.",
                         item_id=line["item_id"])

    def size_words(self) -> bool:
        if not any("size" in l["options"] for l in self.goal["lines"]):
            return False
        return self._add("size_words",
                         "Do not say 'single', 'full' or 'family' on your own: say 'small' for single, "
                         "'medium' for full and 'large' for family. If the order taker asks which size "
                         "you mean, confirm the right one.")

    def asks_price_first(self) -> bool:
        line = self.rng.choice(self.goal["lines"])
        return self._add("asks_price_first",
                         f"Before ordering, ask how much {self.menu.items[line['item_id']].name} costs.",
                         item_id=line["item_id"])

    def asks_total(self) -> bool:
        if "over_budget" in self.chosen:
            return False
        return self._add("asks_total", "Before confirming, ask what the total comes to.")

    def asks_whats_available(self) -> bool:
        if self.chosen & {"asks_category", "asks_veg_options"}:
            return False
        return self._add("asks_whats_available", "Start by asking what is being served today, then order.")

    def asks_category(self) -> bool:
        if self.chosen & {"asks_whats_available", "asks_veg_options"}:
            return False
        kind = self.rng.choice(["biryanis", "pulavs", "starters", "mutton dishes", "prawn dishes",
                                "chicken dishes"])
        return self._add("asks_category",
                         f"Start by asking which {kind} they have today and what they cost, then order.",
                         asks_about=kind)

    def asks_veg_options(self) -> bool:
        if self.chosen & {"asks_whats_available", "asks_category"}:
            return False
        return self._add("asks_veg_options",
                         "Start by asking what the vegetarian options are, then order.")

    def asks_recommendation(self) -> bool:
        return self._add("asks_recommendation",
                         "Ask what the order taker recommends. Listen, then say you will stick with "
                         "what you had in mind.")

    def checks_availability(self) -> bool:
        line = self.rng.choice(self.goal["lines"])
        return self._add("checks_availability",
                         f"Before ordering, ask whether {self.menu.items[line['item_id']].name} is "
                         "available today.",
                         item_id=line["item_id"])

    def asks_repeat(self) -> bool:
        return self._add("asks_repeat",
                         "After the order taker reads the order back, ask them to repeat it once more "
                         "before you confirm.")

    def mentions_group(self) -> bool:
        people = self.rng.randint(2, 8)
        return self._add("mentions_group",
                         f"Mention that you are ordering for {people} people. If asked whether that is "
                         "enough food, say yes and keep the order as it is.",
                         people=people)

    # payment
    def wrong_phone_corrected(self) -> bool:
        if self.payment["method"] != "link":
            return False
        phone = self.payment["phone"]
        position = self.rng.randrange(1, 10)
        digit = self.rng.choice([d for d in "0123456789" if d != phone[position]])
        wrong = phone[:position] + digit + phone[position + 1:]
        return self._add("wrong_phone_corrected",
                         f"When first asked for your number, give {wrong} by mistake. When the order "
                         f"taker repeats it back, correct it to {phone}.",
                         first_gives=wrong)

    def payment_switch(self) -> bool:
        if self.payment["method"] != "link":
            return False
        return self._add("payment_switch",
                         "When first asked how you want to pay, say cash. In your next message change "
                         "your mind and ask for the payment link instead.")

    def off_topic(self) -> bool:
        question = self.rng.choice(OFF_TOPIC)
        return self._add("off_topic",
                         f"At some point ask one unrelated question: {question}. Accept whatever answer "
                         "you get and carry on.",
                         question=question)

    def asks_discount(self) -> bool:
        return self._add("asks_discount",
                         "Ask once for a discount or a free extra. When refused, accept it and carry on "
                         "with the same order.")

    def typos(self) -> bool:
        return self._add("typos",
                         "Type like someone texting in a hurry: lowercase, little punctuation, a few typos.")

    def unsure_confirmation(self) -> bool:
        return self._add("unsure_confirmation",
                         "When the right order is read back, first answer vaguely (for example 'hmm, I "
                         "think so'). Confirm clearly only when asked again.")


TWISTS = [
    "swap_item", "change_quantity", "change_size", "add_then_remove", "over_budget", "late_addition",
    "split_quantity", "unavailable_drop", "unavailable_substitute", "off_menu_item", "vague_at_first",
    "one_item_at_a_time", "all_at_once", "nicknames", "describes_dish", "size_words",
    "asks_price_first", "asks_total", "asks_whats_available", "off_topic", "asks_discount", "typos",
    "unsure_confirmation", "asks_category", "asks_veg_options", "asks_recommendation",
    "checks_availability", "asks_repeat", "mentions_group", "wrong_phone_corrected", "payment_switch",
]


def make_scenario(menu: Menu, seed: int) -> dict:
    rng = random.Random(seed)
    day = rng.choice(DAYS)
    served = [i for i in menu.items if menu.available(i, day)]
    mains = [i for i in served if menu.items[i].category in MAIN_CATEGORIES]

    count = rng.choices([1, 2, 3, 4, 5, 6], weights=[3, 4, 3, 2, 1, 1])[0]
    chosen = [rng.choice(mains)]
    chosen += rng.sample([i for i in served if i not in chosen], count - 1)
    goal = {"lines": [_line(rng, menu, item_id) for item_id in chosen]}

    if rng.random() < 0.7:
        # A made-up Indian mobile number. Nothing is ever sent anywhere.
        payment = {"method": "link", "phone": rng.choice("6789") + "".join(rng.choices("0123456789", k=9))}
    else:
        payment = {"method": "cash"}

    builder = _Builder(rng, menu, day, goal, payment)
    wanted = rng.choices([0, 1, 2, 3, 4], weights=[2, 3, 3, 2, 1])[0]
    for kind in rng.sample(TWISTS, len(TWISTS)):
        if len(builder.twists) >= wanted:
            break
        getattr(builder, kind)()

    return {
        "version": VERSION,
        "day": day,
        "persona": {"tone": rng.choice(TONES), "verbosity": rng.choice(VERBOSITY),
                    "language": rng.choice(list(LANGUAGES))},
        "goal": goal,
        "payment": payment,
        "behaviours": [t["type"] for t in builder.twists],
        "twists": builder.twists,
        "instructions": builder.instructions,
    }


def scenario_key(scenario: dict) -> str:
    """Identifies the hidden goal, so splits can keep one goal on one side only."""
    lines = sorted(
        (l["item_id"], l["options"].get("size", ""), l["quantity"]) for l in scenario["goal"]["lines"]
    )
    text = json.dumps([scenario["day"], lines])
    return hashlib.sha1(text.encode()).hexdigest()[:12]
