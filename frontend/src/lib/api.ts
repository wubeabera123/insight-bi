// The only place that talks to the backend: adds auth + organization headers
// and turns FastAPI errors into readable messages.

export const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";
const TOKEN_KEY = "insightbi.token";
const ORG_KEY = "insightbi.org";
export const LOGOUT_EVENT = "insightbi:logout";

export class ApiError extends Error {
  /** Machine-readable reason when the backend sends one, e.g. "email_not_verified". */
  constructor(message: string, public status: number, public code?: string) {
    super(message);
  }
}

function read(key: string): string | null {
  try {
    return localStorage.getItem(key);
  } catch {
    return null; // private mode / blocked storage
  }
}

function write(key: string, value: string | null) {
  try {
    if (value === null) localStorage.removeItem(key);
    else localStorage.setItem(key, value);
  } catch {
    /* ignore */
  }
}

export const session = {
  getToken: () => read(TOKEN_KEY),
  setToken: (token: string | null) => write(TOKEN_KEY, token),
  getOrgId: () => read(ORG_KEY),
  setOrgId: (id: string | null) => write(ORG_KEY, id),
  clear() {
    write(TOKEN_KEY, null);
    write(ORG_KEY, null);
  },
};

interface RequestOptions {
  method?: "GET" | "POST" | "PUT" | "PATCH" | "DELETE";
  json?: unknown;
  form?: FormData | URLSearchParams;
  signal?: AbortSignal;
}

function errorMessage(body: unknown, fallback: string): string {
  const detail = (body as { detail?: unknown })?.detail;
  if (typeof detail === "string") return detail;
  if (detail && typeof detail === "object" && "message" in detail) return String((detail as { message: unknown }).message);
  if (Array.isArray(detail)) {
    // FastAPI validation errors: [{loc: [...], msg: "..."}]
    return detail
      .map((d: { loc?: unknown[]; msg?: string }) => {
        const field = d.loc?.[d.loc.length - 1];
        return field ? `${field}: ${d.msg}` : d.msg;
      })
      .join("; ");
  }
  return fallback;
}

export async function api<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const headers: Record<string, string> = {};
  const token = session.getToken();
  const orgId = session.getOrgId();
  if (token) headers.Authorization = `Bearer ${token}`;
  if (orgId) headers["X-Organization-Id"] = orgId;

  let body: BodyInit | undefined;
  if (options.json !== undefined) {
    headers["Content-Type"] = "application/json";
    body = JSON.stringify(options.json);
  } else if (options.form) {
    body = options.form; // browser sets the multipart/urlencoded Content-Type
  }

  let response: Response;
  try {
    response = await fetch(`${API_URL}/api${path}`, {
      method: options.method ?? (body ? "POST" : "GET"),
      headers,
      body,
      signal: options.signal,
    });
  } catch {
    throw new ApiError("Cannot reach the server. Is the backend running?", 0);
  }

  if (response.status === 401 && token) {
    session.clear();
    window.dispatchEvent(new Event(LOGOUT_EVENT)); // token expired -> back to login
  }

  if (!response.ok) {
    const data = await response.json().catch(() => null);
    const detail = (data as { detail?: { code?: string } } | null)?.detail;
    const code = detail && typeof detail === "object" ? detail.code : undefined;
    throw new ApiError(errorMessage(data, `Request failed (${response.status})`), response.status, code);
  }
  if (response.status === 204) return undefined as T;
  return (await response.json()) as T;
}

/** A `?next=` value that is safe to redirect to: only paths on this site ("/x", never "//evil.com"). */
export function safeNext(value: string | null | undefined): string | null {
  return value && value.startsWith("/") && !value.startsWith("//") && !value.startsWith("/\\") ? value : null;
}

/** Downloads a file from the API (with auth headers, so a plain link can't do it). */
export async function download(path: string, fallbackName: string): Promise<void> {
  const headers: Record<string, string> = {};
  const token = session.getToken();
  const orgId = session.getOrgId();
  if (token) headers.Authorization = `Bearer ${token}`;
  if (orgId) headers["X-Organization-Id"] = orgId;
  const response = await fetch(`${API_URL}/api${path}`, { headers });
  if (!response.ok) {
    const data = await response.json().catch(() => null);
    throw new ApiError(errorMessage(data, `Download failed (${response.status})`), response.status);
  }
  const name = /filename="([^"]+)"/.exec(response.headers.get("Content-Disposition") ?? "")?.[1] ?? fallbackName;
  const url = URL.createObjectURL(await response.blob());
  const link = Object.assign(document.createElement("a"), { href: url, download: name });
  link.click();
  URL.revokeObjectURL(url);
}
