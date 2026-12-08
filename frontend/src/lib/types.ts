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
  restricted_columns: Record<string, string[]>; // owners/admins: column -> members who may see it
  hidden_column_count: number; // members: columns hidden from them
  version: number; // data version: a newer upload adds one
}

export interface DatasetVersion {
  id: string;
  version: number;
  source_filename: string;
  row_count: number;
  column_count: number;
  created_at: string;
  created_by: string | null;
  current: boolean;
  kept: boolean; // are its rows still kept (preview / restore)?
  restored_from: number | null;
}

export interface ColumnChanges {
  old_rows: number;
  new_rows: number;
  added: string[];
  removed: string[];
  retyped: { column: string; old: string; new: string }[];
  affected_tiles: string[]; // dashboard tiles that read a removed column
}

export interface ReplaceResult {
  dataset: Dataset;
  changes: ColumnChanges;
}

export interface VersionPreview {
  version: DatasetVersion;
  rows: Record<string, unknown>[];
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
  glossary_terms: string[]; // company definitions the AI followed
  follow_up_of: string | null; // the earlier answer this follow-up built on
  context: string | null; // earlier questions of the conversation ("Revenue by branch → Only October")
  language: AnswerLanguage; // language of the explanation and messages
}

export type AnswerLanguage = "en" | "am"; // English, Amharic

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
  follow_up_of_id: string | null;
  context: string | null; // earlier questions when this was a follow-up
  language: AnswerLanguage | null;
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

export type DbKind = "postgresql" | "mysql" | "sqlserver";

export interface DbConnection {
  id: string;
  name: string;
  kind: DbKind;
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

// ---------- Alerts ----------

export type AlertCondition = "above" | "below" | "drops_by" | "rises_by";

export interface AlertInput {
  name: string;
  tile_id: string;
  column: string | null; // null = first number of the tile's first row
  condition: AlertCondition;
  threshold: number; // value, or percent for drops_by / rises_by
  frequency: "hourly" | "daily";
  hour: number | null;
  timezone: string;
  recipient_ids: string[];
  enabled: boolean;
}

export interface AlertEvent {
  value: number;
  previous_value: number | null;
  message: string;
  notified: number;
  created_at: string;
}

export interface AlertRule extends Omit<AlertInput, "recipient_ids"> {
  id: string;
  tile_title: string;
  rule: string; // "drops by 20% or more"
  schedule: string; // "Checked every day at 08:00 (Africa/Addis_Ababa)"
  recipients: Recipient[];
  triggered: boolean;
  last_value: number | null;
  last_checked_at: string | null;
  next_check_at: string | null;
  last_triggered_at: string | null;
  last_error: string | null;
  events: AlertEvent[];
}

export interface TileNumber {
  column: string;
  value: number;
}

// ---------- Team ----------


export interface TeamMember {
  id: string; // membership id
  user_id: string;
  email: string;
  full_name: string;
  role: Role;
  joined_at: string;
  is_you: boolean;
}

export interface Invitation {
  id: string;
  email: string;
  role: "admin" | "member";
  invited_by: string | null;
  sent_at: string;
  expires_at: string;
  expired: boolean;
}

export interface InviteInfo {
  organization: string;
  email: string;
  role: "admin" | "member";
  invited_by: string | null;
  account_exists: boolean;
}

export interface Joined {
  organization_id: string;
  access_token: string | null;
}

export interface GlossaryTerm {
  id: string;
  term: string;
  definition: string;
  calculation: string | null;
  synonyms: string[];
  searchable_by_meaning: boolean;
  updated_at: string;
}

export interface AuditEvent {
  id: string;
  created_at: string;
  actor_id: string | null;
  actor_name: string;
  action: string; // e.g. "dataset.deleted"
  description: string; // e.g. "Deleted a dataset: Sales 2025"
  target_type: string | null;
  target_id: string | null;
  target_label: string | null;
  details: Record<string, unknown>;
  ip_address: string | null;
}

export interface AuditCategory {
  category: string;
  actions: Record<string, string>;
}
