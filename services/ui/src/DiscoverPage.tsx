// Discover (U2): scouts, niche gaps and the generator debate propose ideas; each is validated and ranked.
import { useState } from "react";
import { api, ApiError } from "./api";
import { RunPanel, VerdictBadge } from "./components";
import { navigate, type Route } from "./route";
import { TERMINAL } from "./types";
import { useRun } from "./useRun";

export function DiscoverPage({ route }: Readonly<{ route: Route }>) {
  const runId = route.params.get("run");
  const { run, steps, error: runError, decide } = useRun(runId);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function start() {
    setError(null);
    setBusy(true);
    try {
      const out = await api<{ run_id: string }>("/runs/discover", { method: "POST", body: {} });
      navigate("discover", { run: out.run_id });
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not reach the server.");
    } finally {
      setBusy(false);
    }
  }

  const ideas = run?.result?.ideas ?? [];
  const running = run !== null && !TERMINAL.includes(run.state);
  let label = runId ? "Discover again" : "Discover ideas";
  if (busy) label = "Starting...";
  return (
    <section className="page">
      <div className="row between">
        <div className="stack tight">
          <span className="eyebrow">Discover</span>
          <h1>Ideas that fit your profile</h1>
          <span className="small muted">
            Scouts read public sources, the analyst finds gaps, three agents debate ideas, and each
            survivor is validated. Takes a few minutes.
          </span>
        </div>
        <button className="btn" onClick={start} disabled={busy || running}>
          {label}
        </button>
      </div>
      {error && (
        <p role="alert" className="alert">
          {error}
        </p>
      )}
      {runError && <p className="alert">{runError}</p>}
      {!runId && <p className="empty">Press "Discover ideas" to start a run.</p>}
      {runId && run?.state !== "done" && <RunPanel run={run} steps={steps} onDecide={decide} />}
      {run?.state === "done" && ideas.length === 0 && (
        <p className="empty">No idea survived the debate this time. Try again later or widen your interests.</p>
      )}
      {ideas.length > 0 && (
        <ol className="cards" aria-label="Ranked ideas" style={{ padding: 0 }}>
          {ideas.map((idea, i) => (
            <li className="card" key={idea.idea_id} style={{ listStyle: "none" }}>
              <div className={`score v-${idea.verdict ?? "INSUFFICIENT_EVIDENCE"}`}>
                <span className="mono small">#{i + 1}</span>
                <b>{idea.score != null ? idea.score.toFixed(0) : "—"}</b>
              </div>
              <div className="stack tight grow">
                <h3>{idea.title}</h3>
                <span className="row small" style={{ gap: 8 }}>
                  <VerdictBadge verdict={idea.verdict} score={idea.score} />
                  {idea.niche && <span className="muted">niche: {idea.niche}</span>}
                </span>
                <span className="row" style={{ gap: 6 }}>
                  {(idea.evidence_ids ?? []).slice(0, 4).map((id) => (
                    <span className="cite" key={id}>
                      {id}
                    </span>
                  ))}
                </span>
              </div>
              {idea.validate_run_id && (
                <button
                  className="btn small ghost"
                  onClick={() => navigate("validate", { run: idea.validate_run_id!, idea: idea.idea_id })}
                >
                  Open verdict
                </button>
              )}
            </li>
          ))}
        </ol>
      )}
    </section>
  );
}
