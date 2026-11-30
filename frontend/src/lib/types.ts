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
}

export interface Dataset {
  id: string;
  name: string;
  table_name: string;
  source_filename: string;
  row_count: number;
  columns: ColumnInfo[];
  created_at: string;
}

export interface DatasetPreview {
  dataset: Dataset;
  rows: Record<string, unknown>[];
}

export type AskStatus = "success" | "failed" | "cannot_answer";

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
  created_at: string;
}
