// Types and pure helpers, safe to import from client components.

export type OrderLine = { item_id: string; quantity: number; options: { size?: string } };
export type Order = { lines: OrderLine[] };
export type ToolCall = {
  id: string;
  type: "function";
  function: { name: string; arguments: Record<string, unknown> };
};
export type Message = {
  role: "system" | "user" | "assistant" | "tool";
  content: string;
  reasoning_content?: string;
  tool_calls?: ToolCall[];
  tool_call_id?: string;
  name?: string;
};
export type Outcome = "confirmed" | "customer_left" | "turn_limit" | "error";
export type Episode = {
  episode_id: string;
  run: string;
  seed: number;
  scenario: {
    day: string;
    persona: { tone: string; verbosity: string; language?: string };
    goal: Order;
    behaviours: string[];
    // From scenario version 3 on:
    payment?: { method: "link" | "cash"; phone?: string };
    instructions?: string[];
    change?: { first_asks_for: OrderLine; then_wants: OrderLine };
    unavailable_request?: string;
  };
  agent: { model: string; temperature: number | null; reasoning_effort: number | string | null; max_tokens: number };
  customer: { model: string; temperature: number | null };
  messages: Message[];
  tools: unknown[];
  final_order: Order;
  outcome: Outcome;
  reward: { total: number; order_correct: boolean; payment_correct?: boolean; invalid_tool_calls: number; turns: number };
  payment_links_sent?: string[];
  tokens: { prompt: number; completion: number; conversation?: number };
  finish_reasons: (string | null)[];
  started_at: string;
  error?: string;
  // Absent from logs written before cost tracking was added.
  usage?: { agent: Usage; customer: Usage };
  cost?: { agent_usd: number | null; customer_usd: number | null; total_usd: number | null };
};
export type Usage = { calls: number; prompt_tokens: number; cached_tokens: number; completion_tokens: number };

/** Dollars as text: small amounts keep four decimals so a single chat is readable. */
export function money(usd: number | null | undefined): string {
  if (usd === null || usd === undefined) return "—";
  return usd >= 100 ? `$${usd.toFixed(0)}` : usd >= 1 ? `$${usd.toFixed(2)}` : `$${usd.toFixed(4)}`;
}

/** The episode's result as one label: a confirmed order is split into right and wrong. */
export type Result = "correct" | "wrong_order" | "wrong_payment" | "customer_left" | "turn_limit" | "error";

/** The customer got the order they wanted and payment was handled the way they wanted. */
export function isSuccess(episode: Episode): boolean {
  return episode.reward.order_correct && episode.reward.payment_correct !== false;
}

export function resultOf(episode: Episode): Result {
  if (episode.outcome !== "confirmed") return episode.outcome;
  if (!episode.reward.order_correct) return "wrong_order";
  return episode.reward.payment_correct === false ? "wrong_payment" : "correct";
}

export const RESULT_LABEL: Record<Result, string> = {
  correct: "Correct",
  wrong_order: "Wrong order placed",
  wrong_payment: "Payment handled wrongly",
  customer_left: "Customer left",
  turn_limit: "Hit the turn cap",
  error: "Error",
};

/**
 * Why an episode stays out of the SFT set, or null if it qualifies.
 * Mirrors rejection() in src/orderagent/export.py, except for its message-format check.
 */
export function sftRejection(episode: Episode): string | null {
  const result = resultOf(episode);
  if (result !== "correct") return RESULT_LABEL[result];
  if (episode.reward.invalid_tool_calls > 0) return "Invalid tool calls";
  if (episode.finish_reasons.includes("length")) return "Reply cut off by token limit";
  return null;
}

/** Tokens in the whole conversation. Older logs lack the exact count and give an upper bound. */
export function episodeTokens(episode: Episode): number {
  return episode.tokens.conversation ?? episode.tokens.prompt + episode.tokens.completion;
}

export function lineKey(line: OrderLine): string {
  return `${line.item_id}|${line.options?.size ?? ""}`;
}

/** Wanted versus placed quantity for every item and size in either order. */
export function compareOrders(goal: Order, placed: Order) {
  const rows = new Map<string, { item_id: string; size?: string; wanted: number; placed: number }>();
  const add = (order: Order, field: "wanted" | "placed") => {
    for (const line of order.lines) {
      const key = lineKey(line);
      const row = rows.get(key) ?? { item_id: line.item_id, size: line.options?.size, wanted: 0, placed: 0 };
      row[field] += line.quantity;
      rows.set(key, row);
    }
  };
  add(goal, "wanted");
  add(placed, "placed");
  return [...rows.values()];
}

/** Flat rows for the episode table; small enough to hand to a client component. */
export type EpisodeRow = {
  id: string;
  run: string;
  result: Result;
  reward: number;
  turns: number;
  invalidCalls: number;
  tokens: number;
  agentCost: number | null;
  customerCost: number | null;
  lines: number;
  day: string;
  language: string;
  payment: string;
  behaviours: string[];
  sft: boolean;
};

const LANGUAGE_LABEL: Record<string, string> = {
  english: "English",
  indian_english: "Indian English",
  us_english: "US English",
  hinglish: "Hinglish",
  tenglish: "Tenglish",
};

export function languageOf(episode: Episode): string {
  const language = episode.scenario.persona.language ?? "english";
  return LANGUAGE_LABEL[language] ?? language;
}

export function paymentOf(episode: Episode): string {
  const payment = episode.scenario.payment;
  return payment ? (payment.method === "link" ? "Link" : "Cash") : "None";
}

export function toRow(episode: Episode): EpisodeRow {
  return {
    id: episode.episode_id,
    run: episode.run,
    result: resultOf(episode),
    reward: episode.reward.total,
    turns: episode.reward.turns,
    invalidCalls: episode.reward.invalid_tool_calls,
    tokens: episodeTokens(episode),
    agentCost: episode.cost?.agent_usd ?? null,
    customerCost: episode.cost?.customer_usd ?? null,
    lines: episode.scenario.goal.lines.length,
    day: episode.scenario.day,
    language: languageOf(episode),
    payment: paymentOf(episode),
    behaviours: episode.scenario.behaviours,
    sft: sftRejection(episode) === null,
  };
}
