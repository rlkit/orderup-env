/** Ranked horizontal bars: one hue, each row labelled with its value. */
export function RankedBars({
  rows,
  total,
  unit,
}: {
  rows: { label: string; value: number }[];
  total: number;
  unit: string;
}) {
  const max = Math.max(1, ...rows.map((r) => r.value));
  return (
    <div className="bars">
      {rows.map((row) => {
        const share = total ? Math.round((row.value / total) * 100) : 0;
        return (
          <div
            className="bar-row"
            key={row.label}
            title={`${row.label}: ${row.value} of ${total} ${unit} (${share}%)`}
          >
            <span className="bar-label">{row.label}</span>
            <span className="bar-track">
              <span className="bar-fill" style={{ width: `${(row.value / max) * 100}%` }} />
            </span>
            <span className="bar-value">
              {row.value} <span className="muted">· {share}%</span>
            </span>
          </div>
        );
      })}
    </div>
  );
}

/** One ratio per named row, each against its own total. */
export function MeterList({ rows }: { rows: { label: string; hit: number; total: number }[] }) {
  return (
    <div className="bars">
      {rows.map((row) => {
        const share = row.total ? Math.round((row.hit / row.total) * 100) : 0;
        return (
          <div
            className="bar-row"
            key={row.label}
            title={`${row.label}: ${row.hit} of ${row.total} episodes fully correct (${share}%)`}
          >
            <span className="bar-label">{row.label}</span>
            <span className="bar-track meter">
              <span className="bar-fill" style={{ width: `${share}%` }} />
            </span>
            <span className="bar-value">
              {share}% <span className="muted">· {row.hit}/{row.total}</span>
            </span>
          </div>
        );
      })}
    </div>
  );
}
