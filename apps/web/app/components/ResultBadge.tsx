import { RESULT_LABEL, type Result } from "../lib/model";

const ICON: Record<Result, string> = {
  correct: "✓",
  wrong_order: "✕",
  wrong_payment: "✕",
  customer_left: "↩",
  turn_limit: "∞",
  error: "!",
};

/** A result as icon plus label; the colour only reinforces it. */
export function ResultBadge({ result }: { result: Result }) {
  return (
    <span className={`badge badge-${result}`}>
      <span aria-hidden="true">{ICON[result]}</span> {RESULT_LABEL[result]}
    </span>
  );
}
