"""Offline tests: a scripted agent and customer stand in for the two models."""

import json

from orderagent.agent import AgentReply, parse_arguments
from orderagent.pricing import Counts
from orderagent.customer import CustomerReply, customer_prompt, customer_view
from orderagent.env import run_episode
from orderagent.export import export, rejection, split_of, violations
from orderagent.menu import DAYS, Menu
from orderagent.order import Cart, normalise_phone, order_counts
from orderagent.scenarios import TWISTS, make_scenario, scenario_key
from orderagent.tools import TOOLS, run_tool

MENU = Menu.load()


class ScriptedCustomer:
    def __init__(self, lines):
        self.lines = list(lines)

    def describe(self):
        return {"model": "scripted", "temperature": None}

    def reply(self, menu, scenario, messages):
        return CustomerReply(self.lines.pop(0), Counts(prompt=200, cached=50, completion=10))


class OracleAgent:
    """Adds every goal line, places the order on its second turn, and handles payment as asked."""

    def __init__(self, scenario, bad_call=False, phone=None, link_for_cash=False):
        self.goal, self.bad_call, self.calls = scenario["goal"], bad_call, 0
        self.phone = phone or scenario["payment"].get("phone")
        if link_for_cash:
            self.phone = "9000000000"

    def describe(self):
        return {"model": "oracle", "temperature": 0, "reasoning_effort": None, "max_tokens": 0}

    def _call(self, name, args):
        self.calls += 1
        return {"id": f"call_{self.calls}", "type": "function",
                "function": {"name": name, "arguments": args}}

    def respond(self, messages, tools):
        last = messages[-1]
        users = sum(m["role"] == "user" for m in messages)
        if last["role"] == "tool" or users >= 3:
            return AgentReply({"role": "assistant", "content": "Done."}, "stop", Counts(100, 0, 5))
        if users == 1:
            calls = [self._call("add_item", {"item_id": l["item_id"], "quantity": l["quantity"],
                                             **l["options"]}) for l in self.goal["lines"]]
            if self.bad_call:
                calls.append(self._call("add_item", {"item_id": "no-such-dish", "quantity": 1}))
        else:
            calls = [self._call("place_order", {})]
            if self.phone:
                calls.append(self._call("send_payment_link", {"phone_number": self.phone}))
        return AgentReply({"role": "assistant", "content": "", "reasoning_content": "thinking",
                           "tool_calls": calls}, "tool_calls", Counts(100, 0, 20))


def scenario_with(method):
    """The first seed whose customer pays this way."""
    return next(seed for seed in range(100) if make_scenario(MENU, seed)["payment"]["method"] == method)


LINK, CASH = scenario_with("link"), scenario_with("cash")
TALK = ["order please", "yes", "bye [DONE]"]


def test_menu_loads_every_item_with_prices():
    assert len(MENU.items) == 25
    for item in MENU.items.values():
        assert item.sized != (item.price is not None)
        if item.sized:
            assert set(item.prices) == {"single", "full", "family"}
    assert MENU.items["mutton-dum-biryani"].price_for("family") == 940
    assert MENU.items["chicken-65"].price_for(None) == 300


def test_day_rules():
    assert MENU.available_days("mutton-dum-biryani") == ["wed", "fri", "sun"]
    assert MENU.available_days("paneer-pulav") == ["mon", "tue", "thu", "sat"]
    assert MENU.available_days("chicken-dum-biryani") == DAYS
    for item_id in MENU.items:
        assert MENU.available_days(item_id), f"{item_id} is never served"


def test_search_finds_dishes():
    def ids(query):
        return [item.id for item in MENU.search(query)[0]]

    assert set(ids("mutton biryani")) == {"mutton-dum-biryani", "mutton-ghee-roast-biryani"}
    assert ids("water") == ["water-bottle-500ml"]
    # misspellings and other names for the same thing
    assert ids("chiken dum biriyani") == ["chicken-dum-biryani"]
    assert ids("shrimp fry") == ["prawns-fry", "prawns-fry-biryani"]
    assert ids("goat ghee roast")[0] == "mutton-ghee-roast"
    assert ids("a soda please") == ["cool-drink"]
    assert ids("factory special chicken biryani") == ["factory-special-chicken-biryani"]
    assert ids("chilli chicken") == ["chilly-chicken"]
    assert ids("fried prawns biryani") == ["prawns-fry-biryani"]
    assert set(ids("vegetarian")) == {"paneer-pulav", "mixed-veg-biryani"}
    # nothing close: the restaurant does not serve it
    for missing in ["pizza", "butter naan", "gulab jamun", "sweet lassi", "raita", "masala dosa"]:
        assert MENU.search(missing) == ([], False), missing
    # close but not the same dish: flagged as a partial match
    for partial in ["fish fry", "egg biryani", "tandoori chicken", "veg manchurian"]:
        found, exact = MENU.search(partial)
        assert found and not exact, partial
    assert MENU.search("prawns fry")[1] and MENU.search("")[0] == []

    cart = Cart(MENU, "mon")
    assert "do not serve it" in json.loads(run_tool(cart, "search_menu", {"query": "pizza"})[0])["note"]
    assert "closest" in json.loads(run_tool(cart, "search_menu", {"query": "fish fry"})[0])["note"]
    assert "note" not in json.loads(run_tool(cart, "search_menu", {"query": "chicken 65"})[0])


def test_cart_rules():
    cart = Cart(MENU, "mon")
    assert run_tool(cart, "add_item", {"item_id": "chicken-dum-biryani", "quantity": 2, "size": "full"})[1]
    assert run_tool(cart, "add_item", {"item_id": "chicken-dum-biryani", "quantity": 1, "size": "full"})[1]
    assert cart.total() == 3 * 360
    assert not run_tool(cart, "add_item", {"item_id": "chicken-dum-biryani", "quantity": 1})[1]  # no size
    assert not run_tool(cart, "add_item", {"item_id": "boiled-egg", "quantity": 1, "size": "full"})[1]
    assert not run_tool(cart, "add_item", {"item_id": "mutton-fry", "quantity": 1})[1]  # not on Monday
    assert not run_tool(cart, "add_item", {"item_id": "boiled-egg", "quantity": "2"})[1]
    assert not run_tool(cart, "fly_away", {})[1]
    assert run_tool(cart, "update_item", {"item_id": "chicken-dum-biryani", "quantity": 1, "size": "full"})[1]
    assert run_tool(cart, "remove_item", {"item_id": "chicken-dum-biryani", "size": "full"})[1]
    assert not run_tool(cart, "place_order", {})[1]  # empty cart
    run_tool(cart, "add_item", {"item_id": "boiled-egg", "quantity": 2})
    assert run_tool(cart, "place_order", {})[1]
    assert not run_tool(cart, "add_item", {"item_id": "boiled-egg", "quantity": 1})[1]  # already placed
    assert cart.as_order() == {"lines": [{"item_id": "boiled-egg", "quantity": 2, "options": {}}]}


def test_scenarios_are_reproducible_and_orderable():
    seen = set()
    for seed in range(3000):
        scenario = make_scenario(MENU, seed)
        assert scenario == make_scenario(MENU, seed)
        day, goal = scenario["day"], scenario["goal"]
        goal_items = {line["item_id"] for line in goal["lines"]}
        assert len(goal_items) == len(goal["lines"])  # no item twice in the goal
        for line in goal["lines"]:
            assert MENU.available(line["item_id"], day)
        assert len(scenario["twists"]) == len(scenario["instructions"]) == len(scenario["behaviours"])
        claimed = []
        for twist in scenario["twists"]:
            kind = twist["type"]
            seen.add(kind)
            if kind in ("unavailable_drop", "unavailable_substitute"):
                assert not MENU.available(twist["item_id"], day)
            if kind in ("add_then_remove", "over_budget"):
                assert twist["extra"]["item_id"] not in goal_items
                assert MENU.available(twist["extra"]["item_id"], day)
            if kind == "over_budget":
                total = sum(MENU.items[l["item_id"]].price_for(l["options"].get("size")) * l["quantity"]
                            for l in goal["lines"])
                extra = twist["extra"]
                with_extra = total + MENU.items[extra["item_id"]].price_for(
                    extra["options"].get("size")) * extra["quantity"]
                assert total <= twist["budget"] < with_extra
            if kind == "swap_item":
                assert twist["first_asks_for"]["item_id"] not in goal_items
            if kind in ("change_quantity", "change_size"):
                assert twist["first_asks_for"] != twist["then_wants"]
            if kind in ("wrong_phone_corrected", "payment_switch"):
                assert scenario["payment"]["method"] == "link"
            if kind == "wrong_phone_corrected":
                assert twist["first_gives"] != scenario["payment"]["phone"] and len(twist["first_gives"]) == 10
            if kind == "split_quantity":
                assert 1 <= twist["first"] < twist["line"]["quantity"]
            target = twist.get("then_wants") or twist.get("line")
            if target:
                assert target in goal["lines"]
                claimed.append(target["item_id"])
        assert len(claimed) == len(set(claimed))  # each goal line is changed by at most one twist
        kinds = set(scenario["behaviours"])
        assert not {"all_at_once", "one_item_at_a_time"} <= kinds
        assert not {"unavailable_drop", "unavailable_substitute"} <= kinds
        assert not {"add_then_remove", "over_budget"} <= kinds
        assert len(kinds & {"asks_whats_available", "asks_category", "asks_veg_options"}) <= 1
        if scenario["payment"]["method"] == "link":
            phone = scenario["payment"]["phone"]
            assert normalise_phone(phone) == phone
        assert scenario["persona"]["language"] in {"indian_english", "us_english"}
        customer_prompt(MENU, scenario)
    assert seen == set(TWISTS)  # every kind of twist turns up


def test_customer_never_sees_tools_or_system_prompt():
    messages = [
        {"role": "system", "content": "secret"},
        {"role": "user", "content": "hi"},
        {"role": "assistant", "content": "", "tool_calls": []},
        {"role": "tool", "tool_call_id": "c", "name": "view_cart", "content": "{}"},
        {"role": "assistant", "content": "hello"},
    ]
    assert customer_view(messages) == [{"role": "assistant", "content": "hi"},
                                       {"role": "user", "content": "hello"}]


def test_correct_episode_scores_one_and_exports(tmp_path):
    scenario = make_scenario(MENU, LINK)
    episode = run_episode(MENU, OracleAgent(scenario), ScriptedCustomer(TALK), LINK, "t-link")
    assert episode["outcome"] == "confirmed"
    assert episode["reward"] == {"total": 0.97, "order_correct": True, "payment_correct": True,
                                 "invalid_tool_calls": 0, "turns": 3}
    assert order_counts(episode["final_order"]) == order_counts(scenario["goal"])
    assert episode["payment_links_sent"] == [scenario["payment"]["phone"]]
    assert episode["messages"][-1]["role"] == "assistant"
    assert "[DONE]" not in json.dumps(episode["messages"])
    assert episode["tokens"] == {"prompt": 100, "completion": 55, "conversation": 105}
    assert episode["usage"]["agent"] == {"calls": 5, "prompt_tokens": 500, "cached_tokens": 0,
                                         "cache_write_tokens": 0, "completion_tokens": 55}
    assert episode["usage"]["customer"] == {"calls": 3, "prompt_tokens": 600, "cached_tokens": 150,
                                            "cache_write_tokens": 0, "completion_tokens": 30}
    assert episode["cost"] == {"agent_usd": None, "customer_usd": None, "total_usd": None}  # unknown models
    assert violations(episode["messages"], episode["tools"]) == []
    assert rejection(episode) is None
    text = json.dumps({"messages": episode["messages"], "tools": episode["tools"]})
    assert "goal" not in text and "reward" not in text

    summary = export([episode], tmp_path)
    assert sum(summary["exported"].values()) == 1
    assert summary["tokens"]["all"] == {
        "conversations": 1, "uncounted": 0, "total_tokens": 105, "trained_on_tokens": 55,
        "mean_tokens": 105, "median_tokens": 105, "longest_tokens": 105,
        "train_cost_per_epoch_usd": round(105 * 0.75 / 1e6, 4),
    }
    row = json.loads((tmp_path / f"{split_of(episode['scenario'])}.jsonl").read_text())
    assert set(row) == {"messages", "tools", "episode_id"}
    assert row["tools"] == TOOLS


def test_payment_is_scored():
    cash = make_scenario(MENU, CASH)
    paid_cash = run_episode(MENU, OracleAgent(cash), ScriptedCustomer(TALK), CASH, "t-cash")
    assert paid_cash["reward"]["payment_correct"] and paid_cash["payment_links_sent"] == []
    assert rejection(paid_cash) is None

    unwanted = run_episode(MENU, OracleAgent(cash, link_for_cash=True), ScriptedCustomer(TALK), CASH, "t")
    assert unwanted["reward"]["order_correct"] and not unwanted["reward"]["payment_correct"]
    assert unwanted["reward"]["total"] < 0.1 and rejection(unwanted) == "wrong_payment"

    link = make_scenario(MENU, LINK)
    wrong_number = run_episode(MENU, OracleAgent(link, phone="9000000000"), ScriptedCustomer(TALK), LINK, "t")
    assert not wrong_number["reward"]["payment_correct"] and rejection(wrong_number) == "wrong_payment"

    cart = Cart(MENU, "mon")
    assert not run_tool(cart, "send_payment_link", {"phone_number": "9876543210"})[1]  # nothing placed yet
    run_tool(cart, "add_item", {"item_id": "boiled-egg", "quantity": 1})
    run_tool(cart, "place_order", {})
    assert not run_tool(cart, "send_payment_link", {"phone_number": "12345"})[1]
    assert run_tool(cart, "send_payment_link", {"phone_number": "+91 98765-43210"})[1]
    assert cart.payment_links == ["9876543210"]


def test_get_menu_lists_what_is_served_today():
    cart = Cart(MENU, "mon")
    result, valid = run_tool(cart, "get_menu", {})
    items = {i["item_id"]: i for i in json.loads(result)["items"]}
    assert valid and len(items) == 25
    assert items["paneer-pulav"]["served_today"] and not items["mutton-fry"]["served_today"]
    starters = json.loads(run_tool(cart, "get_menu", {"category": "non-veg-starters"})[0])["items"]
    assert len(starters) == 8
    assert not run_tool(cart, "get_menu", {"category": "desserts"})[1]


def test_failures_are_logged_but_not_exported(tmp_path):
    scenario = make_scenario(MENU, LINK)
    bad_call = run_episode(MENU, OracleAgent(scenario, bad_call=True), ScriptedCustomer(TALK), LINK, "t-bad")
    assert bad_call["reward"]["invalid_tool_calls"] == 1 and bad_call["reward"]["order_correct"]
    assert rejection(bad_call) == "invalid_tool_calls"

    other = {**make_scenario(MENU, LINK + 1), "payment": scenario["payment"]}
    wrong = run_episode(MENU, OracleAgent(other), ScriptedCustomer(TALK), LINK, "t-wrong")
    assert wrong["outcome"] == "confirmed" and not wrong["reward"]["order_correct"]
    assert rejection(wrong) == "wrong_order"

    left = run_episode(MENU, OracleAgent(scenario), ScriptedCustomer(["forget it [LEAVE]"]), LINK, "t-left")
    assert left["outcome"] == "customer_left" and left["final_order"] == {"lines": []}
    assert rejection(left) == "outcome_customer_left"

    # Saying goodbye before anything was placed is a failure, not a confirmed order.
    early = run_episode(MENU, OracleAgent(scenario), ScriptedCustomer(["never mind, bye [DONE]"]), LINK, "t")
    assert early["outcome"] == "customer_left" and not early["reward"]["order_correct"]

    capped = run_episode(MENU, OracleAgent(scenario), ScriptedCustomer(["hi"]), LINK, "t-cap", max_turns=1)
    assert capped["outcome"] == "turn_limit"

    assert sum(export([bad_call, wrong, left, early, capped], tmp_path)["exported"].values()) == 0


def test_same_goal_always_lands_in_the_same_split():
    scenario = make_scenario(MENU, 3)
    other = {**scenario, "persona": {"tone": "blunt", "verbosity": "long"}, "behaviours": []}
    assert scenario_key(scenario) == scenario_key(other)
    assert split_of(scenario) == split_of(other)


def test_bad_tool_arguments_are_kept_for_the_log():
    assert parse_arguments('{"a": 1}') == {"a": 1}
    assert parse_arguments("") == {}
    assert parse_arguments("{oops") == {"_unparsed": "{oops"}


def test_cost_uses_cached_and_fresh_prices():
    from orderagent.pricing import cost_usd, episode_cost, price_for

    assert price_for("thinkingmachines/Inkling-2-Mini:peft:262144:serving;checkpoint/x/y") == (0.15, 0.015, 0.50, 0.15)
    assert price_for("some-other-model") is None
    assert price_for("some-other-model", "1,0.5,2") == (1.0, 0.5, 2.0, 1.0)
    assert price_for("gpt-6.2-sol") == (2.20, 0.11, 11.00, 2.75)
    usage = {"calls": 3, "prompt_tokens": 1_000_000, "cached_tokens": 400_000, "completion_tokens": 100_000}
    assert cost_usd(usage, (0.15, 0.015, 0.50, 0.15)) == round(0.6 * 0.15 + 0.4 * 0.015 + 0.1 * 0.50, 6)
    written = {**usage, "cache_write_tokens": 100_000}
    assert cost_usd(written, (2.20, 0.11, 11.00, 2.75)) == round(0.5 * 2.20 + 0.4 * 0.11 + 0.1 * 11.00 + 0.1 * 2.75, 6)
    cost = episode_cost("thinkingmachines/Inkling-2-Mini:peft:262144:serving", usage, "gpt-5.4-mini", usage)
    assert cost["total_usd"] == round(cost["agent_usd"] + cost["customer_usd"], 6)
