import Link from "next/link";
import { notFound } from "next/navigation";
import { ResultBadge } from "../../components/ResultBadge";
import { loadEpisodes, loadItemNames } from "../../lib/episodes";
import { compareOrders, episodeTokens, money, resultOf, sftRejection, type Message, type OrderLine, type Usage } from "../../lib/model";

const words = (text: string) => text.replaceAll("_", " ");

function pretty(text: string): string {
  try {
    return JSON.stringify(JSON.parse(text), null, 2);
  } catch {
    return text;
  }
}

function isError(text: string): boolean {
  try {
    return "error" in (JSON.parse(text) as object);
  } catch {
    return false;
  }
}

export default async function EpisodePage({ params }: { params: Promise<{ id: string }> }) {
  const id = decodeURIComponent((await params).id);
  const [episodes, names] = await Promise.all([loadEpisodes(), loadItemNames()]);
  const index = episodes.findIndex((e) => e.episode_id === id);
  if (index < 0) notFound();
  const episode = episodes[index]!;
  const previous = episodes[index - 1];
  const next = episodes[index + 1];

  const name = (itemId: string) => names[itemId] ?? itemId;
  const describe = (line: OrderLine) =>
    `${line.quantity} × ${name(line.item_id)}${line.options?.size ? ` (${line.options.size})` : ""}`;
  const rejection = sftRejection(episode);
  const results = new Map<string, Message>();
  for (const message of episode.messages) {
    if (message.role === "tool" && message.tool_call_id) results.set(message.tool_call_id, message);
  }
  const { scenario, reward } = episode;

  const facts: [string, string][] = [
    ["Reward", reward.total.toFixed(2)],
    ["Customer turns", String(reward.turns)],
    ["Invalid tool calls", String(reward.invalid_tool_calls)],
    ["Cost", money(episode.cost?.total_usd)],
    ["Conversation size", `${episodeTokens(episode).toLocaleString()} tokens`],
    ["SFT set", rejection === null ? "Included" : `Left out: ${rejection.toLowerCase()}`],
    ["Day", scenario.day.charAt(0).toUpperCase() + scenario.day.slice(1)],
    [
      "Customer",
      `${scenario.persona.tone}, ${scenario.persona.verbosity} messages` +
        (scenario.persona.language ? `, ${words(scenario.persona.language)}` : ""),
    ],
    ["Agent model", episode.agent.model],
    ["Customer model", episode.customer.model],
    ["Seed", String(episode.seed)],
  ];

  return (
    <>
      <nav className="crumbs">
        <Link href="/">← Overview</Link>
        <span className="spacer" />
        {previous && <Link href={`/episodes/${encodeURIComponent(previous.episode_id)}`}>Previous</Link>}
        {next && <Link href={`/episodes/${encodeURIComponent(next.episode_id)}`}>Next</Link>}
      </nav>

      <h1>
        {episode.episode_id} <ResultBadge result={resultOf(episode)} />
      </h1>
      {episode.error && <p className="error-text">{episode.error}</p>}

      <section className="split">
        <div className="side">
          <div className="card">
            <h2>Episode</h2>
            <dl className="facts">
              {facts.map(([label, value]) => (
                <div key={label}>
                  <dt>{label}</dt>
                  <dd>{value}</dd>
                </div>
              ))}
            </dl>
          </div>

          {episode.usage && (
            <div className="card">
              <h2>Cost of this chat</h2>
              <table className="order">
                <thead>
                  <tr>
                    <th />
                    <th className="num">Calls</th>
                    <th className="num">Input</th>
                    <th className="num">Cached</th>
                    <th className="num">Output</th>
                    <th className="num">Cost</th>
                  </tr>
                </thead>
                <tbody>
                  {(
                    [
                      ["Agent", episode.usage.agent, episode.cost?.agent_usd],
                      ["Customer", episode.usage.customer, episode.cost?.customer_usd],
                    ] as [string, Usage, number | null | undefined][]
                  ).map(([side, usage, usd]) => (
                    <tr key={side}>
                      <td>{side}</td>
                      <td className="num">{usage.calls}</td>
                      <td className="num">{usage.prompt_tokens.toLocaleString()}</td>
                      <td className="num">{usage.cached_tokens.toLocaleString()}</td>
                      <td className="num">{usage.completion_tokens.toLocaleString()}</td>
                      <td className="num">{money(usd)}</td>
                    </tr>
                  ))}
                  <tr>
                    <td colSpan={5}>Total</td>
                    <td className="num">{money(episode.cost?.total_usd)}</td>
                  </tr>
                </tbody>
              </table>
              <p className="muted note">
                Token counts are what was billed. Each call re-sends the conversation so far, so input is far
                larger than the conversation itself; cached is the part of the input billed at the cached rate.
              </p>
            </div>
          )}

          <div className="card">
            <h2>Order: wanted and placed</h2>
            <table className="order">
              <thead>
                <tr>
                  <th>Item</th>
                  <th className="num">Wanted</th>
                  <th className="num">Placed</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {compareOrders(scenario.goal, episode.final_order).map((row) => (
                  <tr key={`${row.item_id}|${row.size}`} className={row.wanted === row.placed ? "" : "mismatch"}>
                    <td>
                      {name(row.item_id)}
                      {row.size && <span className="muted"> · {row.size}</span>}
                    </td>
                    <td className="num">{row.wanted}</td>
                    <td className="num">{row.placed}</td>
                    <td className="keep">{row.wanted === row.placed ? "✓ match" : "✕ differs"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          {scenario.payment && (
            <div className="card">
              <h2>Payment: wanted and done</h2>
              <dl className="facts">
                <div>
                  <dt>Customer wanted</dt>
                  <dd>
                    {scenario.payment.method === "link"
                      ? `Payment link to ${scenario.payment.phone}`
                      : "Cash at the counter, no link"}
                  </dd>
                </div>
                <div>
                  <dt>Agent did</dt>
                  <dd>
                    {episode.payment_links_sent?.length
                      ? `Sent a link to ${episode.payment_links_sent.join(", ")}`
                      : "Sent no link"}
                  </dd>
                </div>
                <div>
                  <dt>Result</dt>
                  <dd>{reward.payment_correct ? "✓ match" : "✕ differs"}</dd>
                </div>
              </dl>
            </div>
          )}

          <div className="card">
            <h2>How the customer was told to behave</h2>
            {scenario.behaviours.length === 0 && <p className="muted">A plain order, with no twists.</p>}
            <ul className="plain spaced">
              {scenario.instructions?.map((text) => <li key={text}>{text}</li>)}
            </ul>
            <ul className="plain">
              {scenario.change && (
                <li>
                  Changes mind: first asks for {describe(scenario.change.first_asks_for)}, then wants{" "}
                  {describe(scenario.change.then_wants)}.
                </li>
              )}
              {scenario.unavailable_request && (
                <li>Also asks for {name(scenario.unavailable_request)}, which is not served that day.</li>
              )}
              {(scenario.instructions ? [] : scenario.behaviours)
                .filter((b) => b !== "changes_mind_once" && b !== "asks_unavailable_item")
                .map((b) => (
                  <li key={b} className="cap">
                    {words(b)}
                  </li>
                ))}
            </ul>
          </div>
        </div>

        <div className="card chat">
          <h2>Conversation</h2>
          {episode.messages.map((message, i) => {
            if (message.role === "tool") return null; // shown under the call that produced it
            if (message.role === "system") {
              return (
                <details className="system" key={i}>
                  <summary>Agent instructions</summary>
                  <p>{message.content}</p>
                </details>
              );
            }
            const customer = message.role === "user";
            // Label a speaker once per run of their messages (the agent often takes several steps).
            const before = episode.messages.slice(0, i).reverse().find((m) => m.role !== "tool");
            const sameSpeaker = before?.role === message.role;
            return (
              <div className={`turn ${customer ? "customer" : "agent"}`} key={i}>
                {!sameSpeaker && <div className="who">{customer ? "Customer" : "Agent"}</div>}
                {message.reasoning_content && (
                  <details className="reasoning">
                    <summary>Reasoning</summary>
                    <p>{message.reasoning_content}</p>
                  </details>
                )}
                {message.tool_calls?.map((call) => {
                  const result = results.get(call.id);
                  const failed = result ? isError(result.content) : false;
                  return (
                    <details className={`tool ${failed ? "failed" : ""}`} key={call.id}>
                      <summary>
                        <span className="tool-name">{call.function.name}</span>
                        <code>{JSON.stringify(call.function.arguments)}</code>
                        {failed && <span className="tool-flag">✕ rejected</span>}
                      </summary>
                      <pre>{result ? pretty(result.content) : "No result recorded."}</pre>
                    </details>
                  );
                })}
                {message.content && <div className="bubble">{message.content}</div>}
              </div>
            );
          })}
        </div>
      </section>
    </>
  );
}
