"""The tools the agent can call: their declarations and what they do."""

import json

from .menu import SIZES
from .order import Cart, ToolError


def _fn(name: str, description: str, properties: dict, required: list[str]) -> dict:
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": {"type": "object", "properties": properties, "required": required},
        },
    }


CATEGORIES = ["veg-biryani-pulav", "non-veg-biryani", "non-veg-pulav", "non-veg-starters", "extras"]
_ITEM = {"type": "string", "description": "Item id from search_menu."}
_SIZE = {"type": "string", "enum": SIZES, "description": "Only for items sold in sizes."}

TOOLS: list[dict] = [
    _fn(
        "search_menu",
        "Search the menu by dish name or description. Tolerates misspellings and other names for a "
        "dish. Returns matching items with ids, prices, and whether each is served today. A note "
        "says when nothing matches, which means the restaurant does not serve it.",
        {"query": {"type": "string", "description": "Dish name or words, e.g. 'mutton biryani'."}},
        ["query"],
    ),
    _fn(
        "get_menu",
        "List the menu with prices and whether each item is served today. "
        "Give a category to list only that part of the menu.",
        {"category": {"type": "string", "enum": CATEGORIES}},
        [],
    ),
    _fn(
        "add_item",
        "Add an item to the cart. Adding an item already in the cart increases its quantity.",
        {"item_id": _ITEM, "quantity": {"type": "integer", "minimum": 1}, "size": _SIZE},
        ["item_id", "quantity"],
    ),
    _fn(
        "update_item",
        "Set the quantity of an item already in the cart. A quantity of 0 removes it.",
        {"item_id": _ITEM, "quantity": {"type": "integer", "minimum": 0}, "size": _SIZE},
        ["item_id", "quantity"],
    ),
    _fn(
        "remove_item",
        "Remove an item from the cart.",
        {"item_id": _ITEM, "size": _SIZE},
        ["item_id"],
    ),
    _fn("view_cart", "Show the cart lines and the total.", {}, []),
    _fn(
        "place_order",
        "Place the order with the current cart. Call only after the customer has confirmed it. "
        "The order cannot be changed afterwards.",
        {},
        [],
    ),
    _fn(
        "send_payment_link",
        "Send a payment link for the placed order to the customer's mobile number. Call only after "
        "place_order, and only when the customer wants to pay by link.",
        {"phone_number": {"type": "string", "description": "10-digit Indian mobile number."}},
        ["phone_number"],
    ),
]

_ARGS = {t["function"]["name"]: t["function"]["parameters"] for t in TOOLS}


def _check(name: str, args) -> None:
    if not isinstance(args, dict):
        raise ToolError("Arguments must be a JSON object.")
    schema = _ARGS[name]
    for key in schema["required"]:
        if key not in args:
            raise ToolError(f"Missing argument '{key}'.")
    for key, value in args.items():
        if key not in schema["properties"]:
            raise ToolError(f"Unknown argument '{key}'.")
        kind = schema["properties"][key]["type"]
        if kind == "integer" and (not isinstance(value, int) or isinstance(value, bool)):
            raise ToolError(f"'{key}' must be an integer.")
        if kind == "string" and not isinstance(value, str):
            raise ToolError(f"'{key}' must be a string.")


def run_tool(cart: Cart, name: str, args) -> tuple[str, bool]:
    """Run one tool call. Returns the result as JSON text and whether the call was valid."""
    try:
        if name not in _ARGS:
            raise ToolError(f"Unknown tool '{name}'.")
        _check(name, args)
        size = args.get("size")
        menu = cart.menu

        def listing(items) -> dict:
            return {"items": [
                {"item_id": item.id, "name": item.name,
                 **({"prices": item.prices} if item.sized else {"price": item.price}),
                 "served_today": menu.available(item.id, cart.day)}
                for item in items
            ]}

        if name == "search_menu":
            found, exact = menu.search(args["query"])
            result = listing(found)
            if not found:
                result["note"] = f"Nothing on the menu matches '{args['query']}'. We do not serve it."
            elif not exact:
                result["note"] = (f"No item matches all of '{args['query']}'. These are the closest; "
                                  "if none is what the customer means, we do not serve it.")
        elif name == "get_menu":
            category = args.get("category")
            if category is not None and category not in CATEGORIES:
                raise ToolError(f"Unknown category. Use one of: {', '.join(CATEGORIES)}.")
            result = listing(i for i in menu.items.values() if category in (None, i.category))
        elif name == "send_payment_link":
            sent_to = cart.send_payment_link(args["phone_number"])
            result = {"status": "sent", "sent_to": sent_to, "amount": cart.total(),
                      "currency": menu.currency}
        elif name == "add_item":
            cart.add(args["item_id"], args["quantity"], size)
            result = cart.view()
        elif name == "update_item":
            cart.set_quantity(args["item_id"], args["quantity"], size)
            result = cart.view()
        elif name == "remove_item":
            cart.remove(args["item_id"], size)
            result = cart.view()
        elif name == "view_cart":
            result = cart.view()
        else:  # place_order
            cart.place()
            result = {"status": "placed", **cart.view()}
        return json.dumps(result, ensure_ascii=False), True
    except ToolError as error:
        return json.dumps({"error": str(error)}), False
