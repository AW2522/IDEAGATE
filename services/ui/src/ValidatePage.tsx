// Validate (U1, U3-U8, U10): pick or write an idea, watch the agents, read the verdict.
import { type FormEvent, useCallback, useEffect, useState } from "react";
import { api, ApiError } from "./api";
import { RunPanel } from "./components";
import { navigate, type Route } from "./route";
import type { Idea, Verdict } from "./types";
import { useRun } from "./useRun";
import { VerdictView } from "./VerdictView";

const NEW = "__new__";

export function ValidatePage({ route }: Readonly<{ route: Route }>) {
  const runParam = route.params.get("run");
  const ideaParam = route.params.get("idea");
  const versionParam = Number(route.params.get("v") ?? "0");

  const [ideas, setIdeas] = useState<Idea[]>([]);
  const [pick, setPick] = useState<string>(ideaParam ?? NEW);
  const [title, setTitle] = useState("");
  const [text, setText] = useState("");
  const [useCache, setUseCache] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [saved, setSaved] = useState<Verdict | null>(null);
  const [shown, setShown] = useState<{ verdict: Verdict; runId: string } | null>(null);

  const { run, steps, error: runError, decide } = useRun(runParam);

  useEffect(() => {
    api<Idea[]>("/ideas")
      .then((list) => {
        setIdeas(list);
        if (!ideaParam && list.length > 0) setPick(list[0].id);
      })
      .catch(() => setIdeas([]));
  }, [ideaParam]);

  // A saved verdict opened from history: no live run behind it.
  useEffect(() => {
    setSaved(null);
    if (runParam || !ideaParam || !versionParam) return;
    api<Verdict>(`/ideas/${ideaParam}/versions/${versionParam}/verdict`)
      .then(setSaved)
      .catch((err) => setError(err instanceof ApiError ? err.message : "Could not load the verdict."));
  }, [runParam, ideaParam, versionParam]);

  useEffect(() => setShown(null), [runParam]);

  const start = useCallback(
    async (e: FormEvent) => {
      e.preventDefault();
      setError(null);
      let ideaId = pick;
      let version = ideas.find((i) => i.id === pick)?.latest_version ?? 1;
      if (pick === NEW) {
        if (title.trim().length < 3 || text.trim().length < 10) {
          setError("Give the idea a title (3+ characters) and a description (10+ characters).");
          return;
        }
      }
      setBusy(true);
      try {
        if (pick === NEW) {
          const idea = await api<Idea>("/ideas", {
            method: "POST",
            body: { title: title.trim(), text: text.trim() },
          });
          ideaId = idea.id;
          version = idea.latest_version;
        }
        const out = await api<{ run_id: string }>("/runs/validate", {
          method: "POST",
          body: { idea_id: ideaId, version, use_cache: useCache },
        });
        navigate("validate", { run: out.run_id, idea: ideaId });
      } catch (err) {
        setError(err instanceof ApiError ? err.message : "Could not reach the server.");
      } finally {
        setBusy(false);
      }
    },
    [pick, ideas, title, text, useCache],
  );

  const ideaId = run?.result?.verdict?.idea_id ?? ideaParam;
  const ideaTitle = ideas.find((i) => i.id === ideaId)?.title ?? ideaId ?? "Idea";
  const result = run?.result;
  const live = shown ?? (result?.verdict ? { verdict: result.verdict, runId: run!.run_id } : null);
  const canFollowUp = Boolean(live) && !(shown === null && result?.cached);

  return (
    <section className="page">
      <div className="stack tight">
        <span className="eyebrow">Validate</span>
        <h1>Check an idea before you build it</h1>
      </div>

      {!runParam && !saved && (
        <form className="panel" onSubmit={start} noValidate aria-label="Start a validation">
          <label className="field">
            <span>Idea</span>
            <select value={pick} onChange={(e) => setPick(e.target.value)}>
              {ideas.map((i) => (
                <option key={i.id} value={i.id}>
                  {i.title} (version {i.latest_version})
                </option>
              ))}
              <option value={NEW}>+ A new idea…</option>
            </select>
          </label>
          {pick === NEW && (
            <>
              <label className="field">
                <span>Title</span>
                <input value={title} onChange={(e) => setTitle(e.target.value)} maxLength={200} />
              </label>
              <label className="field">
                <span>Describe the idea</span>
                <textarea value={text} onChange={(e) => setText(e.target.value)} />
              </label>
            </>
          )}
          <label className="row small" style={{ gap: 8 }}>
            <input type="checkbox" checked={useCache} onChange={(e) => setUseCache(e.target.checked)} />
            <span>Reuse a cached verdict if nothing changed</span>
          </label>
          {error && (
            <p role="alert" className="alert">
              {error}
            </p>
          )}
          <div className="row">
            <button className="btn" type="submit" disabled={busy}>
              {busy ? "Starting..." : "Validate"}
            </button>
            <span className="small muted">About a minute: six scorers, the critic and the verdict engine.</span>
          </div>
        </form>
      )}

      {runParam && (!result?.verdict || run?.state !== "done") && (
        <RunPanel run={run} steps={steps} onDecide={decide} />
      )}
      {runError && <p className="alert">{runError}</p>}
      {runParam && run?.state === "done" && !result?.verdict && (
        <p className="alert">The run finished without a verdict.</p>
      )}

      {live && (
        <>
          {result?.cached && !shown && (
            <p className="ok small">
              Served from the cache: the idea, profile, rubrics and weights are unchanged. Untick
              "reuse" and validate again to use what-if or challenge.
            </p>
          )}
          <VerdictView
            title={ideaTitle}
            verdict={live.verdict}
            evidence={shown ? [] : (result?.evidence ?? [])}
            runId={canFollowUp ? run?.run_id : undefined}
            onNewVerdict={(verdict, runId) => setShown({ verdict, runId })}
          />
        </>
      )}
      {!runParam && saved && (
        <>
          {error && <p className="alert">{error}</p>}
          <VerdictView title={ideaTitle} verdict={saved} />
          <div className="row">
            <button className="btn ghost" onClick={() => navigate("validate")}>
              Validate another idea
            </button>
          </div>
        </>
      )}
      {runParam && run?.state === "done" && (
        <div className="row">
          <button className="btn ghost" onClick={() => navigate("validate")}>
            Validate another idea
          </button>
        </div>
      )}
    </section>
  );
}
