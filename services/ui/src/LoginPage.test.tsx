import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { LoginPage } from "./LoginPage";
import { fakeFetch } from "./test-utils";

describe("LoginPage", () => {
  it("logs in and hands the token to the app", async () => {
    const calls = fakeFetch({
      "POST /api/auth/login": { status: 200, body: { access_token: "tok123", user_id: "u_1" } },
    });
    const onLoggedIn = vi.fn();
    render(<LoginPage onLoggedIn={onLoggedIn} />);

    await userEvent.type(screen.getByLabelText("Email"), "student@uni.edu");
    await userEvent.type(screen.getByLabelText("Password"), "correct-horse");
    await userEvent.click(screen.getByRole("button", { name: "Log in" }));

    expect(onLoggedIn).toHaveBeenCalledWith("tok123");
    expect(calls[0].body).toEqual({ email: "student@uni.edu", password: "correct-horse" });
  });

  it("registers first, then logs in", async () => {
    const calls = fakeFetch({
      "POST /api/auth/register": { status: 201, body: { user_id: "u_1" } },
      "POST /api/auth/login": { status: 200, body: { access_token: "tok", user_id: "u_1" } },
    });
    const onLoggedIn = vi.fn();
    render(<LoginPage onLoggedIn={onLoggedIn} />);

    await userEvent.click(screen.getByRole("button", { name: /sign up/i }));
    await userEvent.type(screen.getByLabelText("Email"), "new@uni.edu");
    await userEvent.type(screen.getByLabelText("Password"), "a-new-password");
    await userEvent.click(screen.getByRole("button", { name: "Create account" }));

    expect(calls.map((c) => c.url)).toEqual(["/api/auth/register", "/api/auth/login"]);
    expect(onLoggedIn).toHaveBeenCalledWith("tok");
  });

  it("shows the server's error message on a wrong password", async () => {
    fakeFetch({
      "POST /api/auth/login": { status: 401, body: { detail: "email or password is wrong" } },
    });
    const onLoggedIn = vi.fn();
    render(<LoginPage onLoggedIn={onLoggedIn} />);

    await userEvent.type(screen.getByLabelText("Email"), "student@uni.edu");
    await userEvent.type(screen.getByLabelText("Password"), "wrong-horse");
    await userEvent.click(screen.getByRole("button", { name: "Log in" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("email or password is wrong");
    expect(onLoggedIn).not.toHaveBeenCalled();
  });

  it("rejects a short password without calling the server", async () => {
    const calls = fakeFetch({});
    render(<LoginPage onLoggedIn={vi.fn()} />);

    await userEvent.type(screen.getByLabelText("Email"), "student@uni.edu");
    await userEvent.type(screen.getByLabelText("Password"), "short");
    await userEvent.click(screen.getByRole("button", { name: "Log in" }));

    expect(screen.getByRole("alert")).toHaveTextContent("at least 8 characters");
    expect(calls).toHaveLength(0);
  });

  it("explains rate limiting in plain words", async () => {
    fakeFetch({ "POST /api/auth/login": { status: 429, body: {} } });
    render(<LoginPage onLoggedIn={vi.fn()} />);

    await userEvent.type(screen.getByLabelText("Email"), "student@uni.edu");
    await userEvent.type(screen.getByLabelText("Password"), "correct-horse");
    await userEvent.click(screen.getByRole("button", { name: "Log in" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("Too many requests");
  });
});
