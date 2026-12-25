"""The cart the agent edits through tools, and the order it turns into."""

from .menu import SIZES, Menu


class ToolError(Exception):
    """A tool call the environment rejects. The message is shown to the agent."""


class Cart:
    def __init__(self, menu: Menu, day: str):
        self.menu = menu
        self.day = day
        self.lines: dict[tuple[str, str | None], int] = {}
        self.placed = False
        self.payment_links: list[str] = []  # phone numbers a payment link was sent to

    def _key(self, item_id: str, size: str | None) -> tuple[str, str | None]:
        item = self.menu.items.get(item_id)
        if item is None:
            raise ToolError(f"Unknown item_id '{item_id}'. Use search_menu to find the right id.")
        if item.sized:
            if size not in SIZES:
                raise ToolError(f"'{item.name}' needs a size: one of {', '.join(SIZES)}.")
            return item_id, size
        if size is not None:
            raise ToolError(f"'{item.name}' has one price and takes no size.")
        return item_id, None

    def _check_open(self) -> None:
        if self.placed:
            raise ToolError("The order has already been placed and cannot be changed.")

    def add(self, item_id: str, quantity: int, size: str | None) -> None:
        self._check_open()
        key = self._key(item_id, size)
        if quantity < 1:
            raise ToolError("quantity must be at least 1.")
        if not self.menu.available(item_id, self.day):
            days = ", ".join(self.menu.available_days(item_id)) or "no day"
            raise ToolError(
                f"'{self.menu.items[item_id].name}' is not served today. It is served on: {days}."
            )
        self.lines[key] = self.lines.get(key, 0) + quantity

    def set_quantity(self, item_id: str, quantity: int, size: str | None) -> None:
        self._check_open()
        key = self._key(item_id, size)
        if key not in self.lines:
            have = ", ".join(f"{i} ({s})" if s else i for i, s in self.lines) or "nothing"
            raise ToolError(f"That item and size is not in the cart. The cart has: {have}. To change a "
                            "size, remove the old line and add the new size.")
        if quantity < 0:
            raise ToolError("quantity cannot be negative.")
        if quantity == 0:
            del self.lines[key]
        else:
            self.lines[key] = quantity

    def remove(self, item_id: str, size: str | None) -> None:
        self.set_quantity(item_id, 0, size)

    def place(self) -> None:
        self._check_open()
        if not self.lines:
            raise ToolError("The cart is empty. Add items before placing the order.")
        self.placed = True

    def send_payment_link(self, phone_number: str) -> str:
        if not self.placed:
            raise ToolError("Place the order before sending a payment link.")
        digits = normalise_phone(phone_number)
        if digits is None:
            raise ToolError("phone_number must be a 10-digit Indian mobile number.")
        self.payment_links.append(digits)
        return digits

    def total(self) -> int:
        return sum(
            self.menu.items[item_id].price_for(size) * quantity
            for (item_id, size), quantity in self.lines.items()
        )

    def view(self) -> dict:
        return {
            "lines": [
                {
                    "item_id": item_id,
                    "name": self.menu.items[item_id].name,
                    **({"size": size} if size else {}),
                    "quantity": quantity,
                    "line_total": self.menu.items[item_id].price_for(size) * quantity,
                }
                for (item_id, size), quantity in self.lines.items()
            ],
            "total": self.total(),
            "currency": self.menu.currency,
            "placed": self.placed,
        }

    def as_order(self) -> dict:
        """The order in the layout DATA_FORMAT.md uses for goals and final orders."""
        return {
            "lines": [
                {"item_id": item_id, "quantity": quantity, "options": {"size": size} if size else {}}
                for (item_id, size), quantity in self.lines.items()
            ]
        }


def normalise_phone(text: str) -> str | None:
    """A phone number as its 10 digits, or None if it is not a valid Indian mobile number."""
    digits = "".join(ch for ch in str(text) if ch.isdigit())
    if len(digits) == 12 and digits.startswith("91"):
        digits = digits[2:]
    elif len(digits) == 11 and digits.startswith("0"):
        digits = digits[1:]
    return digits if len(digits) == 10 and digits[0] in "6789" else None


def order_counts(order: dict) -> dict[tuple[str, str | None], int]:
    """An order as {(item, size): quantity}, so two orders compare regardless of line order."""
    counts: dict[tuple[str, str | None], int] = {}
    for line in order.get("lines", []):
        key = (line["item_id"], (line.get("options") or {}).get("size"))
        counts[key] = counts.get(key, 0) + line["quantity"]
    return {key: quantity for key, quantity in counts.items() if quantity}
