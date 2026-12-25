# OrderUp

OrderUp is an RL environment and SFT data pipeline for training an agent that takes restaurant orders. One model takes the order with tools, another plays a customer with a hidden order, and the environment scores the cart at the end. See [`SCOPE.md`](SCOPE.md) for what the repo covers and [`DATA_FORMAT.md`](DATA_FORMAT.md) for the files it writes.

- Write-up: [OrderUp: an RL environment for building a restaurant chatbot](https://rlkit.github.io/research-in-public/orderup/)
- Data generated with it: [rlkit/orderagent-sft](https://huggingface.co/datasets/rlkit/orderagent-sft)

Not in this repository: episode logs and SFT exports (`data/episodes/`, `data/sft/`), the generated menu pictures (`data/menu_images/`) and the source menu photos. The commands below recreate the first three.

## Layout

| Path | What it is |
| --- | --- |
| `src/orderagent/` | The Python package: menu, cart and tools, scenarios, customer simulator, agent client, episode loop, reward, SFT export |
| `tests/` | Offline tests that use a scripted agent and customer |
| `data/menu.json` | The menu, built from the photos in `data/` |
| `data/menu_images/` | One generated photo per menu item |
| `data/episodes/` | Episode logs, one JSONL file per run |
| `data/sft/` | SFT export: `train.jsonl`, `validation.jsonl`, `heldout.jsonl` |
| `scripts/generate_menu_images.py` | Regenerates the menu photos |
| `apps/web/` | The web viewer: overall analysis and per-episode conversations |
| `apps/docs/`, `packages/` | Unused parts of the Turborepo scaffold |

## Setup

```sh
uv sync
```

Settings are read from the environment or from `.env` at the repo root:

| Variable | Meaning | Default |
| --- | --- | --- |
| `AGENT_BASE_URL`, `AGENT_MODEL`, `AGENT_API_KEY` | Endpoint, model ID and key of the model that takes orders | required; the key may be left out for a server on localhost |
| `CUSTOMER_BASE_URL`, `CUSTOMER_MODEL`, `CUSTOMER_API_KEY` | Endpoint, model ID and key of the model that plays the customer | required |
| `AGENT_CHECKPOINT` | Path of a fine-tuned checkpoint, appended to the model ID as `MODEL;CHECKPOINT`; unset means the base model | unset |
| `AGENT_TEMPERATURE`, `AGENT_MAX_TOKENS` | Agent sampling settings; the token cap covers reasoning plus reply for one turn | `0.7`, `8192` |
| `AGENT_REASONING_EFFORT` | A level (`none` to `max`) or a number from 0.0 to 0.99, for servers that accept it | unset |
| `RESTAURANT_NAME` | Name used in both system prompts and on the chat page | the name in `data/menu.json` |
| `AGENT_PRICE`, `CUSTOMER_PRICE` | Price override, `input,cached,output[,cache_write]` in USD per million tokens | from `pricing.py` |

Both sides are any model behind an OpenAI-compatible chat endpoint. Each has its own endpoint, model and key, so a key is only ever sent to the endpoint it was set for. The data in the write-up was generated with Inkling 2 Mini as the agent and GPT 6.2 Sol as the customer.

The agent endpoint must support tool calls. If it returns the model's reasoning as `reasoning_content`, the reasoning is logged and sent back on later turns. To run episodes against a fine-tuned model, either point `AGENT_BASE_URL` at the server that hosts it or pass `--agent-checkpoint`.

## Use

```sh
uv run orderagent scenario --seed 3                          # show a scenario and the customer's prompt
uv run orderagent run --episodes 100 --seed 0 --name first   # writes data/episodes/run-first.jsonl
uv run orderagent export                                     # builds data/sft/ from every episode log
uv run orderagent reprice                                    # recompute logged costs after a price change
uv run pytest                                                # offline tests
```

## Cost

Every episode records the tokens billed on each side and what they cost, using the prices in `src/orderagent/pricing.py`: Inkling 2 Mini at $0.15 input, $0.015 cached input and $0.50 output per million tokens, and GPT 6.2 Sol at $2.20 input, $0.11 cached input, $2.75 cache write and $11.00 output. `run` prints the cost of each chat and the total.

## Web viewer

```sh
pnpm --filter web dev        # http://localhost:3000
```

The overview shows order accuracy, how episodes ended, why episodes are left out of the SFT set, accuracy by customer behaviour, order size, day and run, and cost per chat. Each episode page shows the conversation with the agent's reasoning and tool calls, the order wanted against the order placed, and the cost of that chat split between agent and customer. The viewer reads `data/episodes/` on every request, so new episodes appear on reload.

Each episode's seed fixes its scenario:

- **The day of the week**, which decides what is served.
- **The customer's persona**: tone, message length, and Indian or US English. Customers speak English only.
- **The order they want** (1 to 6 items) and **how they pay**: a payment link to their mobile number, or cash at the counter. Phone numbers are made up and nothing is ever sent.
- **Up to four twists** from 31 kinds, in `src/orderagent/scenarios.py`: changing an item, quantity or size; adding then cancelling; going over budget; remembering an item late; asking for dishes that are not served today or not on the menu; asking what is available, prices or recommendations; using nicknames or descriptions instead of dish names; typos; giving a wrong phone number and correcting it; and more.

`uv run orderagent scenario --count 10000` summarises the variety.

The agent has eight tools: `search_menu`, `get_menu`, `add_item`, `update_item`, `remove_item`, `view_cart`, `place_order` and `send_payment_link`. `search_menu` is forgiving: it tolerates misspellings and other names for a dish ("shrimp" for prawns, "goat" for mutton), flags results that only partly match, and says outright when nothing matches, meaning the restaurant does not serve it. An episode runs until the customer says goodbye (after the order is placed and payment is sorted) or gives up. `export` keeps only episodes where the placed order and the payment both match what the customer wanted, with no invalid tool calls and no reply cut off by a token limit. It prints the token count of each split and writes it to `data/sft/stats.json`: total tokens, tokens trained on (the agent's output), average and longest conversation, and the estimated training cost per epoch. Counts come from the model's own tokenizer, as reported by the agent's endpoint for each episode.

## Public chat demo

A chat page where a person plays the customer and the trained model takes the order, using the same cart and tools as the training environment. Nothing real happens: no order reaches a kitchen and no payment link is sent.

```sh
uv run orderagent chat            # http://127.0.0.1:8080, model trinkling-order at http://localhost:8000/v1
cloudflared tunnel --url http://127.0.0.1:8080    # quick tunnel; or point a named tunnel at the same address
```

- **Model**: `--agent-base-url` and `--agent-model`, or `CHAT_AGENT_BASE_URL`, `CHAT_AGENT_MODEL` and `CHAT_AGENT_API_KEY`.
- **Exposure**: the server listens on localhost only, so the tunnel is the only way in. Tunnel port 8080, never the model server's port.
- **Limits**: 500 characters per message, 40 messages per conversation, 30 messages and 10 new conversations per visitor every 5 minutes, 500 open conversations, 8 conversations served by the model at once. They are constants at the top of `src/orderagent/chat.py`. Visitors are told apart by Cloudflare's `CF-Connecting-IP` header.
- **Logs**: every turn is appended to `data/chat/chat-<date>.jsonl`, including the model's reasoning and tool calls, which the browser never receives. Visitors may type phone numbers; `--no-log` turns logging off.
