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
    queue: "# Running the queue",
    claim: "# Working one claim",
  }));
  render(<InstructionsPage />);

  expect(await screen.findByText("# Running the queue")).toBeDefined();
  expect(screen.getByText("# Working one claim")).toBeDefined();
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
