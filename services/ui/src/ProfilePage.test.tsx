import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { setToken } from "./api";
import { ProfilePage, validateProfile } from "./ProfilePage";
import { fakeFetch } from "./test-utils";

const SAVED = {
  profile: {
    user_id: "u_1",
    skills: ["python", "react"],
    hours_per_week: 10,
    weeks_available: 12,
    team_size: 2,
    compute: "laptop",
    goal: "portfolio",
    interests: ["education"],
  },
  version: 3,
  updated_at: "2026-12-02T10:00:00Z",
};

describe("ProfilePage", () => {
  it("loads the saved profile into the form, sending the login token", async () => {
    setToken("tok123");
    const calls = fakeFetch({ "GET /api/profile": { status: 200, body: SAVED } });
    render(<ProfilePage />);

    expect(await screen.findByLabelText(/Skills/)).toHaveValue("python, react");
    expect(screen.getByLabelText("Team size")).toHaveValue(2);
    expect(screen.getByLabelText("Goal")).toHaveValue("portfolio");
    expect(screen.getByText(/Current version: 3/)).toBeInTheDocument();
    expect(calls[0].auth).toBe("Bearer tok123");
  });

  it("shows an empty form when there is no profile yet", async () => {
    fakeFetch({ "GET /api/profile": { status: 404, body: { detail: "no profile yet" } } });
    render(<ProfilePage />);

    expect(await screen.findByLabelText(/Skills/)).toHaveValue("");
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("saves lists and numbers in the shape the API expects", async () => {
    const calls = fakeFetch({
      "GET /api/profile": { status: 404, body: { detail: "no profile yet" } },
      "PUT /api/profile": { status: 200, body: { ...SAVED, version: 1 } },
    });
    render(<ProfilePage />);

    await userEvent.type(await screen.findByLabelText(/Skills/), "python,  sql , ");
    await userEvent.clear(screen.getByLabelText("Team size"));
    await userEvent.type(screen.getByLabelText("Team size"), "2");
    await userEvent.selectOptions(screen.getByLabelText("Goal"), "startup");
    await userEvent.click(screen.getByRole("button", { name: "Save profile" }));

    const put = calls.find((c) => c.method === "PUT");
    expect(put?.body).toMatchObject({ skills: ["python", "sql"], team_size: 2, goal: "startup" });
    expect(await screen.findByRole("status")).toHaveTextContent("version 1");
  });

  it("blocks invalid hours before calling the server", async () => {
    const calls = fakeFetch({
      "GET /api/profile": { status: 404, body: { detail: "no profile yet" } },
    });
    render(<ProfilePage />);

    await userEvent.clear(await screen.findByLabelText("Hours per week"));
    await userEvent.type(screen.getByLabelText("Hours per week"), "0");
    await userEvent.click(screen.getByRole("button", { name: "Save profile" }));

    expect(screen.getByRole("alert")).toHaveTextContent("Hours per week must be 1-80");
    expect(calls.filter((c) => c.method === "PUT")).toHaveLength(0);
  });

  it("shows field errors returned by the server", async () => {
    fakeFetch({
      "GET /api/profile": { status: 404, body: { detail: "no profile yet" } },
      "PUT /api/profile": {
        status: 422,
        body: { detail: [{ loc: ["body", "skills", 0], msg: "String too long" }] },
      },
    });
    render(<ProfilePage />);

    await userEvent.click(await screen.findByRole("button", { name: "Save profile" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("skills.0: String too long");
  });
});

describe("validateProfile", () => {
  const ok = {
    skills: [],
    hours_per_week: 10,
    weeks_available: 12,
    team_size: 1,
    compute: "laptop" as const,
    goal: "portfolio" as const,
    interests: [],
  };

  it.each([
    [{ hours_per_week: 81 }, "Hours"],
    [{ weeks_available: 0 }, "Weeks"],
    [{ team_size: 11 }, "Team size"],
    [{ hours_per_week: Number.NaN }, "Hours"],
  ])("rejects %o", (change, expected) => {
    expect(validateProfile({ ...ok, ...change })).toContain(expected);
  });

  it("accepts a valid profile", () => {
    expect(validateProfile(ok)).toBeNull();
  });
});
