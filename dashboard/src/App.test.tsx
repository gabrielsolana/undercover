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
  stubFetch((url) => (url === "/api/claims" ? [] : { instructions: "" }));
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

it("shows a page not found for any other path", () => {
  visit("/nowhere");
  expect(screen.getByRole("heading", { name: "Page not found" })).toBeDefined();
});
