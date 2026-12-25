"""Command line: run episodes, export SFT data, inspect scenarios."""

import argparse
import json
import sys
from concurrent.futures import ThreadPoolExecutor

from . import config
from .menu import Menu


# Rate limits and dropped connections are retried with backoff before an episode is marked as an error.
RETRIES = 8
TIMEOUT = 180


def _clients(args):
    from openai import OpenAI

    from .agent import ChatAgent
    from .customer import GPTCustomer

    # Each side has its own endpoint, model and key, so a key only goes to the endpoint it was set for.
    base_url, model, agent_key = config.endpoint("AGENT", args.agent_base_url, args.agent_model)
    checkpoint = args.agent_checkpoint or config.setting("AGENT_CHECKPOINT")
    if checkpoint:
        model = f"{model};{checkpoint}"
    customer_url, customer_model, customer_key = config.endpoint("CUSTOMER", model=args.customer_model)
    effort = config.setting("AGENT_REASONING_EFFORT")
    if effort:
        try:
            effort = float(effort)
        except ValueError:
            pass  # a named level such as "high"
    agent = ChatAgent(
        OpenAI(base_url=base_url, api_key=agent_key, max_retries=RETRIES, timeout=TIMEOUT),
        model=model,
        temperature=float(config.setting("AGENT_TEMPERATURE", "0.7")),
        max_tokens=int(config.setting("AGENT_MAX_TOKENS", "8192")),
        reasoning_effort=effort,
    )
    temperature = config.setting("CUSTOMER_TEMPERATURE")
    customer = GPTCustomer(
        OpenAI(api_key=customer_key, base_url=customer_url, max_retries=RETRIES, timeout=TIMEOUT),
        model=customer_model,
        temperature=float(temperature) if temperature else None,
    )
    return agent, customer


def cmd_run(args) -> None:
    from .env import EpisodeLog, run_episode

    menu = Menu.load()
    agent, customer = _clients(args)
    path = config.EPISODES_DIR / f"run-{args.name}.jsonl"
    seeds = list(range(args.seed, args.seed + args.episodes))
    if args.split:
        # Only the seeds whose hidden order falls in this split, e.g. to evaluate on held-out orders.
        from .export import split_of
        from .scenarios import make_scenario

        seeds = [seed for seed in seeds if split_of(make_scenario(menu, seed)) == args.split]
        print(f"{len(seeds)} seeds in the {args.split} split.", flush=True)
    if path.exists():
        # Resume: keep finished episodes, drop ones that died on an API error, and run what is missing.
        from .env import read_episodes

        kept = [e for e in read_episodes(path) if e["outcome"] != "error"]
        temporary = path.with_suffix(".jsonl.tmp")
        with temporary.open("w", encoding="utf-8") as handle:
            for episode in kept:
                handle.write(json.dumps(episode, ensure_ascii=False) + "\n")
        temporary.replace(path)
        done = {e["seed"] for e in kept}
        seeds = [seed for seed in seeds if seed not in done]
        print(f"Resuming {path.name}: {len(done)} episodes already logged, {len(seeds)} to run.", flush=True)
    log = EpisodeLog(path)
    tally = {"episodes": 0, "correct": 0, "cost": 0.0, "unpriced": 0}

    def one(seed: int) -> None:
        episode = run_episode(menu, agent, customer, seed, f"{args.name}-{seed:06d}",
                              max_turns=args.max_turns)
        log.write(episode)
        tally["episodes"] += 1
        tally["correct"] += episode["reward"]["order_correct"] and episode["reward"]["payment_correct"]
        reward, cost = episode["reward"], episode["cost"]
        if cost["total_usd"] is None:
            tally["unpriced"] += 1
        tally["cost"] += (cost["agent_usd"] or 0) + (cost["customer_usd"] or 0)
        money = lambda usd: "   n/a" if usd is None else f"${usd:.4f}"
        print(f"{episode['episode_id']}  {episode['outcome']:<13} reward {reward['total']:>5}  "
              f"order {'ok ' if reward['order_correct'] else 'BAD'} "
              f"payment {'ok ' if reward['payment_correct'] else 'BAD'} "
              f"turns {reward['turns']:>2}  invalid calls {reward['invalid_tool_calls']}  "
              f"cost agent {money(cost['agent_usd'])} + customer {money(cost['customer_usd'])}"
              + (f"  {episode['error']}" if "error" in episode else ""), flush=True)

    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        list(pool.map(one, seeds))
    note = f" (price unknown for {tally['unpriced']} episodes)" if tally["unpriced"] else ""
    print(f"{tally['correct']} of {tally['episodes']} episodes fully correct, ${tally['cost']:.4f} spent{note} "
          f"-> {log.path}")


def cmd_export(args) -> None:
    from .env import read_episodes
    from .export import export

    episodes = []
    for path in sorted(config.EPISODES_DIR.glob("run-*.jsonl")):
        episodes += read_episodes(path)
    print(json.dumps(export(episodes, config.SFT_DIR), indent=2))


def cmd_chat(args) -> None:
    """Serve the public chat page, with the order-taking model behind it."""
    import uvicorn
    from openai import OpenAI

    from .agent import ChatAgent
    from .chat import create_app

    base_url, model, key = config.endpoint(
        "CHAT_AGENT",
        args.agent_base_url or config.setting("CHAT_AGENT_BASE_URL", "http://localhost:8000/v1"),
        args.agent_model or config.setting("CHAT_AGENT_MODEL", "trinkling-order"),
    )
    agent = ChatAgent(
        OpenAI(base_url=base_url, api_key=key, max_retries=1, timeout=120),
        model=model,
        temperature=float(config.setting("AGENT_TEMPERATURE", "0.7")),
        max_tokens=args.max_tokens,
    )
    app = create_app(agent, log_dir=None if args.no_log else config.ROOT / "data" / "chat")
    print(f"Chat page on http://{args.host}:{args.port}  (model {agent.model} at {base_url})", flush=True)
    uvicorn.run(app, host=args.host, port=args.port, log_level="warning")


def cmd_reprice(args) -> None:
    """Recompute the cost of logged episodes from their token usage and today's prices."""
    from .env import read_episodes
    from .pricing import episode_cost

    for path in sorted(config.EPISODES_DIR.glob("run-*.jsonl")):
        episodes = read_episodes(path)
        changed = 0
        for episode in episodes:
            if "usage" not in episode:
                continue
            cost = episode_cost(episode["agent"]["model"], episode["usage"]["agent"],
                                episode["customer"]["model"], episode["usage"]["customer"])
            changed += cost != episode.get("cost")
            episode["cost"] = cost
        temporary = path.with_suffix(".jsonl.tmp")
        with temporary.open("w", encoding="utf-8") as handle:
            for episode in episodes:
                handle.write(json.dumps(episode, ensure_ascii=False) + "\n")
        temporary.replace(path)
        print(f"{path.name}: {changed} of {len(episodes)} episodes repriced")


def cmd_scenario(args) -> None:
    from collections import Counter

    from .customer import customer_prompt
    from .scenarios import make_scenario, scenario_key

    menu = Menu.load()
    if args.count:
        scenarios = [make_scenario(menu, seed) for seed in range(args.seed, args.seed + args.count)]
        kinds = Counter(kind for s in scenarios for kind in s["behaviours"])
        print(f"{len(scenarios)} scenarios, {len({scenario_key(s) for s in scenarios})} distinct orders, "
              f"{len({json.dumps(s, sort_keys=True) for s in scenarios})} distinct scenarios")
        print("items wanted:", dict(sorted(Counter(len(s["goal"]["lines"]) for s in scenarios).items())))
        print("twists per scenario:", dict(sorted(Counter(len(s["twists"]) for s in scenarios).items())))
        for kind, n in kinds.most_common():
            print(f"  {kind:<24} {n}")
        return
    scenario = make_scenario(menu, args.seed)
    print(json.dumps(scenario, indent=2))
    print("\n--- customer prompt ---\n" + customer_prompt(menu, scenario))


def main() -> None:
    config.load_dotenv()
    parser = argparse.ArgumentParser(prog="orderagent")
    sub = parser.add_subparsers(dest="command", required=True)

    run = sub.add_parser("run", help="run episodes and append them to an episode log")
    run.add_argument("--episodes", type=int, default=10)
    run.add_argument("--seed", type=int, default=0, help="first seed; episodes use seed, seed+1, ...")
    run.add_argument("--name", default="dev", help="run name; the log is data/episodes/run-<name>.jsonl")
    run.add_argument("--workers", type=int, default=4)
    run.add_argument("--max-turns", type=int, default=40, help="safety cap on customer turns")
    run.add_argument("--split", choices=["train", "validation", "heldout"],
                     help="run only the seeds in the range whose hidden order is in this split")
    run.add_argument("--agent-base-url")
    run.add_argument("--agent-model")
    run.add_argument("--agent-checkpoint", help="path of a fine-tuned checkpoint, appended to the model ID as MODEL;CHECKPOINT")
    run.add_argument("--customer-model")
    run.set_defaults(func=cmd_run)

    exp = sub.add_parser("export", help="build data/sft/*.jsonl from every episode log")
    exp.set_defaults(func=cmd_export)

    chat = sub.add_parser("chat", help="serve the public chat page for the trained model")
    chat.add_argument("--port", type=int, default=8080)
    chat.add_argument("--host", default="127.0.0.1",
                      help="keep this on localhost and let the tunnel be the only way in")
    chat.add_argument("--agent-base-url", help="default http://localhost:8000/v1")
    chat.add_argument("--agent-model", help="default trinkling-order")
    chat.add_argument("--max-tokens", type=int, default=2048, help="cap on one model reply")
    chat.add_argument("--no-log", action="store_true", help="do not save conversations to data/chat/")
    chat.set_defaults(func=cmd_chat)

    price = sub.add_parser("reprice", help="recompute episode costs after a price is set or changed")
    price.set_defaults(func=cmd_reprice)

    scen = sub.add_parser("scenario", help="print the scenario and customer prompt for a seed")
    scen.add_argument("--seed", type=int, default=0)
    scen.add_argument("--count", type=int, help="summarise this many scenarios instead of printing one")
    scen.set_defaults(func=cmd_scenario)

    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
