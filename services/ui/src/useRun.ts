import { useCallback, useEffect, useRef, useState } from "react";
import { api, checkedRunId, streamEvents } from "./api";
import { type RunSnapshot, TERMINAL, type TraceStep } from "./types";

export interface LiveStep {
  step_id: number;
  agent: string;
  kind: string;
  tool: string | null;
  output: string;
  tokens: number;
  cost_usd: number;
  error: string | null;
}

/** Follows one run: live events while it runs, then the final snapshot and trace.
 * If the live stream cannot be opened (proxy, network), it polls the snapshot instead. */
export function useRun(runId: string | null) {
  const [run, setRun] = useState<RunSnapshot | null>(null);
  const [steps, setSteps] = useState<LiveStep[]>([]);
  const [error, setError] = useState<string | null>(null);
  const alive = useRef(true);

  const refresh = useCallback(async (id: string) => {
    const snap = await api<RunSnapshot>(`/runs/${id}`);
    if (alive.current) setRun(snap);
    return snap;
  }, []);

  useEffect(() => {
    alive.current = true;
    setRun(null);
    setSteps([]);
    setError(null);
    if (!runId) return;
    const abort = new AbortController();

    const text = (v: unknown) => (typeof v === "string" ? v : "");
    const onStep = (s: Record<string, unknown>) =>
      setSteps((old) =>
        old.some((x) => x.step_id === s.step_id)
          ? old
          : [
              ...old,
              {
                step_id: Number(s.step_id),
                agent: text(s.agent),
                kind: text(s.kind),
                tool: (s.tool as string | null) ?? null,
                output: text(s.output),
                tokens: Number(s.tokens ?? 0),
                cost_usd: Number(s.cost_usd ?? 0),
                error: (s.error as string | null) ?? null,
              },
            ],
      );

    async function poll(id: string): Promise<void> {
      const snap = await refresh(id);
      if (!alive.current || TERMINAL.includes(snap.state)) return;
      await new Promise((r) => setTimeout(r, 1500));
      return poll(id);
    }

    async function follow(id: string) {
      try {
        await refresh(id);
        await streamEvents(
          id,
          (e) => {
            if (e.type === "step") onStep(e.data);
            else if (e.type === "state") setRun(e.data as unknown as RunSnapshot);
          },
          abort.signal,
        );
        const snap = await refresh(id);
        if (!TERMINAL.includes(snap.state)) await poll(id);
      } catch (err) {
        if (abort.signal.aborted) return;
        try {
          await poll(id); // no live stream: fall back to polling
        } catch (error_) {
          setError(error_ instanceof Error ? error_.message : String(err));
        }
      }
      // The stored trace is the complete record (the live list may have started late).
      try {
        const trace = await api<{ steps: TraceStep[] }>(`/runs/${id}/trace`);
        if (alive.current && trace.steps.length) {
          setSteps(
            trace.steps.map((s) => ({
              step_id: s.step_id,
              agent: s.agent,
              kind: s.kind,
              tool: s.tool,
              output: s.output,
              tokens: (s.tokens_in ?? 0) + (s.tokens_out ?? 0),
              cost_usd: s.cost_usd,
              error: s.error,
            })),
          );
        }
      } catch {
        // the live steps stay
      }
    }

    void follow(checkedRunId(runId));
    return () => {
      alive.current = false;
      abort.abort();
    };
  }, [runId, refresh]);

  const decide = useCallback(
    async (approve: boolean) => {
      if (!runId) return;
      await api(`/runs/${checkedRunId(runId)}/approval`, { method: "POST", body: { approve } });
      await refresh(runId);
    },
    [runId, refresh],
  );

  return { run, steps, error, decide };
}
