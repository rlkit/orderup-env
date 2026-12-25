"use client";

import Link from "next/link";
import { useMemo, useState } from "react";
import { RESULT_LABEL, money, type EpisodeRow, type Result } from "../lib/model";
import { ResultBadge } from "./ResultBadge";

const PAGE = 200;

export function EpisodeTable({ rows }: { rows: EpisodeRow[] }) {
  const [run, setRun] = useState("all");
  const [result, setResult] = useState("all");
  const [language, setLanguage] = useState("all");
  const [payment, setPayment] = useState("all");
  const [behaviour, setBehaviour] = useState("all");
  const [sftOnly, setSftOnly] = useState(false);
  const [shown, setShown] = useState(PAGE);

  const runs = useMemo(() => [...new Set(rows.map((r) => r.run))], [rows]);
  const results = useMemo(() => [...new Set(rows.map((r) => r.result))], [rows]);
  const languages = useMemo(() => [...new Set(rows.map((r) => r.language))].sort(), [rows]);
  const payments = useMemo(() => [...new Set(rows.map((r) => r.payment))].sort(), [rows]);
  const behaviours = useMemo(() => [...new Set(rows.flatMap((r) => r.behaviours))].sort(), [rows]);
  const filtered = rows.filter(
    (r) =>
      (run === "all" || r.run === run) &&
      (result === "all" || r.result === result) &&
      (language === "all" || r.language === language) &&
      (payment === "all" || r.payment === payment) &&
      (behaviour === "all" || (behaviour === "none" ? r.behaviours.length === 0 : r.behaviours.includes(behaviour))) &&
      (!sftOnly || r.sft),
  );

  return (
    <>
      <div className="filters">
        <label>
          Run
          <select value={run} onChange={(e) => setRun(e.target.value)}>
            <option value="all">All runs</option>
            {runs.map((name) => (
              <option key={name}>{name}</option>
            ))}
          </select>
        </label>
        <label>
          Result
          <select value={result} onChange={(e) => setResult(e.target.value)}>
            <option value="all">All results</option>
            {results.map((name) => (
              <option key={name} value={name}>
                {RESULT_LABEL[name as Result]}
              </option>
            ))}
          </select>
        </label>
        <label>
          Language
          <select value={language} onChange={(e) => setLanguage(e.target.value)}>
            <option value="all">All languages</option>
            {languages.map((name) => (
              <option key={name}>{name}</option>
            ))}
          </select>
        </label>
        <label>
          Payment
          <select value={payment} onChange={(e) => setPayment(e.target.value)}>
            <option value="all">All payments</option>
            {payments.map((name) => (
              <option key={name}>{name}</option>
            ))}
          </select>
        </label>
        <label>
          Behaviour
          <select value={behaviour} onChange={(e) => setBehaviour(e.target.value)}>
            <option value="all">All behaviours</option>
            <option value="none">Plain order</option>
            {behaviours.map((name) => (
              <option key={name} value={name}>
                {name.replaceAll("_", " ")}
              </option>
            ))}
          </select>
        </label>
        <label className="check">
          <input type="checkbox" checked={sftOnly} onChange={(e) => setSftOnly(e.target.checked)} />
          In SFT set only
        </label>
        <span className="muted">
          {filtered.length} of {rows.length} episodes
        </span>
      </div>
      <div className="table-wrap">
        <table>
          <thead>
            <tr>
              <th>Episode</th>
              <th>Result</th>
              <th className="num">Reward</th>
              <th className="num">Turns</th>
              <th className="num">Invalid calls</th>
              <th className="num">Tokens</th>
              <th className="num">Agent cost</th>
              <th className="num">Customer cost</th>
              <th className="num">Total cost</th>
              <th className="num">Items</th>
              <th>Day</th>
              <th>Language</th>
              <th>Payment</th>
              <th>Customer behaviour</th>
              <th>SFT</th>
            </tr>
          </thead>
          <tbody>
            {filtered.slice(0, shown).map((r) => (
              <tr key={r.id}>
                <td>
                  <Link href={`/episodes/${encodeURIComponent(r.id)}`}>{r.id}</Link>
                </td>
                <td>
                  <ResultBadge result={r.result} />
                </td>
                <td className="num">{r.reward.toFixed(2)}</td>
                <td className="num">{r.turns}</td>
                <td className="num">{r.invalidCalls}</td>
                <td className="num">{r.tokens.toLocaleString()}</td>
                <td className="num">{money(r.agentCost)}</td>
                <td className="num">{money(r.customerCost)}</td>
                <td className="num">
                  {money(r.agentCost === null || r.customerCost === null ? null : r.agentCost + r.customerCost)}
                </td>
                <td className="num">{r.lines}</td>
                <td className="cap">{r.day}</td>
                <td>{r.language}</td>
                <td>{r.payment}</td>
                <td>{r.behaviours.map((b) => b.replaceAll("_", " ")).join(", ") || "—"}</td>
                <td>{r.sft ? "Yes" : "No"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {filtered.length > shown && (
        <button className="more" onClick={() => setShown(shown + PAGE)}>
          Show {Math.min(PAGE, filtered.length - shown)} more
        </button>
      )}
    </>
  );
}
