import { useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { api, ApiError } from '../lib/api';
import { addDays, dayKey, eachDay, formatDate, shortLabel, todayLagos } from '../lib/dates';
import type { BreakdownResponse, Change, Counts, OverviewResponse, PeriodKind, TimeseriesResponse } from '../lib/types';
import { Notice, PageHead } from '../components/ui';
import { TrendChart, type Bar } from '../components/TrendChart';

const PERIODS: { kind: PeriodKind; label: string }[] = [
  { kind: 'day', label: 'Day' },
  { kind: 'week', label: 'Week' },
  { kind: 'month', label: 'Month' },
];

const STATS: { key: keyof Counts; label: string; tone?: string }[] = [
  { key: 'total_reports', label: 'Reports' },
  { key: 'positive', label: 'Positive', tone: 'positive' },
  { key: 'neutral', label: 'Neutral', tone: 'neutral' },
  { key: 'negative', label: 'Negative', tone: 'negative' },
];

function change(value?: Change): string {
  if (!value || value.absolute === 0) return '';
  const direction = value.absolute > 0 ? 'Up' : 'Down';
  return value.percent === null ? `${direction} ${Math.abs(value.absolute)}` : `${direction} ${Math.abs(Math.round(value.percent))}%`;
}

function Breakdown({ data }: { data: BreakdownResponse }) {
  const [by, setBy] = useState<'agent' | 'category'>('agent');
  return (
    <section className="block">
      <div className="block-head">
        <div className="segmented" role="group" aria-label="Group by">
          <button type="button" className={by === 'agent' ? 'is-on' : ''} aria-pressed={by === 'agent'} onClick={() => setBy('agent')}>
            Agents
          </button>
          <button type="button" className={by === 'category' ? 'is-on' : ''} aria-pressed={by === 'category'} onClick={() => setBy('category')}>
            Categories
          </button>
        </div>
      </div>
      <div className="table-wrap">
        {by === 'agent' ? (
          <table>
            <thead>
              <tr>
                <th>Agent</th>
                <th className="num">Reports</th>
                <th className="num">Positive</th>
                <th className="num">Neutral</th>
                <th className="num">Negative</th>
              </tr>
            </thead>
            <tbody>
              {data.by_agent.map((row) => (
                <tr key={row.agent_id}>
                  <td>{row.agent_name}</td>
                  <td className="num">{row.total_reports}</td>
                  <td className="num">{row.positive}</td>
                  <td className="num">{row.neutral}</td>
                  <td className="num">{row.negative}</td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : (
          <table>
            <thead>
              <tr>
                <th>Category</th>
                <th className="num">Reports</th>
              </tr>
            </thead>
            <tbody>
              {data.by_category.map((row) => (
                <tr key={row.category_id}>
                  <td>{row.category_name}</td>
                  <td className="num">{row.report_count}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </section>
  );
}

export function OverviewPage() {
  const [kind, setKind] = useState<PeriodKind>('week');
  const [anchor, setAnchor] = useState('');
  const date = anchor || undefined;

  const overview = useQuery<OverviewResponse, ApiError>({ queryKey: ['overview', kind, date], queryFn: () => api.overview(kind, date) });
  const breakdown = useQuery<BreakdownResponse, ApiError>({ queryKey: ['breakdown', kind, date], queryFn: () => api.breakdown(kind, date) });

  // The chart covers the chosen period by day. A single day shows the week that ends on it.
  const period = overview.data?.period;
  const range = useMemo(() => {
    if (!period) return null;
    const today = todayLagos();
    const from = period.kind === 'day' ? addDays(period.end_date, -6) : period.start_date;
    const to = period.end_date > today ? today : period.end_date;
    return from <= to ? { from, to } : null;
  }, [period]);

  const series = useQuery<TimeseriesResponse, ApiError>({
    queryKey: ['timeseries', range?.from, range?.to],
    queryFn: () => api.timeseries(range!.from, range!.to, 'day'),
    enabled: Boolean(range),
  });

  const bars: Bar[] = useMemo(() => {
    if (!range || !series.data) return [];
    const byDay = new Map(series.data.points.map((p) => [dayKey(p.bucket_start), p]));
    return eachDay(range.from, range.to).map((day) => {
      const point = byDay.get(day);
      return { label: shortLabel(day), positive: point?.positive ?? 0, neutral: point?.neutral ?? 0, negative: point?.negative ?? 0 };
    });
  }, [range, series.data]);

  const data = overview.data;
  const attention = data
    ? [
        { n: data.current.review_flagged, label: 'to review', to: '/queue?status=review' },
        { n: data.current.failed, label: 'failed', to: '/queue?status=failed' },
        { n: data.current.pending, label: 'waiting', to: '/queue?status=pending' },
      ].filter((item) => item.n > 0)
    : [];

  return (
    <>
      <PageHead title="Overview">
        <div className="segmented" role="group" aria-label="Period">
          {PERIODS.map((p) => (
            <button key={p.kind} type="button" className={kind === p.kind ? 'is-on' : ''} aria-pressed={kind === p.kind} onClick={() => setKind(p.kind)}>
              {p.label}
            </button>
          ))}
        </div>
        <input type="date" aria-label="Date" value={anchor} max={todayLagos()} onChange={(e) => setAnchor(e.target.value)} />
        {anchor && (
          <button type="button" className="btn btn-quiet btn-small" onClick={() => setAnchor('')}>
            Today
          </button>
        )}
      </PageHead>

      {overview.error && <Notice kind="error">{overview.error.message}</Notice>}
      {overview.isPending && <p className="muted">Loading</p>}

      {data && (
        <>
          <p className="period">
            {data.period.kind === 'day' ? formatDate(data.period.start_date) : `${formatDate(data.period.start_date)} to ${formatDate(data.period.end_date)}`}
            {data.period.in_progress && <span className="tag">In progress</span>}
          </p>

          <div className="stats">
            {STATS.map((stat) => (
              <div key={stat.key} className="stat">
                <span className="stat-label">
                  {stat.tone && <i className={`dot dot-${stat.tone}`} />}
                  {stat.label}
                </span>
                <span className="stat-value">{data.current[stat.key]}</span>
                <span className="stat-change">{change(data.change[stat.key])}</span>
              </div>
            ))}
          </div>

          {attention.length > 0 && (
            <p className="attention">
              {attention.map((item) => (
                <Link key={item.to} to={item.to}>
                  {item.n} {item.label}
                </Link>
              ))}
            </p>
          )}

          {series.error && <Notice kind="error">{series.error.message}</Notice>}
          <section className="block">
            <TrendChart bars={bars} />
          </section>
        </>
      )}

      {breakdown.error && <Notice kind="error">{breakdown.error.message}</Notice>}
      {breakdown.data && <Breakdown data={breakdown.data} />}
    </>
  );
}
