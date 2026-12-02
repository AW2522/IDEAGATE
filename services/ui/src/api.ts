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
