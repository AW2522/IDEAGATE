import { vi } from "vitest";

export interface Call {
  url: string;
  method: string;
  body: unknown;
  auth: string | null;
}

/** Replace fetch with a fake that answers from a route table and records every call. */
export function fakeFetch(routes: Record<string, { status: number; body?: unknown }>) {
  const calls: Call[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init: RequestInit = {}) => {
      const method = init.method ?? "GET";
      const headers = (init.headers ?? {}) as Record<string, string>;
      calls.push({
        url,
        method,
        body: init.body ? JSON.parse(String(init.body)) : undefined,
        auth: headers.Authorization ?? null,
      });
      const route = routes[`${method} ${url}`];
      if (!route) return new Response(JSON.stringify({ detail: "no fake route" }), { status: 500 });
      return new Response(route.body === undefined ? null : JSON.stringify(route.body), {
        status: route.status,
      });
    }),
  );
  return calls;
}
