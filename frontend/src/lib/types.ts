export type Role = 'agent' | 'supervisor';
export type Sentiment = 'Positive' | 'Negative' | 'Neutral';
export type UserStatus = 'invited' | 'active' | 'disabled';

export interface Profile {
  id: string;
  full_name: string;
  email: string;
  role: Role;
  status: string;
  must_change_password: boolean;
}

export interface Category {
  id: string;
  name: string;
}

export interface Page<T> {
  items: T[];
  total: number;
  limit: number;
  offset: number;
}

// Reports
export interface ReportCreate {
  category_id: string;
  customer_phone: string;
  original_description: string;
}

export interface ReportCreated {
  id: string;
  status: string;
  created_at: string;
  analysis_status: string | null;
  duplicate: boolean;
}

export interface ReportFilters {
  category_id?: string;
  agent_id?: string;
  start_date?: string;
  end_date?: string;
  sentiment?: Sentiment;
  search?: string;
  phone?: string;
  limit?: number;
  offset?: number;
}

export interface ReportItem {
  id: string;
  agent_id: string;
  category_id: string;
  customer_phone_masked: string;
  original_description: string;
  status: string;
  created_at: string;
  sentiment: Sentiment | null;
  // Latest analysis: pending, completed or failed. null when the report is never analysed.
  analysis_status: string | null;
}

// Users
export interface UserOut {
  id: string;
  full_name: string;
  email: string;
  role: Role;
  status: UserStatus;
  must_change_password: boolean;
  created_at: string;
}

export interface UserWithPassword {
  user: UserOut;
  temporary_password: string;
}

export interface UserUpdated {
  user: UserOut;
  warnings: string[];
}

// Analytics
export type PeriodKind = 'day' | 'week' | 'month';

export interface Counts {
  total_reports: number;
  feedback_reports: number;
  positive: number;
  negative: number;
  neutral: number;
  pending: number;
  failed: number;
  review_flagged: number;
  classified_feedback: number;
}

export interface PeriodInfo {
  kind: PeriodKind;
  start_date: string;
  end_date: string;
  timezone: string;
  in_progress: boolean;
  as_of: string | null;
}

export interface Change {
  absolute: number;
  percent: number | null;
}

export interface OverviewResponse {
  period: PeriodInfo;
  current: Counts;
  previous: { start: string; end: string; counts: Counts };
  change: Record<string, Change>;
}

export interface CategoryRow {
  category_id: string;
  category_name: string;
  report_count: number;
}

export interface AgentRow {
  agent_id: string;
  agent_name: string;
  total_reports: number;
  feedback_reports: number;
  positive: number;
  negative: number;
  neutral: number;
  pending: number;
  failed: number;
}

export interface BreakdownResponse {
  period: PeriodInfo;
  by_category: CategoryRow[];
  by_agent: AgentRow[];
}

export interface SeriesPoint {
  bucket_start: string;
  total_reports: number;
  feedback_reports: number;
  positive: number;
  negative: number;
  neutral: number;
  pending: number;
  failed: number;
}

export interface TimeseriesResponse {
  timezone: string;
  bucket: string;
  start_date: string;
  end_date: string;
  points: SeriesPoint[];
}

export type QueueStatus = 'review' | 'failed' | 'pending';

export interface QueueItem {
  analysis_id: string | null;
  report_id: string;
  agent_id: string;
  agent_name: string;
  category: string;
  customer_phone_masked: string;
  original_description: string;
  analysis_status: string;
  sentiment: string | null;
  confidence: number | null;
  review_required: boolean;
  attempts: number;
  last_error: string | null;
  submitted_at: string;
}

export interface ReanalysisResponse {
  report_id: string;
  analysis_id: string;
  analysis_status: string;
  already_queued: boolean;
}

// Audit log
export interface AuditEntry {
  id: string;
  created_at: string;
  actor_id: string | null;
  actor_name: string | null;
  action: string;
  action_label: string;
  entity_type: string;
  entity_id: string | null;
  entity_name: string | null;
  metadata: Record<string, unknown>;
}

export interface AuditActionInfo {
  action: string;
  label: string;
}

// Assistant
export interface AssistantTurn {
  role: 'user' | 'assistant';
  text: string;
}

export interface AssistantResponse {
  status: 'answered' | 'needs_clarification' | 'unsupported';
  answer: string;
  interpretation: {
    intent: string;
    period: string | null;
    start_date: string | null;
    end_date: string | null;
    timezone: string;
    compared_with: string | null;
  } | null;
  data: Record<string, unknown> | null;
  drilldown: { endpoint: string; method: string; params: Record<string, string> } | null;
}
