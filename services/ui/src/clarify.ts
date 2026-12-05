// U5: turn the answers to clarifying questions into sentences added to the idea text.
import type { ClarifyQuestion } from "./types";

/** answers: question id -> the chosen choice's label, or the free text. */
export function withAnswers(
  text: string,
  questions: ClarifyQuestion[],
  answers: Record<string, string>,
): string {
  const added: string[] = [];
  for (const q of questions) {
    const answer = (answers[q.id] ?? "").trim();
    if (!answer) continue;
    if (q.choices.length === 0) {
      added.push(q.prefix + answer.replace(/[.\s]+$/, "") + ".");
    } else {
      const adds = q.choices.find((c) => c.label === answer)?.adds ?? "";
      if (adds) added.push(adds);
    }
  }
  return added.length ? `${text.trim()}\n${added.join(" ")}` : text.trim();
}
