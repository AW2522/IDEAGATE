// The only place the UI talks to the backend. Everything goes to the gateway under /api.

const BASE = "/api";
const TOKEN_KEY = "ideagate.token";

export class ApiError extends Error {
  constructor(
    public readonly status: number,
    message: string,
  ) {
    super(message);
  }
}

// sessionStorage: the login ends when the tab closes (less exposure than localStorage).
export function getToken(): string | null {
  return sessionStorage.getItem(TOKEN_KEY);
}

export function setToken(token: string | null): void {
  if (token) sessionStorage.setItem(TOKEN_KEY, token);
  else sessionStorage.removeItem(TOKEN_KEY);
}

/** Turn FastAPI error bodies into one readable sentence. */
export function errorMessage(body: unknown, status: number): string {
  if (body && typeof body === "object" && "detail" in body) {
    const detail = (body as { detail: unknown }).detail;
    if (typeof detail === "string") return detail;
    if (Array.isArray(detail)) {
      return detail
        .map((d: { loc?: unknown[]; msg?: string }) => {
          const field = d.loc?.filter((p) => p !== "body").join(".");
          return field ? `${field}: ${d.msg}` : (d.msg ?? "invalid value");
        })
        .join("; ");
    }
  }
  if (status === 429) return "Too many requests. Please wait a minute.";
  if (status >= 500) return "The service is unavailable. Please try again.";
  return `Request failed (${status})`;
}

export async function api<T>(
  path: string,
  options: { method?: string; body?: unknown } = {},
): Promise<T> {
  const headers: Record<string, string> = { "Content-Type": "application/json" };
  const token = getToken();
  if (token) headers.Authorization = `Bearer ${token}`;

  const resp = await fetch(BASE + path, {
    method: options.method ?? "GET",
    headers,
    body: options.body === undefined ? undefined : JSON.stringify(options.body),
  });
  const data: unknown = resp.status === 204 ? null : await resp.json().catch(() => null);

  if (!resp.ok) {
    if (resp.status === 401 && token) setToken(null); // expired session
    throw new ApiError(resp.status, errorMessage(data, resp.status));
  }
  return data as T;
}

/** Ids that reach a request path must have the server's exact format (they can come from the URL). */
export const RUN_ID = /^run_[a-f0-9]{12}$/;
export const IDEA_ID = /^idea_[a-f0-9]{12}$/;

export function checkedRunId(id: string): string {
  if (!RUN_ID.test(id)) throw new ApiError(400, "invalid run id");
  return id;
}

export interface StreamEvent {
  type: string;
  data: Record<string, unknown>;
}

/**
 * Live run events (Server-Sent Events) from GET /api/runs/{id}/events.
 * EventSource cannot send the Authorization header, so this reads the stream with fetch.
 * Resolves when the stream ends; rejects if it cannot be opened.
 */
export async function streamEvents(
  runId: string,
  onEvent: (event: StreamEvent) => void,
  signal: AbortSignal,
): Promise<void> {
  const token = getToken();
  const resp = await fetch(`${BASE}/runs/${checkedRunId(runId)}/events`, {
    headers: token ? { Authorization: `Bearer ${token}` } : {},
    signal,
  });
  if (!resp.ok || !resp.body) throw new ApiError(resp.status, "live updates unavailable");
  const reader = resp.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const blocks = buffer.split("\n\n");
    buffer = blocks.pop() ?? ""; // the last piece may be incomplete
    for (const block of blocks) {
      const event = parseEvent(block);
      if (event) onEvent(event);
    }
  }
}

/** One SSE block ("event: x" + "data: {...}") as an event; null for keep-alives and bad JSON. */
export function parseEvent(block: string): StreamEvent | null {
  let type = "message";
  let data = "";
  for (const line of block.split("\n")) {
    if (line.startsWith("event:")) type = line.slice(6).trim();
    else if (line.startsWith("data:")) data += line.slice(5).trim();
  }
  if (!data) return null;
  try {
    return { type, data: JSON.parse(data) as Record<string, unknown> };
  } catch {
    return null; // a malformed event is skipped, the stream goes on
  }
}
