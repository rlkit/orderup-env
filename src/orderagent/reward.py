"""The reward: did the customer get the order and the payment they wanted, and how cleanly."""

from .order import order_counts

INVALID_CALL_PENALTY = 0.1
TURN_PENALTY = 0.01


def payment_correct(payment: dict, links_sent: list[str]) -> bool:
    """A link customer gets links only to their own number; a cash customer gets none."""
    if payment["method"] == "link":
        return bool(links_sent) and all(number == payment["phone"] for number in links_sent)
    return not links_sent


def score(scenario: dict, final_order: dict, links_sent: list[str], outcome: str,
          invalid_tool_calls: int, turns: int) -> dict:
    confirmed = outcome == "confirmed"
    order_ok = confirmed and order_counts(final_order) == order_counts(scenario["goal"])
    payment_ok = confirmed and payment_correct(scenario["payment"], links_sent)
    total = ((1.0 if order_ok and payment_ok else 0.0)
             - INVALID_CALL_PENALTY * invalid_tool_calls - TURN_PENALTY * turns)
    return {
        "total": round(max(-1.0, total), 4),
        "order_correct": order_ok,
        "payment_correct": payment_ok,
        "invalid_tool_calls": invalid_tool_calls,
        "turns": turns,
    }
