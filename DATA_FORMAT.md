# Order Agent — How Episodes Should Be Saved

This describes the files the environment should write so that the Trinkling training pipeline can read them without a converter. The same layout serves SFT now and RL rollouts later.

There are two kinds of file:

1. **Episode log** — everything that happened, one episode per line. This is the source of truth.
2. **SFT export** — only what the model is trained on, one conversation per line, made from the episode log.

Both are JSONL (UTF-8, one JSON object per line, no trailing commas).

## 1. SFT export

One line is one conversation:

```json
{
  "messages": [
    {"role": "system", "content": "You take orders for Mario's Pizza. ..."},
    {"role": "user", "content": "Hi, can I get a large pepperoni?"},
    {"role": "assistant", "content": "", "reasoning_content": "They want one large pepperoni. Check it is available.",
     "tool_calls": [
       {"id": "call_1", "type": "function",
        "function": {"name": "search_catalog", "arguments": {"query": "pepperoni pizza", "size": "large"}}}
     ]},
    {"role": "tool", "tool_call_id": "call_1", "name": "search_catalog",
     "content": "{\"items\": [{\"id\": \"pz-pep-l\", \"name\": \"Pepperoni, large\", \"price\": 16.5, \"available\": true}]}"},
    {"role": "assistant", "content": "A large pepperoni is $16.50. Anything else?"}
  ],
  "tools": [
    {"type": "function",
     "function": {"name": "search_catalog", "description": "Search the store catalog.",
                  "parameters": {"type": "object",
                                 "properties": {"query": {"type": "string"}, "size": {"type": "string"}},
                                 "required": ["query"]}}}
  ],
  "episode_id": "ep-000123"
}
```

### Fields

| Field | Type | Meaning |
| --- | --- | --- |
| `messages` | list | The conversation in order, as below |
| `tools` | list | Every tool the agent could call in this episode, in OpenAI function format |
| `episode_id` | string | Links the line back to the episode log |

### Messages

| Role | Who | Required fields | Notes |
| --- | --- | --- | --- |
| `system` | The agent's instructions | `content` (string) | Optional, at most one, first |
| `user` | The simulated customer | `content` (string) | |
| `assistant` | The agent (Inkling 2 Mini) | `content` (string, may be `""`) | Add `tool_calls` when it calls tools, and `reasoning_content` when it thought first |
| `tool` | The environment | `tool_call_id`, `name`, `content` (string) | One message per call |

A tool call is `{"id", "type": "function", "function": {"name", "arguments"}}`. Write `arguments` as a JSON object, not as a string. The training side turns it into the exact text layout the model uses.

### Rules the trainer relies on

1. After the optional system message, the first message is from `user` and the last is from `assistant`.
2. Every `tool_calls[].function.name` is declared in `tools`.
3. Every tool call is followed by exactly one `tool` message with the same `tool_call_id`, in the same order as the calls, before the next `assistant` message.
4. `tool` content is a string. If the result is structured, store it as JSON text.
5. `content` is always a string, never `null`. Use `""` for an assistant turn that only calls tools.
6. Call ids are unique within a conversation.
7. Tool declarations are the same objects the agent was shown, with nothing added or removed. The model is trained on them.
8. Do not put the customer's hidden goal, the reward, or the scenario anywhere in `messages` or `tools`.

### Reasoning

Inkling 2 Mini thinks before it answers. Save that text in `reasoning_content` on the assistant message, and keep the visible answer in `content`. Do not merge the two. This keeps the choice open at training time: train with the reasoning, or drop the field and train on answers only.

### Length

The environment does not limit episode length. Episodes are saved whole, however long they are, and the training side sets its sequence length to fit them instead of cutting them. Record the token count per episode (see the log below) so that length can be set from real data.

The one case that still matters is a single agent turn stopped by the generation limit (`finish_reason` of `length`). That turn is incomplete, so the episode is kept in the log but left out of the SFT export.

## 2. Episode log

One line is one episode. It holds the conversation in the same `messages` / `tools` layout as above, plus what the environment knows:

```json
{
  "episode_id": "ep-000123",
  "seed": 4711,
  "scenario": {"persona": {"tone": "impatient", "verbosity": "short"},
               "goal": {"lines": [{"item_id": "pz-pep-l", "quantity": 1, "options": {}}]},
               "behaviours": ["changes_mind_once"]},
  "agent": {"model": "thinkingmachines/Inkling-2-Mini", "temperature": 0.7, "reasoning_effort": 0.9,
            "max_tokens": 2048},
  "customer": {"model": "<customer model id>", "temperature": 1.0},
  "messages": [],
  "tools": [],
  "final_order": {"lines": [{"item_id": "pz-pep-l", "quantity": 1, "options": {}}]},
  "outcome": "confirmed",
  "reward": {"total": 1.0, "order_correct": true, "invalid_tool_calls": 0, "turns": 4},
  "tokens": {"prompt": 1310, "completion": 212},
  "finish_reasons": ["tool_calls", "stop"],
  "started_at": "2026-12-24T18:00:00Z"
}
```

| Field | Why it is needed |
| --- | --- |
| `seed`, `scenario` | Replay the episode, and split train / validation / held-out by scenario |
| `agent`, `customer` | Know which model and settings produced the data |
| `final_order`, `outcome`, `reward` | Filter which episodes go into the SFT export; the same reward drives RL |
| `tokens`, `finish_reasons` | Size the training sequence length, and find agent turns that were stopped mid-generation |

`outcome` is one of `confirmed`, `customer_left`, `turn_limit`, `error`.

Keep every episode in the log, including failures. Filtering happens when the export is made, not when the episode is recorded.

## 3. Files and splits

```
data/
  episodes/           episode logs, appended as episodes finish
    run-<name>.jsonl
  sft/
    train.jsonl
    validation.jsonl
    heldout.jsonl     scenarios never seen in train or validation
```

Split by scenario, not by episode, so the same hidden goal never appears on both sides.

## 4. What the trainer does with it

- The model's own chat template turns `tools`, tool calls, and tool results into the model's native tool format. Nothing in the files should contain the model's special tokens.
- Loss is taken on assistant turns only: reasoning, answers, and tool calls. Customer messages, tool results, the system prompt, and tool declarations are context.
- For RL, the environment sends the same `messages` and `tools` to the model under training through an OpenAI-compatible chat endpoint, and appends what comes back in this same layout. An episode logged during RL and an episode logged during data generation look identical.
