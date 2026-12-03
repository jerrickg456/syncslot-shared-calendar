export const API_URL = (process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000").replace(/\/$/, "");
const TOKEN_KEY = "syncslot_token";

export type Person = {
  user_id: string | null;
  email: string | null;
  name: string;
  color: string;
  picture?: string | null;
  registered: boolean;
};

export type EventSource = "web" | "claude_mcp" | "google_calendar" | string;

export type CalEvent = {
  id: string;
  title: string;
  description: string;
  start: string;
  end: string;
  timezone: string;
  all_day: boolean;
  blocks_time: boolean;
  owner: Person;
  updated_by: Person | null;
  source: EventSource;
  html_link?: string | null;
  created?: string | null;
  updated?: string | null;
  is_mine: boolean;
};

export type ConflictItem = {
  event_id: string;
  title: string;
  owner: Person;
  is_yours: boolean;
  start: string;
  end: string;
  label: string;
};

export type Suggestion = { start: string; end: string; label: string; same_day: boolean };

export type ConflictPayload = {
  conflict: boolean;
  message: string;
  requested: { title: string; start: string; end: string; timezone: string; label: string };
  conflicts: ConflictItem[];
  suggestions: Suggestion[];
  working_hours?: string;
};

export type Me = {
  id: string;
  email: string;
  name: string;
  picture: string | null;
  color: string;
  timezone: string | null;
  google_connected: boolean;
};

export type Activity = {
  id: string;
  at: string;
  action: "created" | "updated" | "deleted" | "conflict_blocked" | "signed_in" | string;
  source: EventSource;
  actor: { email: string; name: string; color?: string };
  title?: string;
  start?: string;
  end?: string;
  timezone?: string;
  details?: string;
};

export type ApiKey = { id: string; name: string; prefix: string; created_at: string; last_used_at: string | null };

export type CalendarInfo = {
  id: string;
  summary: string;
  timeZone: string;
  embed_url: string;
  working_hours: { start: string; end: string };
  default_timezone: string;
};

export class ApiError extends Error {
  status: number;
  code: string;
  body: unknown;
  constructor(status: number, code: string, message: string, body: unknown) {
    super(message);
    this.status = status;
    this.code = code;
    this.body = body;
  }
  get conflict(): ConflictPayload | null {
    return this.status === 409 ? (this.body as ConflictPayload) : null;
  }
}

export const tokenStore = {
  get(): string | null {
    if (typeof window === "undefined") return null;
    return window.localStorage.getItem(TOKEN_KEY);
  },
  set(token: string) {
    window.localStorage.setItem(TOKEN_KEY, token);
  },
  clear() {
    window.localStorage.removeItem(TOKEN_KEY);
  },
};

type Options = { method?: string; body?: unknown; signal?: AbortSignal; params?: Record<string, string> };

export async function api<T>(path: string, opts: Options = {}): Promise<T> {
  const url = new URL(API_URL + path);
  Object.entries(opts.params || {}).forEach(([k, v]) => url.searchParams.set(k, v));
  const token = tokenStore.get();
  let res: Response;
  try {
    res = await fetch(url, {
      method: opts.method || "GET",
      headers: {
        ...(opts.body !== undefined ? { "Content-Type": "application/json" } : {}),
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
      },
      body: opts.body !== undefined ? JSON.stringify(opts.body) : undefined,
      signal: opts.signal,
      cache: "no-store",
    });
  } catch (e) {
    if ((e as Error).name === "AbortError") throw e;
    throw new ApiError(0, "network", "Can't reach the calendar server. Check your connection and try again.", null);
  }
  if (res.status === 204) return undefined as T;
  const data = await res.json().catch(() => null);
  if (!res.ok) {
    if (res.status === 409) throw new ApiError(409, "conflict", data?.message || "Scheduling conflict", data);
    const detail = data?.detail;
    const message =
      (typeof detail === "object" && detail?.message) ||
      (Array.isArray(detail) && detail[0]?.msg) ||
      (typeof detail === "string" && detail) ||
      `Request failed (${res.status})`;
    const code = (typeof detail === "object" && detail?.code) || "error";
    if (res.status === 401 && typeof window !== "undefined" && path !== "/auth/dev-login") {
      tokenStore.clear();
      window.dispatchEvent(new Event("syncslot:signed-out"));
    }
    throw new ApiError(res.status, code, message, data);
  }
  return data as T;
}

export const googleLoginUrl = (next = "/calendar") =>
  `${API_URL}/auth/google/login?next=${encodeURIComponent(next)}`;
