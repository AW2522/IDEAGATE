import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { withAnswers } from "./clarify";
import { parseRoute } from "./route";
import { fakeFetch } from "./test-utils";
import type { ClarifyQuestion } from "./types";
import { ValidatePage } from "./ValidatePage";

const QUESTIONS: ClarifyQuestion[] = [
  {
    id: "stack",
    question: "Which technologies would you build it with?",
    why: "Feasibility and learning compare the idea's technologies with your skills.",
    changes: ["feasibility", "learning"],
    prefix: "Built with: ",
    choices: [],
  },
  {
    id: "data",
    question: "Which kind of user data will it store?",
    why: "The risk score depends on it.",
    changes: ["risk"],
    prefix: "",
    choices: [
      { label: "Nothing sensitive", adds: "" },
      { label: "Health information", adds: "It stores health information." },
    ],
  },
];
const IDEA = {
  id: "idea_0123456789ab",
  title: "Study buddy",
  source: "user",
  latest_version: 1,
  created_at: "2026-12-05T10:00:00Z",
};

describe("withAnswers", () => {
  it("adds one sentence per answered question and skips the rest", () => {
    expect(withAnswers("An app.", QUESTIONS, { stack: "python, react." })).toBe(
      "An app.\nBuilt with: python, react.",
    );
    expect(withAnswers("An app.", QUESTIONS, { data: "Health information" })).toBe(
      "An app.\nIt stores health information.",
    );
    expect(
      withAnswers("An app. ", QUESTIONS, {
        data: "Nothing sensitive",
        stack: " ",
      }),
    ).toBe("An app.");
  });
});

describe("ValidatePage clarifying questions (U5)", () => {
  it("asks first, then validates the idea with the answers added", async () => {
    const calls = fakeFetch({
      "GET /api/ideas": { status: 200, body: [] },
      "POST /api/ideas/clarify": {
        status: 200,
        body: { questions: QUESTIONS },
      },
      "POST /api/ideas": { status: 201, body: IDEA },
      "POST /api/runs/validate": {
        status: 202,
        body: { run_id: "run_0123456789ab" },
      },
    });
    const user = userEvent.setup();
    render(<ValidatePage route={parseRoute("#/validate")} />);

    await user.type(await screen.findByLabelText("Title"), "Study buddy");
    await user.type(screen.getByLabelText("Describe the idea"), "Users share notes and chat.");
    await user.click(screen.getByRole("button", { name: "Validate" }));

    expect(await screen.findByText(QUESTIONS[0].question)).toBeInTheDocument();
    expect(calls.some((c) => c.url === "/api/ideas" && c.method === "POST")).toBe(false);

    await user.type(screen.getByLabelText(QUESTIONS[0].question, { exact: false }), "python");
    await user.selectOptions(
      screen.getByLabelText(QUESTIONS[1].question, { exact: false }),
      "Health information",
    );
    await user.click(screen.getByRole("button", { name: "Validate with these answers" }));

    await screen.findByRole("button", { name: /Validate/ });
    const created = calls.find((c) => c.url === "/api/ideas" && c.method === "POST");
    expect(created?.body).toEqual({
      title: "Study buddy",
      text: "Users share notes and chat.\nBuilt with: python. It stores health information.",
    });
    expect(calls.some((c) => c.url === "/api/runs/validate")).toBe(true);
  });

  it("validates at once when nothing is worth asking", async () => {
    const calls = fakeFetch({
      "GET /api/ideas": { status: 200, body: [] },
      "POST /api/ideas/clarify": { status: 200, body: { questions: [] } },
      "POST /api/ideas": { status: 201, body: IDEA },
      "POST /api/runs/validate": {
        status: 202,
        body: { run_id: "run_0123456789ab" },
      },
    });
    const user = userEvent.setup();
    render(<ValidatePage route={parseRoute("#/validate")} />);

    await user.type(await screen.findByLabelText("Title"), "Study buddy");
    await user.type(
      screen.getByLabelText("Describe the idea"),
      "A React and Python app for notes.",
    );
    await user.click(screen.getByRole("button", { name: "Validate" }));

    await screen.findByRole("button", { name: "Validate" });
    expect(calls.map((c) => `${c.method} ${c.url}`)).toEqual([
      "GET /api/ideas",
      "POST /api/ideas/clarify",
      "POST /api/ideas",
      "POST /api/runs/validate",
    ]);
  });
});
