// My ideas (U9): every idea, its versions and their verdicts; add a new version.
import { type FormEvent, useCallback, useEffect, useState } from "react";
import { api, ApiError } from "./api";
import { VerdictBadge } from "./components";
import { navigate } from "./route";
import type { Idea, IdeaVersion } from "./types";

export function IdeasPage() {
  const [ideas, setIdeas] = useState<Idea[] | null>(null);
  const [open, setOpen] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(() => {
    api<Idea[]>("/ideas")
      .then(setIdeas)
      .catch((err) => setError(err instanceof ApiError ? err.message : "Could not reach the server."));
  }, []);
  useEffect(load, [load]);

  return (
    <section className="page">
      <div className="row between">
        <div className="stack tight">
          <span className="eyebrow">My ideas</span>
          <h1>History</h1>
        </div>
        <button className="btn" onClick={() => navigate("validate")}>
          New idea
        </button>
      </div>
      {error && (
        <p role="alert" className="alert">
          {error}
        </p>
      )}
      {ideas === null && !error && <p className="muted">Loading...</p>}
      {ideas?.length === 0 && <p className="empty">No ideas yet. Validate one or run Discover.</p>}
      <div className="cards">
        {ideas?.map((idea) => (
          <div className="panel" key={idea.id}>
            <div className="row between">
              <div className="stack tight grow">
                <h3>{idea.title}</h3>
                <span className="mono small muted">
                  {idea.id} · {idea.source} · version {idea.latest_version} ·{" "}
                  {new Date(idea.created_at).toLocaleDateString()}
                </span>
              </div>
              <button
                className="btn small ghost"
                aria-expanded={open === idea.id}
                onClick={() => setOpen(open === idea.id ? null : idea.id)}
              >
                {open === idea.id ? "Hide versions" : "Versions"}
              </button>
            </div>
            {open === idea.id && <Versions idea={idea} onChanged={load} />}
          </div>
        ))}
      </div>
    </section>
  );
}

function Versions({ idea, onChanged }: Readonly<{ idea: Idea; onChanged: () => void }>) {
  const [versions, setVersions] = useState<IdeaVersion[] | null>(null);
  const [text, setText] = useState("");
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(() => {
    api<IdeaVersion[]>(`/ideas/${idea.id}/versions`)
      .then(setVersions)
      .catch((err) => setError(err instanceof ApiError ? err.message : "Could not reach the server."));
  }, [idea.id]);
  useEffect(load, [load]);

  async function add(e: FormEvent) {
    e.preventDefault();
    if (text.trim().length < 10) {
      setError("Describe the new version in 10+ characters.");
      return;
    }
    setError(null);
    try {
      await api(`/ideas/${idea.id}/versions`, { method: "POST", body: { text: text.trim() } });
      setText("");
      load();
      onChanged();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not reach the server.");
    }
  }

  async function validate(version: number) {
    try {
      const out = await api<{ run_id: string }>("/runs/validate", {
        method: "POST",
        body: { idea_id: idea.id, version, use_cache: true },
      });
      navigate("validate", { run: out.run_id, idea: idea.id });
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not reach the server.");
    }
  }

  return (
    <div className="stack">
      <div className="scroll-x">
        <table className="table">
          <thead>
            <tr>
              <th>Version</th>
              <th>Text</th>
              <th>Verdict</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {versions?.map((v) => (
              <tr key={v.version}>
                <td className="mono">v{v.version}</td>
                <td className="small">{v.text}</td>
                <td>
                  <VerdictBadge verdict={v.verdict} score={v.score} />
                </td>
                <td>
                  {v.verdict ? (
                    <button
                      className="btn small ghost"
                      onClick={() => navigate("validate", { idea: idea.id, v: String(v.version) })}
                    >
                      Open
                    </button>
                  ) : (
                    <button className="btn small" onClick={() => validate(v.version)}>
                      Validate
                    </button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <form className="stack tight" onSubmit={add} noValidate>
        <label className="field">
          <span>New version</span>
          <textarea value={text} onChange={(e) => setText(e.target.value)} />
        </label>
        {error && (
          <p role="alert" className="alert">
            {error}
          </p>
        )}
        <div>
          <button className="btn small" type="submit">
            Save version {idea.latest_version + 1}
          </button>
        </div>
      </form>
    </div>
  );
}
