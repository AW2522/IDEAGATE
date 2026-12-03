import { type FormEvent, useCallback, useEffect, useState } from "react";
import { api, ApiError } from "./api";
import type { Idea } from "./types";

export function IdeasPage() {
  const [ideas, setIdeas] = useState<Idea[]>([]);
  const [title, setTitle] = useState("");
  const [text, setText] = useState("");
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(() => {
    api<Idea[]>("/ideas")
      .then(setIdeas)
      .catch((err) => setError(String(err.message)));
  }, []);

  useEffect(load, [load]);

  async function create(event: FormEvent) {
    event.preventDefault();
    if (title.trim().length < 3 || text.trim().length < 10) {
      setError("Give the idea a title (3+ characters) and a description (10+ characters).");
      return;
    }
    setError(null);
    try {
      await api("/ideas", { method: "POST", body: { title: title.trim(), text: text.trim() } });
      setTitle("");
      setText("");
      load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not reach the server.");
    }
  }

  return (
    <section className="card">
      <h2>Your ideas</h2>
      <form onSubmit={create} noValidate>
        <label>
          Title
          <input value={title} onChange={(e) => setTitle(e.target.value)} maxLength={200} />
        </label>
        <label>
          Describe the idea
          <textarea value={text} onChange={(e) => setText(e.target.value)} rows={4} />
        </label>
        {error && (
          <p role="alert" className="error">
            {error}
          </p>
        )}
        <button type="submit">Save idea</button>
      </form>

      {ideas.length === 0 ? (
        <p className="muted">No ideas yet. Validation and Discover arrive in the next modules.</p>
      ) : (
        <ul className="ideas">
          {ideas.map((idea) => (
            <li key={idea.id}>
              <strong>{idea.title}</strong>
              <span className="muted">
                {" "}
                · version {idea.latest_version} · {new Date(idea.created_at).toLocaleDateString()}
              </span>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
