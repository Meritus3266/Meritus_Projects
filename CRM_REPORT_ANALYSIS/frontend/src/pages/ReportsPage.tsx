import { useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { keepPreviousData, useQuery } from '@tanstack/react-query';
import { useAuth } from '../auth/AuthProvider';
import { api, ApiError } from '../lib/api';
import { PAGE_SIZE } from '../lib/config';
import { formatDateTime } from '../lib/format';
import { phoneDigits } from '../lib/phone';
import { useCategories, useDebounced, useNames, useUsers } from '../lib/queries';
import type { Page, ReportFilters, ReportItem, Sentiment } from '../lib/types';
import { Empty, Notice, PageHead, Pager, Status } from '../components/ui';

interface Filters {
  q: string;
  category_id: string;
  agent_id: string;
  sentiment: '' | Sentiment;
  start_date: string;
  end_date: string;
}

const NONE: Filters = { q: '', category_id: '', agent_id: '', sentiment: '', start_date: '', end_date: '' };

// One box for text or a phone number: eleven digits means a phone, anything else is a text search.
function toRequest(f: Filters, offset: number): ReportFilters {
  const request: ReportFilters = { limit: PAGE_SIZE, offset };
  const q = f.q.trim();
  if (q) {
    if (/^[0-9 -]+$/.test(q) && phoneDigits(q).length === 11) request.phone = q;
    else request.search = q;
  }
  if (f.category_id) request.category_id = f.category_id;
  if (f.agent_id) request.agent_id = f.agent_id;
  if (f.sentiment) request.sentiment = f.sentiment;
  if (f.start_date) request.start_date = f.start_date;
  if (f.end_date) request.end_date = f.end_date;
  return request;
}

const pickName = (item: { full_name: string }) => item.full_name;
const pickCategory = (item: { name: string }) => item.name;

export function ReportsPage() {
  const { profile } = useAuth();
  const isSupervisor = profile?.role === 'supervisor';

  const [filters, setFilters] = useState<Filters>(NONE);
  const [offset, setOffset] = useState(0);
  const debouncedQ = useDebounced(filters.q);
  const active = useMemo(() => ({ ...filters, q: debouncedQ }), [filters, debouncedQ]);

  const categories = useCategories();
  const users = useUsers(isSupervisor);
  const categoryName = useNames(categories.data, pickCategory);
  const agentName = useNames(users.data, pickName);

  const request = useMemo(() => toRequest(active, offset), [active, offset]);
  const reports = useQuery<Page<ReportItem>, ApiError>({
    queryKey: ['reports', request],
    queryFn: () => api.searchReports(request),
    placeholderData: keepPreviousData,
  });

  function set<K extends keyof Filters>(key: K, value: Filters[K]) {
    setFilters((current) => ({ ...current, [key]: value }));
    setOffset(0);
  }

  const filtered = JSON.stringify(filters) !== JSON.stringify(NONE);

  return (
    <>
      <PageHead title={isSupervisor ? 'Reports' : 'My reports'} />

      <div className="filters">
        <input className="grow" type="search" aria-label="Search" placeholder="Search" value={filters.q} onChange={(e) => set('q', e.target.value)} />
        <select aria-label="Category" value={filters.category_id} onChange={(e) => set('category_id', e.target.value)}>
          <option value="">All categories</option>
          {categories.data?.map((c) => (
            <option key={c.id} value={c.id}>{c.name}</option>
          ))}
        </select>
        <select aria-label="Sentiment" value={filters.sentiment} onChange={(e) => set('sentiment', e.target.value as Filters['sentiment'])}>
          <option value="">Any sentiment</option>
          <option value="Positive">Positive</option>
          <option value="Neutral">Neutral</option>
          <option value="Negative">Negative</option>
        </select>
        {isSupervisor && (
          <select aria-label="Agent" value={filters.agent_id} onChange={(e) => set('agent_id', e.target.value)}>
            <option value="">All agents</option>
            {users.data?.map((u) => (
              <option key={u.id} value={u.id}>{u.full_name}</option>
            ))}
          </select>
        )}
        <div className="range">
          <label className="date">
            <span>From</span>
            <input type="date" value={filters.start_date} onChange={(e) => set('start_date', e.target.value)} />
          </label>
          <label className="date">
            <span>To</span>
            <input type="date" value={filters.end_date} onChange={(e) => set('end_date', e.target.value)} />
          </label>
        </div>
        {filtered && (
          <button type="button" className="btn btn-quiet btn-small" onClick={() => { setFilters(NONE); setOffset(0); }}>
            Clear
          </button>
        )}
      </div>

      {reports.error && <Notice kind="error">{reports.error.message}</Notice>}

      {reports.isPending && !reports.data ? (
        <p className="muted">Loading</p>
      ) : reports.data && reports.data.items.length === 0 ? (
        <Empty>
          {filtered ? 'No matches.' : isSupervisor ? 'No reports yet.' : <Link to="/new">Record your first report</Link>}
        </Empty>
      ) : (
        reports.data && (
          <>
            <ul className={`rows${reports.isPlaceholderData ? ' is-stale' : ''}`}>
              {reports.data.items.map((report) => (
                <li key={report.id}>
                  <Link to={`/reports/${report.id}`} className="row">
                    <div className="row-main">
                      <p className="row-text">{report.original_description}</p>
                      <p className="row-meta">
                        <span>{categoryName.get(report.category_id)}</span>
                        <span>{report.customer_phone_masked}</span>
                        {isSupervisor && <span>{agentName.get(report.agent_id)}</span>}
                        <span>{formatDateTime(report.created_at)}</span>
                      </p>
                    </div>
                    <Status sentiment={report.sentiment} analysisStatus={report.analysis_status} />
                  </Link>
                </li>
              ))}
            </ul>
            <Pager total={reports.data.total} limit={reports.data.limit} offset={reports.data.offset} onChange={setOffset} />
          </>
        )
      )}
    </>
  );
}
