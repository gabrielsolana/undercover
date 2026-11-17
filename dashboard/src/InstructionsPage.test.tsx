import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { InstructionsPage } from "./InstructionsPage";
import { stubFetch } from "./test/stubFetch";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

it("shows the agent's instructions, read only", async () => {
  const fetch = stubFetch(() => ({
    instructions: "# The UnderCover Agent\n\nVersion 2026.1",
  }));
  render(<InstructionsPage />);

  const text = await screen.findByText(/Version 2026\.1/);
  expect(text.textContent).toBe("# The UnderCover Agent\n\nVersion 2026.1");
  expect(screen.queryByRole("textbox")).toBeNull();
  expect(screen.queryByRole("button")).toBeNull();
  expect(fetch).toHaveBeenCalledWith("/api/instructions", undefined);
});

it("says when the backend is not responding", async () => {
  stubFetch(() => Response.json({ detail: "Down" }, { status: 500 }));
  render(<InstructionsPage />);
  expect(
    await screen.findByText("The backend is not responding."),
  ).toBeDefined();
});
