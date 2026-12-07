// TypeScript mirrors of the backend's response models (backend/app/schemas).

export type Role = "owner" | "admin" | "member";

export interface User {
  id: string;
  email: string;
  full_name: string;
  avatar_url: string | null;
}

export interface Organization {
  id: string;
  name: string;
  slug: string;
  role: Role;
}

export interface Me {
  user: User;
  organizations: Organization[];
}

export interface TokenResponse {
  access_token: string;
  token_type: string;
  expires_in: number;
}

export interface RegisterResponse {
  email: string;
  verification_required: boolean;
  message: string;
}

export interface GoogleTokenResponse extends TokenResponse {
  is_new_user: boolean;
}

export interface AuthProviders {
  password: boolean;
  google: boolean;
  google_client_id: string | null;
}

export type ColumnType = "integer" | "number" | "text" | "date" | "datetime" | "boolean";

export interface ColumnInfo {
  name: string;
  original_name: string;
  type: ColumnType;
  values?: string[] | null; // listed values for low-cardinality text columns
  min?: string | number | null; // range for numbers and dates
  max?: string | number | null;
}

export interface Dataset {
  id: string;
  name: string;
  table_name: string;
  source_filename: string;
  row_count: number;
  columns: ColumnInfo[];
  created_at: string;
  connection_id?: string | null; // set when imported from a connected database
  source_table?: string | null;
  updated_at?: string | null;
}

export interface DatasetPreview {
  dataset: Dataset;
  rows: Record<string, unknown>[];
}

export type AskStatus = "success" | "failed" | "cannot_answer" | "about_data" | "off_topic";

export interface AskResponse {
  id: string | null;
  question: string;
  status: AskStatus;
  sql: string | null;
  columns: string[];
  rows: unknown[][];
  row_count: number;
  truncated: boolean;
  explanation: string | null;
  error: string | null;
  attempts: number;
  duration_ms: number;
  model: string;
  examples_used: number; // 👍 answers the AI followed as examples
}

export type Feedback = "up" | "down";

export interface Suggestion {
  question: string;
  dataset: string; // which dataset the question is about
  dataset_id: string; // clicking it asks about this table only
}

export interface QueryLog {
  id: string;
  question: string;
  sql: string | null;
  status: AskStatus;
  error: string | null;
  explanation: string | null;
  row_count: number | null;
  attempts: number;
  duration_ms: number;
  model: string;
  dataset_ids: string[]; // datasets the question was about
  created_at: string;
  feedback: Feedback | null;
  feedback_note: string | null;
}

// ---------- Insights: "why did X change?" ----------

export interface PeriodRange {
  start: string; // YYYY-MM-DD, inclusive
  end: string; // YYYY-MM-DD, exclusive
}

export interface ChangeRequest {
  dataset_id: string;
  metric: string | null; // null = count rows
  date_column: string;
  period_a: PeriodRange;
  period_b: PeriodRange;
}

export interface ChangeSegment {
  value: string;
  a: number;
  b: number;
  change: number;
  change_pct: number | null;
  share_of_change: number | null;
}

export interface ChangeDimension {
  column: string;
  label: string;
  segments: ChangeSegment[];
}

export interface ChangeDriver {
  dimension: string;
  dimension_label: string;
  segment: ChangeSegment;
}

export interface ChangeAnalysis {
  dataset_id: string;
  dataset_name: string;
  metric: string | null;
  metric_label: string;
  date_column: string;
  period_a: PeriodRange & { label: string };
  period_b: PeriodRange & { label: string };
  total_a: number;
  total_b: number;
  change: number;
  change_pct: number | null;
  dimensions: ChangeDimension[];
  top_drivers: ChangeDriver[];
}

// ---------- Forecast ----------

export interface MonthPoint {
  month: string; // YYYY-MM
  value: number;
  low: number | null;
  high: number | null;
  actual_part: number | null; // partial month: amount that already happened
  actual_days: number | null;
}

export interface Backtest {
  months: string[];
  actual: number[];
  model: number[];
  naive: number[];
  model_mape: number;
  naive_mape: number;
  beats_naive: boolean;
}

export interface ForecastResult {
  dataset_id: string;
  dataset_name: string;
  metric: string | null;
  metric_label: string;
  method: string;
  history: MonthPoint[];
  forecast: MonthPoint[];
  backtest: Backtest | null;
  notes: string[];
}

// ---------- Dashboard ----------

export interface DashboardTile {
  id: string;
  title: string;
  question: string;
  dataset_ids: string[];
  position: number;
  created_by_id: string | null;
  created_at: string;
}

export interface TileData {
  columns: string[];
  rows: unknown[][];
  row_count: number;
  truncated: boolean;
  refreshed_at: string;
}

// ---------- Database connections ----------

export interface DbConnection {
  id: string;
  name: string;
  kind: string;
  host: string;
  port: number;
  database: string;
  username: string;
  ssl_mode: string;
  last_synced_at: string | null;
  last_error: string | null;
  created_at: string;
  dataset_count: number;
}

export interface SourceTable {
  schema: string;
  name: string;
  qualified: string;
  rows_estimate: number | null;
}

// ---------- Scheduled email reports ----------

export type Frequency = "daily" | "weekly" | "monthly";

export interface Recipient {
  id: string;
  email: string;
  full_name: string;
}

export interface ReportInput {
  name: string;
  frequency: Frequency;
  hour: number; // local hour in `timezone`
  weekday: number | null; // weekly: 0 = Monday
  day_of_month: number | null; // monthly: 1-28
  timezone: string;
  tile_ids: string[]; // empty = every dashboard tile
  recipient_ids: string[];
  enabled: boolean;
}

export interface Report extends Omit<ReportInput, "recipient_ids"> {
  id: string;
  schedule: string; // "Every Monday at 08:00 (Africa/Addis_Ababa)"
  recipients: Recipient[];
  next_run_at: string | null;
  last_sent_at: string | null;
  last_error: string | null;
}
