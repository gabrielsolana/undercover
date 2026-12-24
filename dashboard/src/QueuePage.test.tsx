import { act, cleanup, render, screen, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import type { QueueRun, Status, WorkState } from "./api";
import { QueuePage } from "./QueuePage";
import { claimSummary } from "./test/fixtures";
import { stubFetch } from "./test/stubFetch";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

it("shows every claim, the count in each state and links to each claim", async () => {
  stubFetch((url) =>
    url === "/api/runs/latest"
      ? null
      : [
          claimSummary(),
          claimSummary({
            claim_id: "CLM-1002",
            customer_name: "Daniel Okafor",
            amount_claimed: 1150,
            status: "waiting_for_sign_off",
            decision: "approve",
            payout: 1100,
          }),
          claimSummary({
            claim_id: "CLM-1003",
            status: "decided",
            decision: "decline",
            payout: 0,
          }),
        ],
  );
  render(<QueuePage />);

  const link = await screen.findByRole("link", { name: "CLM-1002" });
  expect(link.getAttribute("href")).toBe("/claims/CLM-1002");
  expect(
    screen.getByRole("region", { name: "Claims by state" }).textContent,
  ).toBe("1Waiting0In progress1Waiting for sign-off1Decided0Needs handler");

  const row = screen.getByRole("row", { name: /CLM-1002/ });
  expect(within(row).getByText("$1,150.00")).toBeDefined();
  expect(within(row).getByText("Approved")).toBeDefined();
  expect(within(row).getByText("$1,100.00")).toBeDefined();
  const declined = screen.getByRole("row", { name: /CLM-1003/ });
  expect(within(declined).getByText("Declined")).toBeDefined();
  expect(within(declined).queryByText("$0.00")).toBeNull();
  expect(screen.getByText("3 claims, in order")).toBeDefined();
});

it("refreshes every two seconds", async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  let status: Status = "waiting";
  stubFetch((url) =>
    url === "/api/runs/latest" ? null : [claimSummary({ status })],
  );
  render(<QueuePage />);
  const row = await screen.findByRole("row", { name: /CLM-1001/ });
  expect(within(row).getByText("Waiting")).toBeDefined();

  status = "in_progress";
  await act(() => vi.advanceTimersByTimeAsync(2000));

  const updated = screen.getByRole("row", { name: /CLM-1001/ });
  expect(within(updated).getByText("In progress")).toBeDefined();
});

it("says when the backend is not responding", async () => {
  vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new Error("offline")));
  render(<QueuePage />);
  expect(
    await screen.findByText("The backend is not responding."),
  ).toBeDefined();
});

it("shows a run, retries and a human handoff as the API changes", async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  let run: QueueRun | null = null;
  stubFetch((url) => (url === "/api/runs/latest" ? run : []));
  render(<QueuePage />);
  const panel = within(screen.getByRole("region", { name: "Current run" }));
  expect(await panel.findByText("No run has started yet.")).toBeDefined();

  run = {
    run_id: "run",
    state: "active",
    eligible: ["CLM-1001"],
    target: 1,
    items: [],
  };
  await act(() => vi.advanceTimersByTimeAsync(2000));
  expect(panel.getByText(/hasn't published/)).toBeDefined();

  const update = async (state: WorkState, attempts: number, text: string) => {
    if (!run) throw new Error("missing fixture run");
    run = {
      ...run,
      items: [{ claim_id: "CLM-1001", state, attempts, outcome: "" }],
    };
    await act(() => vi.advanceTimersByTimeAsync(2000));
    expect(
      within(panel.getByRole("list", { name: "Run to-do list" })).getByText(
        text,
      ),
    ).toBeDefined();
  };
  await update("to_do", 0, "To do");
  await update("in_progress", 1, "In progress");
  await update("to_do", 1, "Retry pending");
  await update("done", 2, "Done");
  expect(panel.getByText("1 of 1 worked")).toBeDefined();
  await update("left_for_handler", 2, "Left for handler");
  expect(panel.getByText("1 left for a handler")).toBeDefined();
});
