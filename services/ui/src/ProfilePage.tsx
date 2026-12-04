import { type ChangeEvent, type FormEvent, useEffect, useState } from "react";
import { api, ApiError } from "./api";
import type { Compute, Goal, ProfileFields, ProfileOut } from "./types";

const EMPTY: ProfileFields = {
  skills: [],
  hours_per_week: 10,
  weeks_available: 12,
  team_size: 1,
  compute: "laptop",
  goal: "course_project",
  interests: [],
};

const toList = (text: string) =>
  text
    .split(",")
    .map((s) => s.trim())
    .filter(Boolean);

/** Client-side checks mirror the server rules, so mistakes show before a round trip. */
export function validateProfile(p: ProfileFields): string | null {
  if (!(p.hours_per_week > 0 && p.hours_per_week <= 80)) return "Hours per week must be 1-80.";
  if (!(p.weeks_available > 0 && p.weeks_available <= 104)) return "Weeks must be 1-104.";
  if (!(p.team_size >= 1 && p.team_size <= 10)) return "Team size must be 1-10.";
  return null;
}

export function ProfilePage() {
  const [form, setForm] = useState<ProfileFields>(EMPTY);
  const [skillsText, setSkillsText] = useState("");
  const [interestsText, setInterestsText] = useState("");
  const [version, setVersion] = useState<number | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    api<ProfileOut>("/profile")
      .then((out) => {
        const fields: ProfileFields = {
          skills: out.profile.skills,
          hours_per_week: out.profile.hours_per_week,
          weeks_available: out.profile.weeks_available,
          team_size: out.profile.team_size,
          compute: out.profile.compute,
          goal: out.profile.goal,
          interests: out.profile.interests,
        };
        setForm(fields);
        setSkillsText(fields.skills.join(", "));
        setInterestsText(fields.interests.join(", "));
        setVersion(out.version);
      })
      .catch((err) => {
        // 404 just means "no profile yet": show the empty form.
        if (!(err instanceof ApiError && err.status === 404)) setError(String(err.message));
      })
      .finally(() => setLoading(false));
  }, []);

  async function save(event: FormEvent) {
    event.preventDefault();
    setMessage(null);
    const profile = { ...form, skills: toList(skillsText), interests: toList(interestsText) };
    const problem = validateProfile(profile);
    if (problem) {
      setError(problem);
      return;
    }
    setError(null);
    try {
      const out = await api<ProfileOut>("/profile", { method: "PUT", body: profile });
      setVersion(out.version);
      setMessage(`Profile saved (version ${out.version}).`);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not reach the server.");
    }
  }

  const number = (key: "hours_per_week" | "weeks_available" | "team_size") => ({
    type: "number",
    value: Number.isNaN(form[key]) ? "" : form[key],
    onChange: (e: ChangeEvent<HTMLInputElement>) =>
      setForm({ ...form, [key]: e.target.valueAsNumber }),
  });

  if (loading) return <p className="muted">Loading profile...</p>;

  return (
    <section className="page"><span className="eyebrow">Profile</span><div className="panel">
      <h2>Your profile</h2>
      <p className="muted">
        Verdicts are personalised to this: the same idea can be GO for a team with 200 hours
        and NO-GO for a solo student with 20.
        {version !== null && ` Current version: ${version}.`}
      </p>
      <form onSubmit={save} noValidate>
        <label className="field">
          Skills (comma separated)
          <input value={skillsText} onChange={(e) => setSkillsText(e.target.value)} />
        </label>
        <label className="field">
          Interests (comma separated)
          <input value={interestsText} onChange={(e) => setInterestsText(e.target.value)} />
        </label>
        <div className="row" style={{ alignItems: "flex-end" }}>
          <label className="field">
            Hours per week
            <input {...number("hours_per_week")} min={1} max={80} />
          </label>
          <label className="field">
            Weeks available
            <input {...number("weeks_available")} min={1} max={104} />
          </label>
          <label className="field">
            Team size
            <input {...number("team_size")} min={1} max={10} />
          </label>
        </div>
        <div className="row" style={{ alignItems: "flex-end" }}>
          <label className="field">
            Goal
            <select
              value={form.goal}
              onChange={(e) => setForm({ ...form, goal: e.target.value as Goal })}
            >
              <option value="course_project">Course project</option>
              <option value="portfolio">Portfolio</option>
              <option value="startup">Startup</option>
            </select>
          </label>
          <label className="field">
            Compute
            <select
              value={form.compute}
              onChange={(e) => setForm({ ...form, compute: e.target.value as Compute })}
            >
              <option value="laptop">Laptop only</option>
              <option value="free_gpu">Free GPU (Colab/Kaggle)</option>
              <option value="paid">Paid compute</option>
            </select>
          </label>
        </div>
        {error && (
          <p role="alert" className="alert">
            {error}
          </p>
        )}
        {message && (
          <p role="status" className="ok">
            {message}
          </p>
        )}
        <button className="btn" type="submit">Save profile</button>
      </form>
    </div></section>
  );
}
