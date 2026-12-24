import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { App } from "./App";
import { stubFetch } from "./test/stubFetch";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  window.history.pushState({}, "", "/");
});

function visit(path: string) {
  window.history.pushState({}, "", path);
  const replies: Record<string, unknown> = {
    "/api/claims": [],
    "/api/runs/latest": null,
    "/api/instructions": { queue: "", claim: "" },
  };
  stubFetch((url) =>
    url in replies
      ? replies[url]
      : Response.json({ detail: "No" }, { status: 404 }),
  );
  render(<App />);
}

it("shows the queue at /", () => {
  visit("/");
  expect(screen.getByRole("heading", { name: "Claims queue" })).toBeDefined();
  const current = screen.getByRole("link", { name: "Queue" });
  expect(current.getAttribute("aria-current")).toBe("page");
});

it("shows the instructions at /instructions", () => {
  visit("/instructions");
  expect(
    screen.getByRole("heading", { name: "Agent instructions" }),
  ).toBeDefined();
  const current = screen.getByRole("link", { name: "Agent instructions" });
  expect(current.getAttribute("aria-current")).toBe("page");
});

it("shows a claim at /claims/<id>", async () => {
  visit("/claims/CLM-1001");
  expect(
    await screen.findByRole("heading", { name: "Claim not found" }),
  ).toBeDefined();
  expect(screen.getByText(/There is no claim CLM-1001/)).toBeDefined();
});

it("shows a page not found for any other path", () => {
  visit("/nowhere");
  expect(screen.getByRole("heading", { name: "Page not found" })).toBeDefined();
});
