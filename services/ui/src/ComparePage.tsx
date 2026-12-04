// Compare (U9): two validated ideas side by side across the six dimensions.
import { useEffect, useState } from "react";
import { api } from "./api";
import { Bar, VerdictBadge } from "./components";
import { DIMENSION_NAMES, DIMENSIONS, type Idea, type IdeaVersion, type Verdict } from "./types";

interface Choice {
  key: string;
  label: string;
  ideaId: string;
  version: number;
}

export function ComparePage() {
  const [choices, setChoices] = useState<Choice[] | null>(null);
  const [left, setLeft] = useState("");
  const [right, setRight] = useState("");

  useEffect(() => {
    loadChoices()
      .then((all) => {
        setChoices(all);
        setLeft(all[0]?.key ?? "");
        setRight(all[1]?.key ?? "");
      })
      .catch(() => setChoices([]));
  }, []);

  const a = useVerdict(choices?.find((c) => c.key === left));
  const b = useVerdict(choices?.find((c) => c.key === right));

  return (
    <section className="page">
      <div className="stack tight">
        <span className="eyebrow">Compare</span>
        <h1>Two ideas, side by side</h1>
      </div>
      {choices === null && <p className="muted">Loading...</p>}
      {choices !== null && choices.length < 2 && (
        <p className="empty">Validate at least two ideas (or versions) to compare them.</p>
      )}
      {choices !== null && choices.length >= 2 && (
        <>
          <div className="row">
            {[
              ["First idea", left, setLeft],
              ["Second idea", right, setRight],
            ].map(([label, value, set]) => (
              <label className="field grow" key={label as string}>
                {label as string}
                <select value={value as string} onChange={(e) => (set as (v: string) => void)(e.target.value)}>
                  {choices.map((c) => (
                    <option key={c.key} value={c.key}>
                      {c.label}
                    </option>
                  ))}
                </select>
              </label>
            ))}
          </div>
          {a && b && (
            <div className="scroll-x panel">
              <table className="table" aria-label="Comparison">
                <thead>
                  <tr>
                    <th>Dimension</th>
                    <th>{choices.find((c) => c.key === left)?.label}</th>
                    <th>{choices.find((c) => c.key === right)?.label}</th>
                  </tr>
                </thead>
                <tbody>
                  <tr>
                    <td>Verdict</td>
                    <td><VerdictBadge verdict={a.verdict} score={a.score} /></td>
                    <td><VerdictBadge verdict={b.verdict} score={b.score} /></td>
                  </tr>
                  {DIMENSIONS.map((d) => {
                    const sa = a.scores.find((s) => s.dimension === d);
                    const sb = b.scores.find((s) => s.dimension === d);
                    return (
                      <tr key={d}>
                        <td>{DIMENSION_NAMES[d]}</td>
                        {[
                          { side: "left", s: sa },
                          { side: "right", s: sb },
                        ].map(({ side, s }) => (
                          <td key={side}>
                            <div className="stack tight">
                              <span className="mono">{s && !s.abstained ? s.score.toFixed(1) : "—"}</span>
                              <Bar value={s && !s.abstained ? s.score : 0} />
                            </div>
                          </td>
                        ))}
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </>
      )}
    </section>
  );
}

/** Every validated version of every idea, as a choice for the two pickers. */
async function loadChoices(): Promise<Choice[]> {
  const ideas = await api<Idea[]>("/ideas");
  const lists = await Promise.all(ideas.map(versionChoices));
  return lists.flat();
}

async function versionChoices(idea: Idea): Promise<Choice[]> {
  const versions = await api<IdeaVersion[]>(`/ideas/${idea.id}/versions`);
  return versions
    .filter((v) => v.verdict)
    .map((v) => ({
      key: `${idea.id}:${v.version}`,
      label: `${idea.title} · v${v.version}`,
      ideaId: idea.id,
      version: v.version,
    }));
}

function useVerdict(choice: Choice | undefined): Verdict | null {
  const [verdict, setVerdict] = useState<Verdict | null>(null);
  useEffect(() => {
    setVerdict(null);
    if (!choice) return;
    api<Verdict>(`/ideas/${choice.ideaId}/versions/${choice.version}/verdict`)
      .then(setVerdict)
      .catch(() => setVerdict(null));
  }, [choice?.ideaId, choice?.version]);
  return verdict;
}
