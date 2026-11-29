export interface Bar {
  label: string;
  positive: number;
  neutral: number;
  negative: number;
}

const W = 720;
const H = 240;
const PAD = { left: 36, right: 8, top: 12, bottom: 28 };

// Stacked bars of classified feedback per day. Drawn by hand so the app needs no chart library.
export function TrendChart({ bars }: { bars: Bar[] }) {
  const totals = bars.map((b) => b.positive + b.neutral + b.negative);
  const peak = Math.max(0, ...totals);
  if (bars.length === 0 || peak === 0) {
    return <p className="muted">No classified feedback in this range.</p>;
  }

  const top = peak <= 4 ? 4 : Math.ceil(peak / 4) * 4;
  const innerW = W - PAD.left - PAD.right;
  const innerH = H - PAD.top - PAD.bottom;
  const step = innerW / bars.length;
  const width = Math.max(3, Math.min(28, step * 0.7));
  const y = (value: number) => PAD.top + innerH * (1 - value / top);
  const every = Math.ceil(bars.length / 8);
  const sum = (key: 'positive' | 'neutral' | 'negative') => bars.reduce((n, b) => n + b[key], 0);

  return (
    <svg
      viewBox={`0 0 ${W} ${H}`}
      className="trend"
      role="img"
      aria-label={`Classified feedback per day: ${sum('positive')} positive, ${sum('neutral')} neutral, ${sum('negative')} negative`}
    >
      {[0, 1, 2, 3, 4].map((i) => {
        const value = (top / 4) * i;
        return (
          <g key={i}>
            <line x1={PAD.left} x2={W - PAD.right} y1={y(value)} y2={y(value)} className="trend-grid" />
            <text x={PAD.left - 6} y={y(value) + 4} textAnchor="end" className="trend-axis">
              {value}
            </text>
          </g>
        );
      })}
      {bars.map((bar, index) => {
        const x = PAD.left + step * index + (step - width) / 2;
        let base = 0;
        const parts: { key: string; value: number; cls: string }[] = [
          { key: 'positive', value: bar.positive, cls: 'bar-pos' },
          { key: 'neutral', value: bar.neutral, cls: 'bar-neu' },
          { key: 'negative', value: bar.negative, cls: 'bar-neg' },
        ];
        return (
          <g key={bar.label + index}>
            <title>{`${bar.label}: ${bar.positive} positive, ${bar.neutral} neutral, ${bar.negative} negative`}</title>
            {parts.map((part) => {
              if (part.value === 0) return null;
              const rect = (
                <rect
                  key={part.key}
                  x={x}
                  y={y(base + part.value)}
                  width={width}
                  height={y(base) - y(base + part.value)}
                  className={part.cls}
                />
              );
              base += part.value;
              return rect;
            })}
            {index % every === 0 && (
              <text x={x + width / 2} y={H - 8} textAnchor="middle" className="trend-axis">
                {bar.label}
              </text>
            )}
          </g>
        );
      })}
    </svg>
  );
}
