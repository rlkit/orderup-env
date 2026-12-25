"""Turn episode logs into SFT chat data, following DATA_FORMAT.md."""

import hashlib
import json
from pathlib import Path

from .scenarios import scenario_key


def rejection(episode: dict) -> str | None:
    """Why an episode is kept out of the SFT set, or None if it passes the quality bar."""
    if episode["outcome"] != "confirmed":
        return f"outcome_{episode['outcome']}"
    if not episode["reward"]["order_correct"]:
        return "wrong_order"
    if not episode["reward"].get("payment_correct", True):
        return "wrong_payment"
    if episode["reward"]["invalid_tool_calls"]:
        return "invalid_tool_calls"
    if "length" in episode["finish_reasons"]:
        return "cut_off_by_token_limit"
    problems = violations(episode["messages"], episode["tools"])
    return f"format: {problems[0]}" if problems else None


def violations(messages: list[dict], tools: list[dict]) -> list[str]:
    """Check a conversation against the rules the trainer relies on."""
    found = []
    declared = {t["function"]["name"] for t in tools}
    body = messages[1:] if messages and messages[0]["role"] == "system" else messages
    if any(m["role"] == "system" for m in body):
        found.append("system message is not first or appears more than once")
    if not body or body[0]["role"] != "user":
        found.append("first message is not from the user")
    if not body or body[-1]["role"] != "assistant":
        found.append("last message is not from the assistant")

    seen_ids: set[str] = set()
    pending: list[str] = []  # tool-call ids still waiting for their result
    for index, message in enumerate(body):
        role = message["role"]
        if not isinstance(message.get("content"), str):
            found.append(f"message {index}: content is not a string")
        if role == "tool":
            if not pending or message.get("tool_call_id") != pending[0]:
                found.append(f"message {index}: tool result does not match the next pending call")
            else:
                pending.pop(0)
            continue
        if pending:
            found.append(f"message {index}: tool call without a result before it")
            pending = []
        for call in message.get("tool_calls") or []:
            if role != "assistant":
                found.append(f"message {index}: only the assistant can call tools")
            if call["function"]["name"] not in declared:
                found.append(f"message {index}: undeclared tool {call['function']['name']}")
            if not isinstance(call["function"]["arguments"], dict):
                found.append(f"message {index}: arguments are not a JSON object")
            if call["id"] in seen_ids:
                found.append(f"message {index}: duplicate call id {call['id']}")
            seen_ids.add(call["id"])
            pending.append(call["id"])
    if pending:
        found.append("conversation ends with a tool call that has no result")
    return found


def split_of(scenario: dict) -> str:
    """Train, validation or heldout, decided by the hidden goal so it never crosses sides."""
    bucket = int(hashlib.sha1(scenario_key(scenario).encode()).hexdigest(), 16) % 100
    return "train" if bucket < 80 else "validation" if bucket < 90 else "heldout"


TRAIN_PRICE_PER_MILLION = 0.75  # assumed price to train on one million tokens


def token_stats(episodes: list[dict]) -> dict:
    """Token counts for a set of episodes, as reported by the model's own tokenizer.

    Episodes logged before the conversation count was recorded are left out and
    reported as `uncounted`.
    """
    sizes = sorted(e["tokens"]["conversation"] for e in episodes if "conversation" in e["tokens"])
    trained = sum(e["tokens"]["completion"] for e in episodes if "conversation" in e["tokens"])
    stats = {"conversations": len(episodes), "uncounted": len(episodes) - len(sizes)}
    if sizes:
        total = sum(sizes)
        stats |= {
            "total_tokens": total,
            "trained_on_tokens": trained,
            "mean_tokens": round(total / len(sizes)),
            "median_tokens": sizes[len(sizes) // 2],
            "longest_tokens": sizes[-1],
            "train_cost_per_epoch_usd": round(total * TRAIN_PRICE_PER_MILLION / 1e6, 4),
        }
    return stats


def export(episodes: list[dict], out_dir: Path) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    rows = {"train": [], "validation": [], "heldout": []}
    kept = {"train": [], "validation": [], "heldout": []}
    rejected: dict[str, int] = {}
    for episode in episodes:
        reason = rejection(episode)
        if reason:
            rejected[reason] = rejected.get(reason, 0) + 1
            continue
        kept[split_of(episode["scenario"])].append(episode)
        rows[split_of(episode["scenario"])].append(
            {"messages": episode["messages"], "tools": episode["tools"],
             "episode_id": episode["episode_id"]}
        )
    for name, items in rows.items():
        with (out_dir / f"{name}.jsonl").open("w", encoding="utf-8") as handle:
            for row in items:
                handle.write(json.dumps(row, ensure_ascii=False) + "\n")
    summary = {
        "episodes": len(episodes),
        "exported": {k: len(v) for k, v in rows.items()},
        "rejected": rejected,
        "tokens": {**{k: token_stats(v) for k, v in kept.items()},
                   "all": token_stats([e for v in kept.values() for e in v])},
    }
    (out_dir / "stats.json").write_text(json.dumps(summary, indent=2) + "\n")
    return summary
