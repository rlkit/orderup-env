"""The restaurant menu: items, sizes, prices, and which days an item is served."""

import os
import json
import re
from difflib import SequenceMatcher
from dataclasses import dataclass
from pathlib import Path

from .config import MENU_PATH

DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
SIZES = ["single", "full", "family"]


@dataclass(frozen=True)
class Item:
    id: str
    name: str
    category: str
    diet: str
    protein: str | None
    description: str
    prices: dict[str, int] | None  # by size, for items sold in sizes
    price: int | None  # for items with one price
    rules: tuple[str, ...]

    @property
    def sized(self) -> bool:
        return self.prices is not None

    def price_for(self, size: str | None) -> int:
        if self.sized:
            return self.prices[size]
        return self.price


class Menu:
    def __init__(self, data: dict):
        # RESTAURANT_NAME overrides the name in the menu file; it appears in both system prompts.
        self.restaurant: str = os.environ.get("RESTAURANT_NAME") or data["restaurant"]
        self.currency: str = data["currency"]
        self.rules: dict[str, list[str]] = {
            name: rule["days"] for name, rule in data["availability_rules"].items()
        }
        self.items: dict[str, Item] = {}
        for raw in data["items"]:
            self.items[raw["id"]] = Item(
                id=raw["id"],
                name=raw["name"],
                category=raw["category"],
                diet=raw["diet"],
                protein=raw.get("protein"),
                description=raw.get("description", ""),
                prices=raw.get("prices"),
                price=raw.get("price"),
                rules=tuple(raw.get("availability_rules", [])),
            )

    @classmethod
    def load(cls, path: Path = MENU_PATH) -> "Menu":
        return cls(json.loads(path.read_text()))

    def available(self, item_id: str, day: str) -> bool:
        """An item is served on a day only if every rule it carries allows that day."""
        return all(day in self.rules[rule] for rule in self.items[item_id].rules)

    def available_days(self, item_id: str) -> list[str]:
        return [day for day in DAYS if self.available(item_id, day)]

    def search(self, query: str, limit: int = 8) -> tuple[list[Item], bool]:
        """Items matching the query, best first, and whether they match every word of it.

        Matching is forgiving: misspellings ("chiken biriyani"), other names for the same
        thing ("shrimp" for prawns, "goat" for mutton, "soda" for cool drinks) and filler
        words are all tolerated. If no item matches every word, the closest partial
        matches are returned with the flag False. An empty list means nothing is close.
        """
        words = _query_words(query)
        if not words:
            return [], False
        scored = []
        for position, item in enumerate(self.items.values()):
            name_words, other_words = _item_words(item)
            hits, score = 0, 0.0
            for word in words:
                in_name = _best(word, name_words)
                elsewhere = _best(word, other_words)
                if in_name or elsewhere:
                    hits += 1
                    score += max(2 * in_name, elsewhere)
            if hits:
                # Ties go to the shorter name: "prawns fry" means Prawns Fry before Prawns Fry Biryani.
                scored.append((hits == len(words), score, -len(name_words), -position, item))
        full = [row for row in scored if row[0]]
        rows = sorted(full or scored, key=lambda row: row[1:4], reverse=True)
        if not full and rows:
            rows = [row for row in rows if row[1] >= rows[0][1] / 2]  # drop weak partial matches
        return [row[4] for row in rows[:limit]], bool(full)


# Other words customers use for what the menu calls something else.
_SYNONYMS = {
    "shrimp": "prawns", "shrimps": "prawns", "prawn": "prawns",
    "goat": "mutton", "lamb": "mutton",
    "soda": "cool", "coke": "cool", "pop": "cool", "soft": "cool", "cola": "cool", "pepsi": "cool",
    "drink": "drinks", "beverage": "drinks",
    "pilaf": "pulav", "pulao": "pulav", "pilau": "pulav",
    "chili": "chilly", "chilli": "chilly",
    "vegetarian": "veg", "veggie": "veg", "vegetable": "veg", "vegetables": "veg",
    "spl": "special", "eggs": "egg", "pieces": "piece", "starter": "starters", "appetizer": "starters",
    "appetizers": "starters", "extra": "extras", "sides": "extras", "side": "extras",
    "bottled": "bottle", "fried": "fry", "roasted": "roast",
}
_FILLER = {"the", "a", "an", "one", "two", "some", "of", "with", "and", "or", "for", "please", "size",
           "single", "full", "family", "small", "medium", "large", "order", "plate", "style", "dish",
           "dishes", "item", "items", "menu", "today", "any", "all", "your", "have", "do", "you", "what"}


def _normal(word: str) -> str:
    return _SYNONYMS.get(word, word)


def _query_words(query: str) -> list[str]:
    words = [_normal(w) for w in re.findall(r"[a-z0-9]+", query.lower())]
    return [w for w in dict.fromkeys(words) if w not in _FILLER]


def _item_words(item: Item) -> tuple[set[str], set[str]]:
    name = {_normal(w) for w in re.findall(r"[a-z0-9]+", item.name.lower())}
    other = {_normal(w) for w in re.findall(r"[a-z0-9]+", item.category)} - {"non", "veg"}
    if item.protein:
        other.add(_normal(item.protein))
    if item.diet == "veg" and item.category != "extras":
        other.add("veg")
    return name, other


def _best(word: str, candidates: set[str]) -> float:
    """How well a query word matches any of an item's words: 1 exact, lower for near misses, 0 none."""
    if word in candidates:
        return 1.0
    if len(word) <= 3:  # short words ("veg", "egg", "65") must match exactly
        return 0.0
    best = max((SequenceMatcher(None, word, c).ratio() for c in candidates if len(c) > 3), default=0.0)
    return best if best >= 0.8 else 0.0
