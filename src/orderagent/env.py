"""The episode loop: customer and agent alternate until the conversation is complete."""

import datetime
import json
import threading
from pathlib import Path

from .agent import agent_system_prompt
from .customer import DONE, LEAVE
from .menu import Menu
from .order import Cart
from .pricing import add_usage, episode_cost, new_usage
from .reward import score
from .scenarios import make_scenario
from .tools import TOOLS, run_tool

# Safety caps only: they stop a conversation that is going in circles and are
# recorded as a failure (turn_limit), never as a normal ending.
MAX_TURNS = 40
MAX_TOOL_ROUNDS = 12


def run_episode(menu: Menu, agent, customer, seed: int, episode_id: str,
                max_turns: int = MAX_TURNS) -> dict:
    scenario = make_scenario(menu, seed)
    cart = Cart(menu, scenario["day"])
    messages = [{"role": "system", "content": agent_system_prompt(menu, scenario["day"])}]
    finish_reasons: list[str | None] = []
    context_tokens = completion_tokens = conversation_tokens = invalid = turns = 0
    outcome, error = "turn_limit", None
    agent_usage, customer_usage = new_usage(), new_usage()
    started = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    try:
        while turns < max_turns:
            heard = customer.reply(menu, scenario, messages)
            add_usage(customer_usage, heard.counts)
            said = heard.text
            turns += 1
            if LEAVE in said:
                said = said.replace(LEAVE, "").strip()
                if said:
                    messages.append({"role": "user", "content": said})
                outcome = "customer_left"
                break
            leaving = DONE in said
            said = said.replace(DONE, "").strip()
            messages.append({"role": "user", "content": said})

            answered = False
            for _ in range(MAX_TOOL_ROUNDS):
                reply = agent.respond(messages, TOOLS)
                messages.append(reply.message)
                finish_reasons.append(reply.finish_reason)
                add_usage(agent_usage, reply.counts)
                # Each prompt is the whole conversation so far, as the model's own
                # tokenizer and chat template count it. So the last prompt plus the
                # last reply is the size of the finished conversation.
                context_tokens = max(context_tokens, reply.counts.prompt)
                completion_tokens += reply.counts.completion
                conversation_tokens = reply.counts.prompt + reply.counts.completion
                calls = reply.message.get("tool_calls")
                if not calls:
                    answered = True
                    break
                for call in calls:
                    name = call["function"]["name"]
                    args = call["function"]["arguments"]
                    if "_unparsed" in args:
                        result, valid = json.dumps({"error": "Arguments were not valid JSON."}), False
                    else:
                        result, valid = run_tool(cart, name, args)
                    invalid += not valid
                    messages.append({"role": "tool", "tool_call_id": call["id"], "name": name,
                                     "content": result})
            if not answered:
                break  # stuck calling tools without ever replying
            if leaving:
                # The customer said goodbye and the agent has had the last word.
                outcome = "confirmed" if cart.placed else "customer_left"
                break
    except Exception as exc:  # an API failure ends the episode but is still logged
        outcome, error = "error", f"{type(exc).__name__}: {exc}"

    final_order = cart.as_order() if cart.placed else {"lines": []}
    episode = {
        "episode_id": episode_id,
        "seed": seed,
        "scenario": scenario,
        "agent": agent.describe(),
        "customer": customer.describe(),
        "messages": messages,
        "tools": TOOLS,
        "final_order": final_order,
        "payment_links_sent": cart.payment_links,
        "outcome": outcome,
        "reward": score(scenario, final_order, cart.payment_links, outcome, invalid, turns),
        # conversation: tokens in the whole conversation, which is what one SFT example holds.
        # completion: tokens the agent generated (reasoning, replies, tool calls), which is
        # what SFT takes loss on. prompt: the largest prompt sent.
        "tokens": {"prompt": context_tokens, "completion": completion_tokens,
                   "conversation": conversation_tokens},
        "finish_reasons": finish_reasons,
        # What was billed: every call re-sends the conversation so far, so these
        # prompt totals are much larger than the conversation itself.
        "usage": {"agent": agent_usage, "customer": customer_usage},
        "cost": episode_cost(agent.describe()["model"], agent_usage,
                             customer.describe()["model"], customer_usage),
        "started_at": started,
    }
    if error:
        episode["error"] = error
    return episode


class EpisodeLog:
    """Appends finished episodes to a JSONL file, one per line. Safe to share between threads."""

    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()

    def write(self, episode: dict) -> None:
        with self._lock, self.path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(episode, ensure_ascii=False) + "\n")


def read_episodes(path: Path) -> list[dict]:
    with path.open(encoding="utf-8") as handle:
        return [json.loads(line) for line in handle if line.strip()]
