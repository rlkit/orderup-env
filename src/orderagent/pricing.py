"""What an episode costs: token usage on each side, priced per million tokens."""

from dataclasses import dataclass

from .config import setting

# USD per million tokens: (input, cached input, output, cache write).
# Where a provider has no separate cache-write rate, it is the input rate.
Price = tuple[float, float, float, float]
PRICES: dict[str, Price] = {
    "Inkling-2-Mini": (0.15, 0.015, 0.50, 0.15),
    "gpt-6.2-sol": (2.20, 0.11, 11.00, 2.75),
    "gpt-5.4-mini": (0.75, 0.075, 4.50, 0.75),  # OpenAI API
    "gpt-4.1-mini": (0.40, 0.10, 1.60, 0.40),  # OpenAI API
}


def price_for(model: str, override: str | None = None) -> Price | None:
    """The price for a model, or None if it is not known.

    `override` is "input,cached,output" or "input,cached,output,cache_write" in USD
    per million tokens (AGENT_PRICE / CUSTOMER_PRICE).
    """
    if override:
        parts = [float(p) for p in override.split(",")]
        if len(parts) not in (3, 4):
            raise ValueError("A price override must be 'input,cached,output[,cache_write]' "
                             "in USD per million tokens.")
        return parts[0], parts[1], parts[2], parts[3] if len(parts) == 4 else parts[0]
    name = model.split(";")[0]  # drop a fine-tuned checkpoint path
    # Model ids carry provider prefixes and suffixes (us.openai.…, …:peft:262144:serving).
    for known, price in sorted(PRICES.items(), key=lambda kv: -len(kv[0])):
        if known in name:
            return price
    return None


def new_usage() -> dict:
    return {"calls": 0, "prompt_tokens": 0, "cached_tokens": 0, "cache_write_tokens": 0,
            "completion_tokens": 0}


def add_usage(usage: dict, counts: "Counts") -> None:
    usage["calls"] += 1
    usage["prompt_tokens"] += counts.prompt
    usage["cached_tokens"] += counts.cached
    usage["cache_write_tokens"] += counts.cache_write
    usage["completion_tokens"] += counts.completion


@dataclass
class Counts:
    """Token counts for one model call. prompt includes the cached and cache-write parts."""

    prompt: int = 0
    cached: int = 0
    completion: int = 0
    cache_write: int = 0


def usage_from(response) -> Counts:
    usage = getattr(response, "usage", None)
    if usage is None:
        return Counts()
    details = getattr(usage, "prompt_tokens_details", None)
    return Counts(
        prompt=getattr(usage, "prompt_tokens", 0) or 0,
        cached=getattr(details, "cached_tokens", 0) or 0,
        completion=getattr(usage, "completion_tokens", 0) or 0,
        cache_write=getattr(details, "cache_write_tokens", 0) or 0,
    )


def cost_usd(usage: dict, price: Price | None) -> float | None:
    if price is None:
        return None
    written = usage.get("cache_write_tokens", 0)
    fresh = usage["prompt_tokens"] - usage["cached_tokens"] - written
    dollars = (fresh * price[0] + usage["cached_tokens"] * price[1]
               + usage["completion_tokens"] * price[2] + written * price[3]) / 1e6
    return round(dollars, 6)


def episode_cost(agent_model: str, agent_usage: dict, customer_model: str, customer_usage: dict) -> dict:
    agent = cost_usd(agent_usage, price_for(agent_model, setting("AGENT_PRICE")))
    customer = cost_usd(customer_usage, price_for(customer_model, setting("CUSTOMER_PRICE")))
    total = None if agent is None or customer is None else round(agent + customer, 6)
    return {"agent_usd": agent, "customer_usd": customer, "total_usd": total}
