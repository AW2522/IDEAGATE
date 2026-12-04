// The verdict card (U6) with one tab per module, a dimension filter, what-if (U7),
// challenge (U8) and the "what was missing" explanation (U10).
import { type FormEvent, useEffect, useMemo, useState } from "react";
import { api, ApiError } from "./api";
import { Bar, Stamp, VERDICT_TEXT } from "./components";
import { useRun } from "./useRun";
import {
  DIMENSION_NAMES,
  DIMENSIONS,
  type Dimension,
  type DimensionScore,
  type EvidenceItem,
  type TraceStep,
  type Verdict,
} from "./types";

const TABS = [
  { id: "overview", label: "Overview · M11" },
  { id: "evidence", label: "Evidence · M6" },
  { id: "scores", label: "Scores · M9" },
  { id: "critic", label: "Critic · M12" },
  { id: "trace", label: "Trace · M13" },
] as const;
type TabId = (typeof TABS)[number]["id"];

const GATE_NAMES = {
  evidence: "Evidence gate",
  feasibility: "Feasibility gate",
  risk: "Risk gate",
  duplicate: "Duplicate gate",
} as const;

interface Props {
  title: string;
  verdict: Verdict;
  evidence?: EvidenceItem[];
  /** The Validate run behind the verdict; what-if and challenge re-run from it. */
  runId?: string;
  onNewVerdict?: (verdict: Verdict, runId: string) => void;
}

export function VerdictView({ title, verdict, evidence = [], runId, onNewVerdict }: Readonly<Props>) {
  const [tab, setTab] = useState<TabId>("scores");
  const [dim, setDim] = useState<Dimension | "all">("all");
  const [trace, setTrace] = useState<TraceStep[] | null>(null);
  const traceRun = verdict.run_id || runId || "";

  useEffect(() => {
    setTrace(null);
    api<{ steps: TraceStep[] }>(`/runs/${traceRun}/trace`)
      .then((t) => setTrace(t.steps))
      .catch(() => setTrace([]));
  }, [traceRun]);

  const quotes = useMemo(() => new Map(evidence.map((e) => [e.evidence_id, e])), [evidence]);
  const shown = verdict.scores.filter((s) => dim === "all" || s.dimension === dim);
  const abstained = verdict.scores.filter((s) => s.abstained);

  return (
    <div className="stack" style={{ gap: 24 }}>
      <div className="row between" style={{ alignItems: "center" }}>
        <div className="stack tight grow" style={{ flexBasis: 420 }}>
          <span className="eyebrow">
            Case {verdict.idea_id} · version {verdict.version} · run {verdict.run_id}
          </span>
          <h1>{title}</h1>
          <span className="small muted">
            Confidence {verdict.confidence.toFixed(2)} · {verdict.stability}
            {verdict.weakest_dimension &&
              ` · weakest: ${DIMENSION_NAMES[verdict.weakest_dimension]}`}
          </span>
        </div>
        <Stamp verdict={verdict.verdict} score={verdict.score} />
      </div>

      <div className="gates" aria-label="Gates">
        {(Object.keys(GATE_NAMES) as (keyof typeof GATE_NAMES)[]).map((g) => (
          <div key={g}>
            <span className="eyebrow">{GATE_NAMES[g]}</span>
            <span className={verdict.gates[g]}>{verdict.gates[g] === "pass" ? "Pass" : "Fail"}</span>
          </div>
        ))}
      </div>

      {(verdict.verdict === "INSUFFICIENT_EVIDENCE" || verdict.gate_reasons.length > 0) && (
        <div className="panel" aria-label="What was missing">
          <span className="eyebrow">
            {verdict.verdict === "INSUFFICIENT_EVIDENCE" ? "What was missing" : "Why the gates decided"}
          </span>
          <ul style={{ margin: 0, paddingLeft: 18 }} className="small">
            {verdict.gate_reasons.map((r) => (
              <li key={r}>{r}</li>
            ))}
            {verdict.verdict === "INSUFFICIENT_EVIDENCE" && verdict.confidence < 0.5 && (
              <li>
                Confidence {verdict.confidence.toFixed(2)} is below 0.5: the system abstains instead of
                guessing.
              </li>
            )}
            {abstained.map((s) => (
              <li key={s.dimension}>
                <strong>{DIMENSION_NAMES[s.dimension]}</strong>: {s.reason || "no evidence to cite"}
              </li>
            ))}
          </ul>
        </div>
      )}

      <div className="layout-2">
        <div className="main">
          <div className="tabs" role="tablist" aria-label="Module results">
            {TABS.map((t) => (
              <button
                key={t.id}
                role="tab"
                aria-selected={tab === t.id}
                onClick={() => setTab(t.id)}
              >
                {t.label}
              </button>
            ))}
          </div>
          <fieldset className="chips">
            <legend className="eyebrow" style={{ float: "left", marginRight: 6 }}>
              Dimension
            </legend>
            {(["all", ...DIMENSIONS] as const).map((d) => (
              <button key={d} aria-pressed={dim === d} onClick={() => setDim(d)}>
                {d === "all" ? "All" : DIMENSION_NAMES[d]}
              </button>
            ))}
          </fieldset>
          <div role="tabpanel" aria-label={TABS.find((t) => t.id === tab)?.label}>
            {tab === "overview" && <Overview verdict={verdict} scores={shown} />}
            {tab === "evidence" && <Evidence scores={shown} quotes={quotes} />}
            {tab === "scores" && <Scores scores={shown} />}
            {tab === "critic" && <Critic trace={trace} />}
            {tab === "trace" && <TraceTab trace={trace} dim={dim} />}
          </div>
        </div>
        <aside className="side">
          {runId && onNewVerdict ? (
            <>
              <WhatIf verdict={verdict} runId={runId} onNewVerdict={onNewVerdict} />
              <ChallengeBox verdict={verdict} runId={runId} onNewVerdict={onNewVerdict} />
            </>
          ) : (
            <div className="panel small">
              <span className="eyebrow">What-if and challenge</span>
              <p className="muted">Validate this version again to try changes or challenge a claim.</p>
            </div>
          )}
          <p className="mono small muted">
            engine {verdict.versions.engine} · rubrics {verdict.versions.rubrics} · weights{" "}
            {verdict.versions.profile_weights}
          </p>
        </aside>
      </div>
    </div>
  );
}

// ---------------------------------------------------------------- tabs

function Overview({ verdict, scores }: Readonly<{ verdict: Verdict; scores: DimensionScore[] }>) {
  const total = Object.values(verdict.weights).reduce((a, b) => a + b, 0) || 1;
  return (
    <div className="stack">
      <p className="small muted">
        The verdict is decided by plain code (M11), not by a model: GO at {verdict.thresholds.T_go}+,
        NO-GO below {verdict.thresholds.T_no}, and any score under {verdict.thresholds.floor} on the
        first five dimensions blocks a GO.
      </p>
      <div>
        {scores.map((s) => {
          const w = verdict.weights[s.dimension] / total;
          return (
            <div className="dim-row" key={s.dimension}>
              <div className="stack tight">
                <strong>{DIMENSION_NAMES[s.dimension]}</strong>
                <span className="mono small muted">weight {(w * 100).toFixed(0)}%</span>
              </div>
              <div className="stack tight">
                <Bar value={s.abstained ? 0 : s.score * w * 20} max={100 * Math.max(...Object.values(verdict.weights)) / total} accent />
                <span className="small muted">
                  contributes {(s.abstained ? 0 : s.score * w * 20).toFixed(1)} points
                  {s.abstained && " (abstained)"}
                </span>
              </div>
              <span className="value">{(s.score * w * 20).toFixed(1)}</span>
            </div>
          );
        })}
      </div>
      {verdict.what_would_make_go.length > 0 && (
        <div className="panel">
          <span className="eyebrow">What would make this GO</span>
          {verdict.what_would_make_go.map((w) => (
            <p key={w.change}>
              {w.change}: new score {w.new_score.toFixed(1)} → <strong>{VERDICT_TEXT[w.new_verdict]}</strong>
            </p>
          ))}
        </div>
      )}
      <p className="small muted">
        Sensitivity: {verdict.sensitivity.flipped} of {verdict.sensitivity.runs} variations changed the
        verdict{verdict.sensitivity.flips.length ? `: ${verdict.sensitivity.flips.slice(0, 3).join("; ")}` : "."}
      </p>
    </div>
  );
}

function Evidence({
  scores,
  quotes,
}: Readonly<{
  scores: DimensionScore[];
  quotes: Map<string, EvidenceItem>;
}>) {
  return (
    <div>
      {quotes.size === 0 && (
        <p className="small muted" style={{ padding: "12px 0" }}>
          Quotes are shown right after a run; this saved verdict keeps the evidence ids.
        </p>
      )}
      {scores.map((s) => (
        <div className="dim-row" key={s.dimension}>
          <strong>{DIMENSION_NAMES[s.dimension]}</strong>
          <div className="stack tight">
            {s.evidence_ids.length === 0 && <span className="small muted">No evidence cited.</span>}
            {s.evidence_ids.map((id) => {
              const e = quotes.get(id);
              return (
                <div key={id} className="stack tight">
                  {e ? (
                    <>
                      <p className="quote">“{e.quote}”</p>
                      <span className="small">
                        <a className="cite" href={e.url} target="_blank" rel="noreferrer noopener">
                          {id}
                        </a>{" "}
                        <span className="muted">{e.source}</span>
                      </span>
                    </>
                  ) : (
                    <span className="cite">{id}</span>
                  )}
                </div>
              );
            })}
          </div>
          <span className="value">{s.evidence_ids.length}</span>
        </div>
      ))}
    </div>
  );
}

function Scores({ scores }: Readonly<{ scores: DimensionScore[] }>) {
  return (
    <div>
      {scores.map((s) => (
        <div className="dim-row" key={s.dimension}>
          <div className="stack tight">
            <strong>{DIMENSION_NAMES[s.dimension]}</strong>
            <span className="mono small muted">conf {s.confidence.toFixed(2)}</span>
          </div>
          <div className="stack tight">
            <Bar value={s.abstained ? 0 : s.score} />
            <span className="mono small muted">
              {s.rubric_version} · {s.model}
              {Object.entries(s.features)
                .filter(([k]) => k !== "feature_score" && k !== "model_score")
                .slice(0, 4)
                .map(([k, v]) => ` · ${k} ${Number.isInteger(v) ? v : v.toFixed(2)}`)}
            </span>
            <span className="small">{s.abstained ? `Abstained: ${s.reason}` : s.reason}</span>
            <span className="row" style={{ gap: 6 }}>
              {s.evidence_ids.map((id) => (
                <span className="cite" key={id}>
                  {id}
                </span>
              ))}
            </span>
          </div>
          <span className="value">{s.abstained ? "—" : s.score.toFixed(1)}</span>
        </div>
      ))}
    </div>
  );
}

function Critic({ trace }: Readonly<{ trace: TraceStep[] | null }>) {
  if (trace === null) return <p className="muted small">Loading the critic's steps...</p>;
  const steps = trace.filter((s) => s.agent === "critic" || s.agent === "guard");
  return (
    <div className="stack tight" style={{ paddingTop: 12 }}>
      <p className="small muted">
        The input rail screened the idea before any agent read it; the critic checks every
        challenge against the evidence it cites (rules first, then the model; unverified claims
        are rejected).
      </p>
      {steps.length === 0 && <p className="empty">No critic steps recorded for this run.</p>}
      {steps.map((s) => (
        <div className="dim-row" key={s.step_id}>
          <strong>{s.agent === "guard" ? "Input rail" : "Critic"}</strong>
          <span className="small">{s.error ?? (s.output || "no objections")}</span>
          <span className="mono small muted">{s.tool ?? ""}</span>
        </div>
      ))}
    </div>
  );
}

function TraceTab({ trace, dim }: Readonly<{ trace: TraceStep[] | null; dim: Dimension | "all" }>) {
  if (trace === null) return <p className="muted small">Loading the trace...</p>;
  const steps = trace.filter((s) => dim === "all" || s.agent === `scorer.${dim}`);
  const tokens = steps.reduce((a, s) => a + (s.tokens_in ?? 0) + (s.tokens_out ?? 0), 0);
  const cost = steps.reduce((a, s) => a + s.cost_usd, 0);
  return (
    <div className="stack tight" style={{ paddingTop: 12 }}>
      <span className="mono small muted">
        {steps.length} steps · {tokens.toLocaleString()} tokens · ${cost.toFixed(4)}
      </span>
      <div className="scroll-x">
        <table className="table">
          <thead>
            <tr>
              <th>#</th>
              <th>Agent</th>
              <th>Kind</th>
              <th>Output</th>
              <th>Tokens</th>
              <th>ms</th>
            </tr>
          </thead>
          <tbody>
            {steps.map((s) => (
              <tr key={s.step_id}>
                <td className="mono">{s.step_id}</td>
                <td className="mono">{s.tool ?? s.agent}</td>
                <td className="mono small">{s.kind}</td>
                <td className="small">{s.error ? <span className="fail">{s.error}</span> : s.output}</td>
                <td className="mono">{(s.tokens_in ?? 0) + (s.tokens_out ?? 0) || ""}</td>
                <td className="mono">{s.latency_ms}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

// ---------------------------------------------------------------- side panels

function useFollowUp(onDone: (verdict: Verdict, runId: string, accepted?: boolean) => void) {
  const [runId, setRunId] = useState<string | null>(null);
  const { run, decide } = useRun(runId);
  useEffect(() => {
    if (run?.state === "done" && run.result?.verdict && runId) {
      onDone(run.result.verdict, runId, run.result.challenge_accepted);
      setRunId(null);
    }
  }, [run, runId, onDone]);
  return { runId, setRunId, run, decide };
}

function WhatIf({
  verdict,
  runId,
  onNewVerdict,
}: Readonly<{
  verdict: Verdict;
  runId: string;
  onNewVerdict: (v: Verdict, runId: string) => void;
}>) {
  const weakest = verdict.weakest_dimension ?? "differentiation";
  const [dim, setDim] = useState<Dimension>(weakest);
  const current = verdict.scores.find((s) => s.dimension === dim)?.score ?? 0;
  const [value, setValue] = useState(Math.min(5, Math.round(current) + 1));
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<Verdict | null>(null);
  const follow = useFollowUp((v) => setResult(v));

  async function submit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setResult(null);
    try {
      const out = await api<{ run_id: string }>(`/runs/${runId}/whatif`, {
        method: "POST",
        body: { score_changes: { [dim]: value } },
      });
      follow.setRunId(out.run_id);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not reach the server.");
    }
  }

  return (
    <form className="panel dark" onSubmit={submit} aria-label="What would make this GO">
      <span className="eyebrow">What would make this GO</span>
      {verdict.what_would_make_go[0] && (
        <p style={{ fontFamily: "var(--serif)", fontSize: 19, lineHeight: 1.3 }}>
          {verdict.what_would_make_go[0].change} → {VERDICT_TEXT[verdict.what_would_make_go[0].new_verdict]}
        </p>
      )}
      <label className="field">
        <span>Dimension</span>
        <select value={dim} onChange={(e) => setDim(e.target.value as Dimension)} style={{ color: "var(--ink)" }}>
          {DIMENSIONS.map((d) => (
            <option key={d} value={d}>
              {DIMENSION_NAMES[d]}
            </option>
          ))}
        </select>
      </label>
      <label className="field">
        <span>New score: {value.toFixed(1)} (now {current.toFixed(1)})</span>
        <input
          type="range"
          min={0}
          max={5}
          step={0.5}
          value={value}
          onChange={(e) => setValue(e.target.valueAsNumber)}
          style={{ padding: 0, background: "transparent", border: 0 }}
        />
      </label>
      <button className="btn" type="submit" disabled={follow.runId !== null}>
        {follow.runId ? "Computing..." : "Compute the new version"}
      </button>
      {error && <p className="alert">{error}</p>}
      {result && (
        <div className="stack tight" aria-live="polite">
          <span>
            Version {result.version}: <strong>{VERDICT_TEXT[result.verdict]}</strong> ·{" "}
            {result.score.toFixed(1)} (was {verdict.score.toFixed(1)})
          </span>
          <button
            type="button"
            className="btn small"
            onClick={() => onNewVerdict(result, follow.run?.run_id ?? runId)}
          >
            Show version {result.version}
          </button>
        </div>
      )}
    </form>
  );
}

function ChallengeBox({
  verdict,
  runId,
  onNewVerdict,
}: Readonly<{
  verdict: Verdict;
  runId: string;
  onNewVerdict: (v: Verdict, runId: string) => void;
}>) {
  const [dim, setDim] = useState<Dimension>("competition");
  const [claim, setClaim] = useState("");
  const [ids, setIds] = useState<string[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [outcome, setOutcome] = useState<{ accepted: boolean; verdict: Verdict } | null>(null);
  const follow = useFollowUp((v, _id, accepted) => setOutcome({ accepted: Boolean(accepted), verdict: v }));
  const cited = verdict.scores.find((s) => s.dimension === dim)?.evidence_ids ?? [];
  const allIds = [...new Set(verdict.scores.flatMap((s) => s.evidence_ids))];

  async function submit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setOutcome(null);
    if (claim.trim().length < 3) {
      setError("Write the claim you want the critic to check.");
      return;
    }
    if (ids.length === 0) {
      setError("Pick at least one evidence id that backs the claim.");
      return;
    }
    try {
      const out = await api<{ run_id: string }>(`/runs/${runId}/challenge`, {
        method: "POST",
        body: { objection: { dimension: dim, claim: claim.trim(), evidence_ids: ids } },
      });
      follow.setRunId(out.run_id);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not reach the server.");
    }
  }

  return (
    <form className="panel" onSubmit={submit} aria-label="Challenge a claim">
      <span className="eyebrow">Challenge a claim</span>
      <span className="small muted">
        The critic checks it against the evidence you cite. Accepted objections lower that score.
      </span>
      <label className="field">
        <span>Dimension</span>
        <select value={dim} onChange={(e) => setDim(e.target.value as Dimension)}>
          {DIMENSIONS.map((d) => (
            <option key={d} value={d}>
              {DIMENSION_NAMES[d]}
            </option>
          ))}
        </select>
      </label>
      <label className="field">
        <span>Claim</span>
        <input value={claim} onChange={(e) => setClaim(e.target.value)} placeholder="Several products already do this…" />
      </label>
      <fieldset className="stack tight" style={{ border: 0, padding: 0, margin: 0 }}>
        <legend className="small" style={{ fontWeight: 500, marginBottom: 6 }}>
          Evidence that backs it
        </legend>
        {(cited.length ? cited : allIds).slice(0, 8).map((id) => (
          <label key={id} className="row small mono" style={{ gap: 8 }}>
            <input
              type="checkbox"
              checked={ids.includes(id)}
              onChange={(e) => setIds(e.target.checked ? [...ids, id] : ids.filter((x) => x !== id))}
            />
            {id}
          </label>
        ))}
      </fieldset>
      <button className="btn ghost" type="submit" disabled={follow.runId !== null}>
        {follow.runId ? "The critic is checking..." : "Send to the critic"}
      </button>
      {error && <p className="alert">{error}</p>}
      {outcome && (
        <div className={outcome.accepted ? "ok" : "alert"} aria-live="polite">
          {outcome.accepted
            ? `Accepted: the score drops. New verdict ${VERDICT_TEXT[outcome.verdict.verdict]} · ${outcome.verdict.score.toFixed(1)}.`
            : "Rejected: the cited evidence does not support the claim. The verdict stays."}
          {outcome.accepted && (
            <div style={{ marginTop: 8 }}>
              <button
                type="button"
                className="btn small"
                onClick={() => onNewVerdict(outcome.verdict, follow.run?.run_id ?? runId)}
              >
                Show the new verdict
              </button>
            </div>
          )}
        </div>
      )}
    </form>
  );
}
