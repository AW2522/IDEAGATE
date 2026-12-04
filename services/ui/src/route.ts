// Hash routing: #/validate?run=... keeps pages linkable without a router dependency.
import { useEffect, useState } from "react";
import { IDEA_ID, RUN_ID } from "./api";

export const PAGES = ["validate", "discover", "ideas", "compare", "profile"] as const;
export type Page = (typeof PAGES)[number];

export interface Route {
  page: Page;
  params: URLSearchParams;
}

const VALID: Record<string, RegExp> = { run: RUN_ID, idea: IDEA_ID, v: /^\d{1,4}$/ };

/** Only known parameters with the exact id formats survive: they end up in request paths. */
export function parseRoute(hash: string): Route {
  const [path, query = ""] = hash.replace(/^#\/?/, "").split("?");
  const page = (PAGES as readonly string[]).includes(path) ? (path as Page) : "validate";
  const params = new URLSearchParams();
  for (const [key, value] of new URLSearchParams(query)) {
    if (VALID[key]?.test(value)) params.set(key, value);
  }
  return { page, params };
}

export function navigate(page: Page, params: Record<string, string> = {}): void {
  const query = new URLSearchParams(params).toString();
  const suffix = query ? "?" + query : "";
  window.location.hash = `/${page}${suffix}`;
}

export function useRoute(): Route {
  const [hash, setHash] = useState(window.location.hash);
  useEffect(() => {
    const onChange = () => setHash(window.location.hash);
    window.addEventListener("hashchange", onChange);
    return () => window.removeEventListener("hashchange", onChange);
  }, []);
  return parseRoute(hash);
}
