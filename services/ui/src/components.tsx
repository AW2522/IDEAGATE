// Small building blocks shared by the pages.
import type { LiveStep } from "./useRun";
import type { RunSnapshot, RunState, VerdictLabel } from "./types";

export const VERDICT_TEXT: Record<VerdictLabel, string> = {
  GO: "GO",
  PIVOT: "PIVOT",
  "NO-GO": "NO-GO",
  INSUFFICIENT_EVIDENCE: "Insufficient evidence",
};

export function Stamp({ verdict, score }: Readonly<{ verdict: VerdictLabel; score: number }>) {
  const long = verdict === "INSUFFICIENT_EVIDENCE";
  return (
    <div
      className={`stamp v-${verdict}${long ? " long" : ""}`}
      role="img"
      aria-label={`Verdict ${VERDICT_TEXT[verdict]}, score ${score.toFixed(1)} of 100`}
    >
      <span className="eyebrow" style={{ color: "inherit", letterSpacing: 3 }}>
        Verdict
      </span>
      <span className="label">{VERDICT_TEXT[verdict]}</span>
      <span className="num">{score.toFixed(1)} / 100</span>
    </div>
  );
}

export function VerdictBadge({ verdict, score }: Readonly<{ verdict?: VerdictLabel | null; score?: number | null }>) {
  if (!verdict) return <span className="badge muted">not validated</span>;
  return (
    <span className={`badge v-${verdict}`}>
      {VERDICT_TEXT[verdict]}
      {score != null && ` · ${score.toFixed(1)}`}
    </span>
  );
}

export function Bar({ value, max = 5, accent }: Readonly<{ value: number; max?: number; accent?: boolean }>) {
  const pct = Math.max(0, Math.min(100, (value / max) * 100));
  return (
    <div className={accent ? "bar b" : "bar"} aria-hidden="true">
      <span style={{ width: `${pct}%` }} />
    </div>
  );
}

const STEPS: Record<string, RunState[]> = {
  validate: ["checking_cache", "retrieving", "scoring", "critiquing", "deciding"],
  discover: ["scouting", "analysing", "generating", "validating"],
  whatif: ["deciding"],
  challenge: ["critiquing", "deciding"],
};

const STEP_NAMES: Partial<Record<RunState, string>> = {
  checking_cache: "cache",
  retrieving: "evidence",
  scoring: "scorers",
  critiquing: "critic",
  deciding: "verdict",
  scouting: "scouts",
  analysing: "gaps",
  generating: "debate",
  validating: "validate",
};

function stepClass(done: boolean, now: boolean): string {
  if (done) return "done";
  return now ? "now" : "";
}

function dotClass(s: LiveStep): string {
  if (s.error) return "dot err";
  return s.kind === "decision" ? "dot decision" : "dot";
}

/** Live progress of a run: steps, spend against budget, the agent trace and the approval prompt (U3, U4). */
export function RunPanel({
  run,
  steps,
  onDecide,
}: Readonly<{
  run: RunSnapshot | null;
  steps: LiveStep[];
  onDecide: (approve: boolean) => void;
}>) {
  if (!run) {
    return (
      <div className="panel" aria-live="polite">
        <span className="row small">
          <span className="spinner" aria-hidden="true" /> Starting the run...
        </span>
      </div>
    );
  }
  const order = STEPS[run.workflow] ?? [];
  const current = run.state === "needs_approval" ? run.paused_step : run.state;
  const at = current ? order.indexOf(current) : -1;
  const finished = run.state === "done";
  const { used, limits } = run.budget;
  const agents = steps.filter((s) => s.agent !== "orchestrator" || s.kind !== "decision").slice(-14);
  return (
    <section className="panel" aria-label="Live progress">
      <div className="row between">
        <span className="eyebrow">
          {run.workflow} · {run.run_id}
        </span>
        <span className="row small mono" style={{ gap: 12 }}>
          {!finished && run.state !== "failed" && run.state !== "cancelled" && (
            <span className="spinner" aria-hidden="true" />
          )}
          <span aria-live="polite">{run.state.replace("_", " ")}</span>
        </span>
      </div>
      <div className="steps" aria-label="Steps">
        {order.map((s, i) => (
          <span key={s} className={stepClass(finished || i < at, i === at)}>
            {STEP_NAMES[s] ?? s}
          </span>
        ))}
      </div>
      <div className="stack tight">
        <div className="row between small mono">
          <span>
            tokens {used.tokens.toLocaleString()} / {limits.tokens.toLocaleString()}
          </span>
          <span>
            ${used.cost_usd.toFixed(4)} · {used.steps} steps
          </span>
        </div>
        <div className="meter" aria-hidden="true">
          <span style={{ width: `${Math.min(100, (used.tokens / Math.max(1, limits.tokens)) * 100)}%` }} />
        </div>
      </div>
      {run.state === "needs_approval" && (
        <div className="approval" role="alert">
          <strong>This run needs more budget to continue.</strong>
          <span className="small">{run.pause_reason}. The run waits for your decision.</span>
          <div className="row">
            <button className="btn amber" onClick={() => onDecide(true)}>
              Approve and continue
            </button>
            <button className="btn ghost" onClick={() => onDecide(false)}>
              Decline
            </button>
          </div>
        </div>
      )}
      {run.error && <p className="alert">{run.error}</p>}
      <div className="stack tight">
        <span className="eyebrow">Agents at work</span>
        <ol className="trace" aria-label="Agent trace">
          {agents.length === 0 && <li className="muted">Waiting for the first step...</li>}
          {agents.map((s) => (
            <li key={s.step_id}>
              <span className={dotClass(s)} />
              <span style={{ minWidth: 0 }}>
                <span className="mono">{s.tool ?? s.agent}</span>{" "}
                <span className="muted">{s.error ?? s.output}</span>
              </span>
              <span className="mono muted">{s.tokens ? `${s.tokens} tok` : ""}</span>
            </li>
          ))}
        </ol>
      </div>
    </section>
  );
}
