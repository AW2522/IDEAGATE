import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { parseEvent } from "./api";
import { parseRoute } from "./route";
import { fakeFetch } from "./test-utils";
import { DIMENSIONS, type Verdict } from "./types";
import { VerdictView } from "./VerdictView";

const VERDICT: Verdict = {
  idea_id: "idea_000000000001",
  version: 1,
  run_id: "run_1",
  verdict: "PIVOT",
  stability: "STABLE",
  score: 63.5,
  confidence: 0.8,
  gates: { evidence: "pass", feasibility: "pass", risk: "pass", duplicate: "pass" },
  gate_reasons: [],
  weights: { demand_pain: 25, competition: 15, differentiation: 15, feasibility: 20, risk: 10, learning: 15 },
  thresholds: { T_go: 70, T_no: 50, floor: 2 },
  scores: DIMENSIONS.map((d, i) => ({
    dimension: d,
    score: 2 + i * 0.5,
    confidence: 0.7,
    evidence_ids: [`card_${i}#c1`],
    features: {},
    reason: `reason for ${d}`,
    rubric_version: `${d}@r1`,
    model: "m",
    abstained: false,
  })),
  weakest_dimension: "demand_pain",
  what_would_make_go: [{ change: "competition to 4", new_score: 72, new_verdict: "GO" }],
  sensitivity: { runs: 10, flipped: 0, flips: [] },
  versions: { engine: "e1", rubrics: "r1", profile_weights: "w1" },
};

describe("VerdictView", () => {
  it("shows the stamp and filters scores by dimension and module tab", async () => {
    fakeFetch({ "GET /api/runs/run_1/trace": { status: 200, body: { run: {}, steps: [] } } });
    render(<VerdictView title="Invoice reminders" verdict={VERDICT} />);

    expect(screen.getByRole("img", { name: /Verdict PIVOT, score 63.5/ })).toBeInTheDocument();
    const panel = screen.getByRole("tabpanel");
    expect(within(panel).getByText("reason for risk")).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "Competition" }));
    expect(within(panel).queryByText("reason for risk")).not.toBeInTheDocument();
    expect(within(panel).getByText("reason for competition")).toBeInTheDocument();

    await userEvent.click(screen.getByRole("tab", { name: "Evidence · M6" }));
    expect(screen.getByRole("tab", { name: "Evidence · M6" })).toHaveAttribute("aria-selected", "true");
    expect(screen.getByText("card_1#c1")).toBeInTheDocument();
  });

  it("explains what was missing when the evidence is insufficient (U10)", () => {
    fakeFetch({ "GET /api/runs/run_1/trace": { status: 200, body: { run: {}, steps: [] } } });
    const scores = VERDICT.scores.map((s) =>
      s.dimension === "risk" ? { ...s, abstained: true, reason: "no source on legal risk" } : s,
    );
    render(
      <VerdictView
        title="x"
        verdict={{ ...VERDICT, verdict: "INSUFFICIENT_EVIDENCE", confidence: 0.3, scores, gate_reasons: ["only 1 source"] }}
      />,
    );
    const box = screen.getByLabelText("What was missing");
    expect(within(box).getByText("only 1 source")).toBeInTheDocument();
    expect(within(box).getByText(/no source on legal risk/)).toBeInTheDocument();
  });
});

describe("parseRoute", () => {
  it("reads the page and its parameters, defaulting to validate", () => {
    const r = parseRoute("#/discover?run=run_0123456789ab");
    expect(r.page).toBe("discover");
    expect(r.params.get("run")).toBe("run_0123456789ab");
    expect(parseRoute("").page).toBe("validate");
    expect(parseRoute("#/nope").page).toBe("validate");
  });

  it("drops ids that do not have the server's format, so a link cannot reach other API paths", () => {
    const r = parseRoute("#/validate?run=../profile&idea=idea_0123456789ab&v=2&x=1");
    expect(r.params.get("run")).toBeNull();
    expect(r.params.get("idea")).toBe("idea_0123456789ab");
    expect(r.params.get("v")).toBe("2");
    expect(r.params.get("x")).toBeNull();
  });
});

describe("parseEvent", () => {
  it("reads typed SSE blocks and skips keep-alives and broken JSON", () => {
    expect(parseEvent('id: 3\nevent: step\ndata: {"step_id": 3}')).toEqual({
      type: "step",
      data: { step_id: 3 },
    });
    expect(parseEvent(": keep-alive")).toBeNull();
    expect(parseEvent("event: state\ndata: {oops")).toBeNull();
  });
});
