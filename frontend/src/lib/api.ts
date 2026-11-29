import { config } from './config';
import { supabase } from './supabase';
import type {
  AssistantResponse,
  AssistantTurn,
  AuditActionInfo,
  AuditEntry,
  BreakdownResponse,
  Category,
  OverviewResponse,
  Page,
  PeriodKind,
  Profile,
  QueueItem,
  QueueStatus,
  ReanalysisResponse,
  ReportCreate,
  ReportCreated,
  ReportFilters,
  ReportItem,
  Role,
  TimeseriesResponse,
  UserOut,
  UserStatus,
  UserUpdated,
  UserWithPassword,
} from './types';

export const PASSWORD_CHANGE_REQUIRED = 'Password change required before using the system';
export const PROFILE_STALE_EVENT = 'auth:profile-stale';

export class ApiError extends Error {
  status: number;
  retryAfter?: number;
  constructor(status: number, message: string, retryAfter?: number) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.retryAfter = retryAfter;
  }
}

type Query = Record<string, string | number | boolean | null | undefined>;

function queryString(query?: Query): string {
  if (!query) return '';
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(query)) {
    if (value === undefined || value === null || value === '') continue;
    params.set(key, String(value));
  }
  const text = params.toString();
  return text ? `?${text}` : '';
}

// FastAPI answers {"detail": "text"} for our own errors and {"detail": [{loc, msg}]} for 422 checks.
function messageFrom(body: unknown, status: number): string {
  const detail = (body as { detail?: unknown } | null)?.detail;
  if (typeof detail === 'string' && detail) return detail;
  if (Array.isArray(detail) && detail.length > 0) {
    return detail
      .map((item) => String((item as { msg?: string }).msg ?? '').replace(/^Value error, /, ''))
      .filter(Boolean)
      .join(' ');
  }
  if (status === 429) return 'Too many requests. Please wait a moment and try again.';
  if (status >= 500) return 'The service is not available right now. Please try again.';
  return 'Something went wrong. Please try again.';
}

interface Options {
  query?: Query;
  body?: unknown;
  headers?: Record<string, string>;
}

async function request<T>(method: string, path: string, options: Options = {}): Promise<T> {
  const { data } = await supabase.auth.getSession();
  const token = data.session?.access_token;

  const headers: Record<string, string> = { ...options.headers };
  if (token) headers.Authorization = `Bearer ${token}`;
  if (options.body !== undefined) headers['Content-Type'] = 'application/json';

  let response: Response;
  try {
    response = await fetch(`${config.apiUrl}${path}${queryString(options.query)}`, {
      method,
      headers,
      body: options.body === undefined ? undefined : JSON.stringify(options.body),
    });
  } catch {
    throw new ApiError(0, 'Cannot reach the server. Check your connection and try again.');
  }

  if (response.status === 204) return undefined as T;

  let payload: unknown = null;
  try {
    payload = await response.json();
  } catch {
    payload = null;
  }

  if (response.ok) return payload as T;

  const message = messageFrom(payload, response.status);
  const retry = Number(response.headers.get('Retry-After'));
  if (response.status === 401) void supabase.auth.signOut();
  if (response.status === 403 && message === PASSWORD_CHANGE_REQUIRED) {
    window.dispatchEvent(new Event(PROFILE_STALE_EVENT));
  }
  throw new ApiError(response.status, message, Number.isFinite(retry) && retry > 0 ? retry : undefined);
}

export const api = {
  // Session
  me: () => request<Profile>('GET', '/api/v1/me'),
  changePassword: (new_password: string) =>
    request<void>('POST', '/api/v1/me/password', { body: { new_password } }),
  categories: () => request<Category[]>('GET', '/api/v1/categories'),

  // Reports. The Idempotency-Key makes a retried submit return the original report.
  createReport: (payload: ReportCreate, idempotencyKey: string) =>
    request<ReportCreated>('POST', '/api/v1/reports', {
      body: payload,
      headers: { 'Idempotency-Key': idempotencyKey },
    }),
  // Search is a POST so phone numbers and search text never appear in a URL or a log.
  searchReports: (filters: ReportFilters) =>
    request<Page<ReportItem>>('POST', '/api/v1/reports/search', { body: filters }),
  getReport: (id: string) => request<ReportItem>('GET', `/api/v1/reports/${id}`),

  // Users (supervisor)
  listUsers: (query: { role?: Role; status?: UserStatus } = {}) =>
    request<UserOut[]>('GET', '/api/v1/admin/users', { query }),
  createUser: (body: { full_name: string; email: string; role: Role }) =>
    request<UserWithPassword>('POST', '/api/v1/admin/users', { body }),
  updateUser: (id: string, body: { role?: Role; status?: 'active' | 'disabled' }) =>
    request<UserUpdated>('PATCH', `/api/v1/admin/users/${id}`, { body }),
  resetPassword: (id: string) =>
    request<UserWithPassword>('POST', `/api/v1/admin/users/${id}/reset-password`),

  // Analytics (supervisor)
  overview: (period: PeriodKind, date?: string) =>
    request<OverviewResponse>('GET', '/api/v1/analytics/overview', { query: { period, date } }),
  breakdown: (period: PeriodKind, date?: string) =>
    request<BreakdownResponse>('GET', '/api/v1/analytics/breakdown', { query: { period, date } }),
  timeseries: (start_date: string, end_date: string, bucket: PeriodKind = 'day') =>
    request<TimeseriesResponse>('GET', '/api/v1/analytics/timeseries', {
      query: { start_date, end_date, bucket },
    }),
  queue: (query: {
    status?: QueueStatus;
    start_date?: string;
    end_date?: string;
    limit?: number;
    offset?: number;
  }) => request<Page<QueueItem>>('GET', '/api/v1/analytics/queue', { query }),
  reanalyze: (reportId: string) =>
    request<ReanalysisResponse>('POST', `/api/v1/analytics/reports/${reportId}/reanalyze`),
  askAssistant: (question: string, history: AssistantTurn[]) =>
    request<AssistantResponse>('POST', '/api/v1/analytics/assistant', {
      body: { question, history },
    }),

  // Audit log (supervisor)
  auditLogs: (query: {
    action?: string;
    entity_type?: string;
    entity_id?: string;
    actor_id?: string;
    start_date?: string;
    end_date?: string;
    limit?: number;
    offset?: number;
  }) =>
    request<{ items: AuditEntry[]; total: number; limit: number; offset: number }>(
      'GET',
      '/api/v1/audit-logs',
      { query },
    ),
  auditActions: () => request<AuditActionInfo[]>('GET', '/api/v1/audit-logs/actions'),
};
