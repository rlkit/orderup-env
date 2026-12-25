import Link from "next/link";
import { AutoRefresh } from "./components/AutoRefresh";
import { MeterList, RankedBars } from "./components/Bars";
import { EpisodeTable } from "./components/EpisodeTable";
import { loadEpisodes } from "./lib/episodes";
import { RESULT_LABEL, episodeTokens, isSuccess, languageOf, money, paymentOf, resultOf, sftRejection, toRow, type Episode } from "./lib/model";

function mean(values: number[]): number {
  return values.length ? values.reduce((a, b) => a + b, 0) / values.length : 0;
}

function countBy(episodes: Episode[], key: (e: Episode) => string | null) {
  const counts = new Map<string, number>();
  for (const episode of episodes) {
    const k = key(episode);
    if (k !== null) counts.set(k, (counts.get(k) ?? 0) + 1);
  }
  return [...counts.entries()].map(([label, value]) => ({ label, value })).sort((a, b) => b.value - a.value);
}

/** Order accuracy for each group an episode belongs to (an episode can be in several). */
function accuracyBy(episodes: Episode[], groups: (e: Episode) => string[], order?: string[]) {
  const stats = new Map<string, { hit: number; total: number }>();
  for (const episode of episodes) {
    for (const group of groups(episode)) {
      const s = stats.get(group) ?? { hit: 0, total: 0 };
      s.total += 1;
      s.hit += isSuccess(episode) ? 1 : 0;
      stats.set(group, s);
    }
  }
  const rows = [...stats.entries()].map(([label, s]) => ({ label, ...s }));
  return order
    ? rows.sort((a, b) => order.indexOf(a.label) - order.indexOf(b.label))
    : rows.sort((a, b) => a.label.localeCompare(b.label));
}

const TRAIN_PRICE_PER_MILLION = 0.75; // assumed price to train on one million tokens

const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
const words = (text: string) => text.charAt(0).toUpperCase() + text.slice(1).replaceAll("_", " ");
const cap = (text: string) => text.charAt(0).toUpperCase() + text.slice(1);

/** One row of the runs table. */
function summarise(run: string, episodes: Episode[]) {
  const n = episodes.length;
  const priced = episodes.filter((e) => e.cost && e.cost.total_usd !== null);
  const times = episodes.map((e) => e.started_at).sort();
  return {
    run,
    model: [...new Set(episodes.map((e) => e.agent.model.split(";")[0]!))].join(", "),
    episodes: n,
    correct: episodes.filter(isSuccess).length,
    sft: episodes.filter((e) => sftRejection(e) === null).length,
    rejectedCalls: episodes.filter((e) => e.reward.invalid_tool_calls > 0).length,
    turns: mean(episodes.map((e) => e.reward.turns)),
    tokens: mean(episodes.map(episodeTokens)),
    reward: mean(episodes.map((e) => e.reward.total)),
    cost: priced.length ? priced.reduce((a, e) => a + e.cost!.total_usd!, 0) : null,
    last: times[times.length - 1] ?? "",
  };
}

/** Two runs compared on the scenarios (seeds) they both ran. */
function headToHead(mine: Episode[], theirs: Episode[]) {
  const other = new Map(theirs.map((e) => [e.seed, e]));
  const pairs = mine.filter((e) => other.has(e.seed)).map((e) => [e, other.get(e.seed)!] as const);
  if (pairs.length === 0) return null;
  const a = pairs.map(([e]) => e);
  const b = pairs.map(([, e]) => e);
  const share = (list: Episode[], test: (e: Episode) => boolean) =>
    `${Math.round((list.filter(test).length / list.length) * 100)}% · ${list.filter(test).length}`;
  const row = (label: string, pick: (list: Episode[]) => string) => ({ label, mine: pick(a), theirs: pick(b) });
  return {
    shared: pairs.length,
    onlyMine: pairs.filter(([x, y]) => isSuccess(x) && !isSuccess(y)).length,
    onlyTheirs: pairs.filter(([x, y]) => !isSuccess(x) && isSuccess(y)).length,
    rows: [
      row("Fully correct", (l) => share(l, isSuccess)),
      row("Qualify for SFT", (l) => share(l, (e) => sftRejection(e) === null)),
      row("Episodes with a rejected tool call", (l) => share(l, (e) => e.reward.invalid_tool_calls > 0)),
      row("Average reward", (l) => mean(l.map((e) => e.reward.total)).toFixed(3)),
      row("Average customer turns", (l) => mean(l.map((e) => e.reward.turns)).toFixed(1)),
      row("Average conversation tokens", (l) => Math.round(mean(l.map(episodeTokens))).toLocaleString()),
    ],
  };
}

export default async function Overview({ searchParams }: { searchParams: Promise<{ run?: string }> }) {
  const all = await loadEpisodes();
  const runNames = [...new Set(all.map((e) => e.run))];
  const requested = (await searchParams).run;
  const selected = requested && runNames.includes(requested) ? requested : null;
  const episodes = selected ? all.filter((e) => e.run === selected) : all;
  const runs = runNames.map((name) => summarise(name, all.filter((e) => e.run === name)));
  const comparisons = selected
    ? runNames
        .filter((name) => name !== selected)
        .map((name) => ({ name, result: headToHead(episodes, all.filter((e) => e.run === name)) }))
        .filter((c) => c.result !== null)
    : [];

  if (episodes.length === 0) {
    return (
      <section className="card empty">
        <h1>No episodes yet</h1>
        <p>
          Run some from the repo root, then reload this page. Logs are read from <code>data/episodes/</code>.
        </p>
        <pre>uv run orderagent run --episodes 20 --name first</pre>
      </section>
    );
  }

  const total = episodes.length;
  const correct = episodes.filter(isSuccess).length;
  const inSft = episodes.filter((e) => sftRejection(e) === null).length;
  const pct = (n: number) => `${Math.round((n / total) * 100)}%`;
  const models = [...new Set(episodes.map((e) => e.agent.model))];

  // Cost: only episodes whose log carries a price for both sides are counted.
  const priced = episodes.filter((e) => e.cost && e.cost.total_usd !== null);
  const sum = (pick: (e: Episode) => number) => priced.reduce((a, e) => a + pick(e), 0);
  const agentCost = sum((e) => e.cost!.agent_usd!);
  const customerCost = sum((e) => e.cost!.customer_usd!);
  const totalCost = agentCost + customerCost;
  const pricedInSft = priced.filter((e) => sftRejection(e) === null).length;
  const unpriced = total - priced.length;

  const tiles = [
    { label: "Episodes", value: total.toLocaleString(), note: `${new Set(episodes.map((e) => e.run)).size} run(s)` },
    { label: "Fully correct", value: pct(correct), note: `${correct} of ${total} · order and payment` },
    { label: "Qualify for SFT", value: pct(inSft), note: `${inSft} of ${total}` },
    { label: "Average reward", value: mean(episodes.map((e) => e.reward.total)).toFixed(2), note: "1.0 is a perfect episode" },
    { label: "Average customer turns", value: mean(episodes.map((e) => e.reward.turns)).toFixed(1), note: "per episode" },
    {
      label: "Cost per chat",
      value: priced.length ? money(totalCost / priced.length) : "—",
      note: priced.length
        ? `agent ${money(agentCost / priced.length)} + customer ${money(customerCost / priced.length)}`
        : "no priced episodes",
    },
    {
      label: "Total spent",
      value: priced.length ? money(totalCost) : "—",
      note: priced.length
        ? `agent ${money(agentCost)} + customer ${money(customerCost)}`
        : "no priced episodes",
    },
    {
      label: "Cost per SFT example",
      value: pricedInSft ? money(totalCost / pricedInSft) : "—",
      note: "all spend ÷ episodes that qualify",
    },
    { label: "Average tokens", value: Math.round(mean(episodes.map(episodeTokens))).toLocaleString(), note: `longest ${Math.max(...episodes.map(episodeTokens)).toLocaleString()}` },
  ];

  const rejections = countBy(episodes, sftRejection);

  // The SFT set: the episodes that qualify, measured in the model's own tokens.
  const sft = episodes.filter((e) => sftRejection(e) === null);
  const sftTokens = sft.reduce((a, e) => a + episodeTokens(e), 0);
  const sftTrained = sft.reduce((a, e) => a + e.tokens.completion, 0);
  const sftFacts: [string, string][] = [
    ["Conversations", sft.length.toLocaleString()],
    ["Total tokens", sftTokens.toLocaleString()],
    ["Tokens trained on (agent output)", `${sftTrained.toLocaleString()} · ${sftTokens ? Math.round((sftTrained / sftTokens) * 100) : 0}%`],
    ["Average per conversation", sft.length ? Math.round(sftTokens / sft.length).toLocaleString() : "—"],
    ["Longest conversation", sft.length ? Math.max(...sft.map(episodeTokens)).toLocaleString() : "—"],
    ["Training cost per epoch", money((sftTokens * TRAIN_PRICE_PER_MILLION) / 1e6)],
  ];

  return (
    <>
      <h1>
        {selected ? `Run: ${selected}` : "Overview: all runs"}
        <span className="spacer" />
        <AutoRefresh />
      </h1>
      <p className="muted">
        Agent model: {models.join(", ")}
      </p>

      <section className="card">
        <h2>Runs</h2>
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Run</th>
                <th>Agent model</th>
                <th className="num">Episodes</th>
                <th className="num">Fully correct</th>
                <th className="num">Qualify for SFT</th>
                <th className="num">With rejected call</th>
                <th className="num">Avg reward</th>
                <th className="num">Avg turns</th>
                <th className="num">Avg tokens</th>
                <th className="num">Cost</th>
                <th>Last episode</th>
              </tr>
            </thead>
            <tbody>
              <tr className={selected ? "" : "current"}>
                <td>
                  <Link href="/">All runs</Link>
                </td>
                <td colSpan={10} className="muted">
                  {all.length.toLocaleString()} episodes together
                </td>
              </tr>
              {runs.map((r) => (
                <tr key={r.run} className={r.run === selected ? "current" : ""}>
                  <td>
                    <Link href={`/?run=${encodeURIComponent(r.run)}`}>{r.run}</Link>
                  </td>
                  <td>{r.model}</td>
                  <td className="num">{r.episodes.toLocaleString()}</td>
                  <td className="num">{((r.correct / r.episodes) * 100).toFixed(1)}%</td>
                  <td className="num">{((r.sft / r.episodes) * 100).toFixed(1)}%</td>
                  <td className="num">{((r.rejectedCalls / r.episodes) * 100).toFixed(1)}%</td>
                  <td className="num">{r.reward.toFixed(3)}</td>
                  <td className="num">{r.turns.toFixed(1)}</td>
                  <td className="num">{Math.round(r.tokens).toLocaleString()}</td>
                  <td className="num">{money(r.cost)}</td>
                  <td>{r.last.replace("T", " ").replace("Z", " UTC")}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      {comparisons.map(({ name, result }) => (
        <section className="card" key={name}>
          <h2>
            Same scenarios: {selected} against {name}
          </h2>
          <p className="muted">
            {result!.shared.toLocaleString()} scenarios were run by both. {selected} alone got{" "}
            {result!.onlyMine} right; {name} alone got {result!.onlyTheirs} right.
          </p>
          <div className="table-wrap">
            <table className="compare">
              <thead>
                <tr>
                  <th />
                  <th className="num">{selected}</th>
                  <th className="num">{name}</th>
                </tr>
              </thead>
              <tbody>
                {result!.rows.map((row) => (
                  <tr key={row.label}>
                    <td>{row.label}</td>
                    <td className="num">{row.mine}</td>
                    <td className="num">{row.theirs}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      ))}

      <section className="tiles">
        {tiles.map((tile) => (
          <div className="card tile" key={tile.label}>
            <div className="tile-label">{tile.label}</div>
            <div className="tile-value">{tile.value}</div>
            <div className="muted">{tile.note}</div>
          </div>
        ))}
      </section>

      {unpriced > 0 && (
        <p className="muted">
          Cost figures cover {priced.length} of {total} episodes; the other {unpriced} have no price recorded.
        </p>
      )}

      <section className="grid">
        <div className="card">
          <h2>How episodes ended</h2>
          <RankedBars
            rows={countBy(episodes, (e) => RESULT_LABEL[resultOf(e)])}
            total={total}
            unit="episodes"
          />
        </div>
        <div className="card">
          <h2>Why episodes are left out of the SFT set</h2>
          {rejections.length ? (
            <RankedBars rows={rejections} total={total} unit="episodes" />
          ) : (
            <p className="muted">Every episode qualifies.</p>
          )}
        </div>
        <div className="card">
          <h2>SFT data size</h2>
          <dl className="facts wide">
            {sftFacts.map(([label, value]) => (
              <div key={label}>
                <dt>{label}</dt>
                <dd>{value}</dd>
              </div>
            ))}
          </dl>
          <p className="muted note">
            Counted by the model&apos;s own tokenizer. Training cost assumes every token is billed at $
            {TRAIN_PRICE_PER_MILLION.toFixed(2)} per million.
          </p>
        </div>
        <div className="card">
          <h2>Fully correct, by customer behaviour</h2>
          <MeterList
            rows={accuracyBy(episodes, (e) =>
              e.scenario.behaviours.length ? e.scenario.behaviours.map(words) : ["Plain order"],
            )}
          />
        </div>
        <div className="card">
          <h2>Fully correct, by number of items wanted</h2>
          <MeterList
            rows={accuracyBy(episodes, (e) => {
              const n = e.scenario.goal.lines.length;
              return [`${n} item${n === 1 ? "" : "s"}`];
            })}
          />
        </div>
        <div className="card">
          <h2>Fully correct, by day of the week</h2>
          <MeterList rows={accuracyBy(episodes, (e) => [cap(e.scenario.day)], DAYS)} />
        </div>
        <div className="card">
          <h2>Fully correct, by run</h2>
          <MeterList rows={accuracyBy(episodes, (e) => [e.run])} />
        </div>
        <div className="card">
          <h2>Fully correct, by customer language</h2>
          <MeterList rows={accuracyBy(episodes, (e) => [languageOf(e)])} />
        </div>
        <div className="card">
          <h2>Fully correct, by payment method</h2>
          <MeterList rows={accuracyBy(episodes, (e) => [paymentOf(e)])} />
        </div>
      </section>

      <section className="card">
        <h2>Episodes</h2>
        <EpisodeTable rows={episodes.map(toRow)} />
      </section>
    </>
  );
}
