import { useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api, ApiError } from '../lib/api';
import { PAGE_SIZE } from '../lib/config';
import { formatDateTime } from '../lib/format';
import type { Page, QueueItem, QueueStatus, ReanalysisResponse } from '../lib/types';
import { Empty, Notice, PageHead, Pager } from '../components/ui';

const TABS: { status: QueueStatus; label: string }[] = [
  { status: 'review', label: 'To review' },
  { status: 'failed', label: 'Failed' },
  { status: 'pending', label: 'Waiting' },
];

const isStatus = (value: string | null): value is QueueStatus => TABS.some((t) => t.status === value);

export function QueuePage() {
  const [params, setParams] = useSearchParams();
  const requested = params.get('status');
  const status: QueueStatus = isStatus(requested) ? requested : 'review';
  const [offset, setOffset] = useState(0);
  const [results, setResults] = useState<Record<string, { ok: boolean; text: string }>>({});
  const queryClient = useQueryClient();

  const queue = useQuery<Page<QueueItem>, ApiError>({
    queryKey: ['queue', status, offset],
    queryFn: () => api.queue({ status, limit: PAGE_SIZE, offset }),
    placeholderData: keepPreviousData,
  });

  const reanalyze = useMutation<ReanalysisResponse, ApiError, string>({
    mutationFn: (reportId) => api.reanalyze(reportId),
    onSuccess: (result) => {
      setResults((c) => ({ ...c, [result.report_id]: { ok: true, text: result.already_queued ? 'Already waiting.' : 'Queued.' } }));
      void queryClient.invalidateQueries({ queryKey: ['queue'] });
      void queryClient.invalidateQueries({ queryKey: ['overview'] });
    },
    onError: (error, reportId) => {
      const wait = error.retryAfter ? ` Try again in ${error.retryAfter}s.` : '';
      setResults((c) => ({ ...c, [reportId]: { ok: false, text: `${error.message}${wait}` } }));
    },
  });

  function choose(next: QueueStatus) {
    setOffset(0);
    setParams({ status: next });
  }

  return (
    <>
      <PageHead title="Review" />
      <div className="tabs" role="tablist">
        {TABS.map((t) => (
          <button key={t.status} role="tab" aria-selected={t.status === status} className={t.status === status ? 'is-on' : ''} onClick={() => choose(t.status)}>
            {t.label}
          </button>
        ))}
      </div>

      {queue.error && <Notice kind="error">{queue.error.message}</Notice>}
      {queue.isPending && !queue.data ? (
        <p className="muted">Loading</p>
      ) : queue.data && queue.data.items.length === 0 ? (
        <Empty>Nothing here.</Empty>
      ) : (
        queue.data && (
          <>
            <ul className={`rows${queue.isPlaceholderData ? ' is-stale' : ''}`}>
              {queue.data.items.map((item) => {
                const result = results[item.report_id];
                const working = reanalyze.isPending && reanalyze.variables === item.report_id;
                return (
                  <li key={item.analysis_id ?? item.report_id} className="row row-static">
                    <div className="row-main">
                      <Link to={`/reports/${item.report_id}`} className="row-text row-link">
                        {item.original_description}
                      </Link>
                      <p className="row-meta">
                        <span>{item.agent_name}</span>
                        <span>{item.category}</span>
                        <span>{formatDateTime(item.submitted_at)}</span>
                        {item.sentiment && <span>{item.sentiment}{item.confidence !== null ? ` ${Math.round(item.confidence * 100)}%` : ''}</span>}
                        {item.attempts > 1 && <span>{item.attempts} attempts</span>}
                      </p>
                      {item.last_error && <p className="row-error">{item.last_error}</p>}
                      {result && <p className={result.ok ? 'saved' : 'field-error'} role="status">{result.text}</p>}
                    </div>
                    {status !== 'pending' && (
                      <button className="btn btn-quiet btn-small" disabled={working} onClick={() => reanalyze.mutate(item.report_id)}>
                        {working ? 'Queuing' : 'Analyse again'}
                      </button>
                    )}
                  </li>
                );
              })}
            </ul>
            <Pager total={queue.data.total} limit={queue.data.limit} offset={queue.data.offset} onChange={setOffset} />
          </>
        )
      )}
    </>
  );
}
