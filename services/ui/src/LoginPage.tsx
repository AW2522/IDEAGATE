import { type FormEvent, useState } from "react";
import { api, ApiError } from "./api";
import type { TokenOut } from "./types";

interface Props {
  onLoggedIn: (token: string) => void;
}

export function LoginPage({ onLoggedIn }: Props) {
  const [mode, setMode] = useState<"login" | "register">("login");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(event: FormEvent) {
    event.preventDefault();
    setError(null);
    if (password.length < 8) {
      setError("Password must be at least 8 characters.");
      return;
    }
    setBusy(true);
    try {
      const creds = { email, password };
      if (mode === "register") {
        await api("/auth/register", { method: "POST", body: creds });
      }
      const token = await api<TokenOut>("/auth/login", { method: "POST", body: creds });
      onLoggedIn(token.access_token);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not reach the server.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="login">
      <section className="login-hero">
        <span className="brand">IdeaGate</span>
        <div className="stack">
          <span className="eyebrow" style={{ color: "#cfc6b4" }}>
            Idea generator with Go / No-Go
          </span>
          <h1>Find a project that fits you, and check it before you build it.</h1>
          <p>
            Agents gather public evidence, score six dimensions with cited quotes, and a plain-code
            engine stamps the verdict: GO, PIVOT, NO-GO or insufficient evidence.
          </p>
        </div>
        <span className="mono small" style={{ color: "#cfc6b4" }}>
          Evidence first · every score cites its source
        </span>
      </section>
      <section className="login-form">
        <form onSubmit={submit} noValidate className="stack">
          <h2>{mode === "login" ? "Welcome back" : "Create your account"}</h2>
          <label className="field">
            Email
            <input
              type="email"
              autoComplete="email"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              required
            />
          </label>
          <label className="field">
            Password
            <input
              type="password"
              autoComplete={mode === "login" ? "current-password" : "new-password"}
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              required
            />
          </label>
          {error && (
            <p role="alert" className="alert">
              {error}
            </p>
          )}
          <button className="btn" type="submit" disabled={busy}>
            {mode === "login" ? "Log in" : "Create account"}
          </button>
          <button
            type="button"
            className="linkbtn"
            onClick={() => {
              setMode(mode === "login" ? "register" : "login");
              setError(null);
            }}
          >
            {mode === "login" ? "No account yet? Sign up" : "Have an account? Log in"}
          </button>
        </form>
      </section>
    </div>
  );
}
