import { useEffect, useRef, useState, type ReactNode } from 'react';
import type { ReportItem } from '../lib/types';

export function PageHead({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <header className="page-head">
      <h1>{title}</h1>
      {children && <div className="page-actions">{children}</div>}
    </header>
  );
}

export function Notice({ kind, children }: { kind: 'error' | 'success'; children: ReactNode }) {
  return (
    <div className={`notice notice-${kind}`} role={kind === 'error' ? 'alert' : 'status'}>
      {children}
    </div>
  );
}

export function Field({
  label,
  error,
  children,
  htmlFor,
}: {
  label: string;
  error?: string | null;
  children: ReactNode;
  htmlFor: string;
}) {
  return (
    <div className="field">
      <label htmlFor={htmlFor}>{label}</label>
      {children}
      {error && <p className="field-error">{error}</p>}
    </div>
  );
}

export function Empty({ children }: { children: ReactNode }) {
  return <div className="empty">{children}</div>;
}

// A sentiment when there is one, or the state of the analysis. Nothing for reports never analysed.
export function Status({
  sentiment,
  analysisStatus,
}: Pick<ReportItem, 'sentiment'> & { analysisStatus: string | null }) {
  if (sentiment) return <span className={`status status-${sentiment.toLowerCase()}`}>{sentiment}</span>;
  if (analysisStatus === 'failed') return <span className="status status-failed">Failed</span>;
  if (analysisStatus && analysisStatus !== 'completed') {
    return <span className="status status-pending">Analysing</span>;
  }
  return null;
}

export function Pager({
  total,
  limit,
  offset,
  onChange,
}: {
  total: number;
  limit: number;
  offset: number;
  onChange: (offset: number) => void;
}) {
  if (total <= limit) return null;
  return (
    <div className="pager">
      <span>
        {offset + 1} to {Math.min(offset + limit, total)} of {total}
      </span>
      <div className="row-actions">
        <button className="btn btn-quiet btn-small" disabled={offset === 0} onClick={() => onChange(Math.max(0, offset - limit))}>
          Previous
        </button>
        <button className="btn btn-quiet btn-small" disabled={offset + limit >= total} onClick={() => onChange(offset + limit)}>
          Next
        </button>
      </div>
    </div>
  );
}

// Asks twice before a risky action. The second click must come within a few seconds.
export function ConfirmButton({
  label,
  confirmLabel,
  onConfirm,
  disabled,
  menu,
}: {
  label: string;
  confirmLabel: string;
  onConfirm: () => void;
  disabled?: boolean;
  menu?: boolean;
}) {
  const [armed, setArmed] = useState(false);
  useEffect(() => {
    if (!armed) return;
    const timer = setTimeout(() => setArmed(false), 4000);
    return () => clearTimeout(timer);
  }, [armed]);
  return (
    <button
      type="button"
      className={`${menu ? 'menu-item' : 'btn btn-small btn-quiet'}${armed ? ' is-armed' : ''}`}
      disabled={disabled}
      onClick={() => {
        if (armed) {
          setArmed(false);
          onConfirm();
        } else {
          setArmed(true);
        }
      }}
    >
      {armed ? confirmLabel : label}
    </button>
  );
}

// A small row menu. Closes on outside click, Escape, or when an item calls close().
export function Menu({ label, children }: { label: string; children: (close: () => void) => ReactNode }) {
  const ref = useRef<HTMLDetailsElement>(null);
  const close = () => {
    if (ref.current) ref.current.open = false;
  };
  useEffect(() => {
    const outside = (event: MouseEvent) => {
      if (ref.current?.open && !ref.current.contains(event.target as Node)) close();
    };
    document.addEventListener('click', outside);
    return () => document.removeEventListener('click', outside);
  }, []);
  return (
    <details ref={ref} className="menu" onKeyDown={(e) => e.key === 'Escape' && close()}>
      <summary aria-label={label}>
        <span aria-hidden="true">•••</span>
      </summary>
      <div className="menu-list">{children(close)}</div>
    </details>
  );
}
