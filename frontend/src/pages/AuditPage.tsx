import { useState } from 'react';
import { keepPreviousData, useQuery } from '@tanstack/react-query';
import { api, ApiError } from '../lib/api';
import { formatDateTime } from '../lib/format';
import { useUsers } from '../lib/queries';
import type { AuditActionInfo, AuditEntry } from '../lib/types';
import { Empty, Notice, PageHead, Pager } from '../components/ui';

const LIMIT = 50;
const NONE = { action: '', actor_id: '', start_date: '', end_date: '' };

export function AuditPage() {
  const [filters, setFilters] = useState(NONE);
  const [offset, setOffset] = useState(0);

  const actions = useQuery<AuditActionInfo[], ApiError>({ queryKey: ['audit-actions'], queryFn: api.auditActions, staleTime: 10 * 60_000 });
  const users = useUsers();
  const log = useQuery<{ items: AuditEntry[]; total: number; limit: number; offset: number }, ApiError>({
    queryKey: ['audit', filters, offset],
    queryFn: () =>
      api.auditLogs({
        action: filters.action || undefined,
        actor_id: filters.actor_id || undefined,
        start_date: filters.start_date || undefined,
        end_date: filters.end_date || undefined,
        limit: LIMIT,
        offset,
      }),
    placeholderData: keepPreviousData,
  });

  function set(key: keyof typeof NONE, value: string) {
    setFilters((current) => ({ ...current, [key]: value }));
    setOffset(0);
  }

  const filtered = JSON.stringify(filters) !== JSON.stringify(NONE);

  return (
    <>
      <PageHead title="Audit log" />
      <div className="filters">
        <select aria-label="Action" value={filters.action} onChange={(e) => set('action', e.target.value)}>
          <option value="">All actions</option>
          {actions.data?.map((a) => (
            <option key={a.action} value={a.action}>{a.label}</option>
          ))}
        </select>
        <select aria-label="Person" value={filters.actor_id} onChange={(e) => set('actor_id', e.target.value)}>
          <option value="">Anyone</option>
          {users.data?.map((u) => (
            <option key={u.id} value={u.id}>{u.full_name}</option>
          ))}
        </select>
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

      {log.error && <Notice kind="error">{log.error.message}</Notice>}
      {log.isPending && !log.data ? (
        <p className="muted">Loading</p>
      ) : log.data && log.data.items.length === 0 ? (
        <Empty>No entries.</Empty>
      ) : (
        log.data && (
          <>
            <div className={`table-wrap${log.isPlaceholderData ? ' is-stale' : ''}`}>
              <table>
                <tbody>
                  {log.data.items.map((entry) => (
                    <tr key={entry.id}>
                      <td className="nowrap muted">{formatDateTime(entry.created_at)}</td>
                      <td>{entry.actor_name ?? 'System'}</td>
                      <td>
                        {entry.action_label}
                        <span className="muted"> {entry.entity_name ?? entry.entity_type}</span>
                        {Object.keys(entry.metadata).length > 0 && (
                          <details>
                            <summary>Details</summary>
                            <pre className="meta">{JSON.stringify(entry.metadata, null, 2)}</pre>
                          </details>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <Pager total={log.data.total} limit={log.data.limit} offset={log.data.offset} onChange={setOffset} />
          </>
        )
      )}
    </>
  );
}
