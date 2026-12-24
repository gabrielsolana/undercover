import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import type { Claim, Step } from "./api";
import { ClaimPage } from "./ClaimPage";
import {
  CUSTOMER,
  HANDLERS,
  POLICY,
  claim as makeClaim,
  step,
} from "./test/fixtures";
import { stubFetch } from "./test/stubFetch";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

const OVER_LIMIT = {
  status: "waiting_for_sign_off",
  decision: "approve",
  payout: 3750,
  reason: "The fracture is covered.",
  policy_section: "Section 7. Emergency Medical",
} as const;

/** Serve the backend's replies for CLM-1001 from `state`, which tests change. */
function serve(state: { claim: Claim; steps: Step[]; signOff?: Response }) {
  return stubFetch((path) => {
    const replies: Record<string, unknown> = {
      "/api/claims/CLM-1001": state.claim,
      "/api/claims/CLM-1001/steps": state.steps,
      "/api/claims/CLM-1001/sign-off": state.signOff,
      "/api/policies/POL-2001": POLICY,
      "/api/customers/CUS-3001": CUSTOMER,
      "/api/handlers": HANDLERS,
    };
    return replies[path] ?? Response.json({ detail: "No" }, { status: 404 });
  });
}

function panel(name: string) {
  return screen.getByRole("region", { name });
}

it("shows the claim in full, with its policy and claim history", async () => {
  serve({ claim: makeClaim(), steps: [] });
  render(<ClaimPage claimId="CLM-1001" />);

  expect(
    await screen.findByRole("heading", { name: "CLM-1001 Waiting" }),
  ).toBeDefined();
  const claim = panel("The claim");
  expect(within(claim).getByText(/canceled by Meridian Air/)).toBeDefined();
  expect(within(claim).getByText("Airport hotel, one night")).toBeDefined();
  expect(within(claim).getByText("$245.00")).toBeDefined();
  expect(within(claim).getByText("$420.00")).toBeDefined();
  expect(within(claim).getByText(/Total paid: \$245\.00/)).toBeDefined();

  const policy = panel("The policy");
  expect(await within(policy).findByText("Premium")).toBeDefined();
  expect(within(policy).getByText("Electronics plus")).toBeDefined();
  expect(
    within(policy).getByText("Rome, Italy, Jun 10, 2026 to Jun 18, 2026"),
  ).toBeDefined();
  expect(within(policy).getByText("$3,100.00")).toBeDefined();

  const history = panel("Claim history");
  expect(await within(history).findByText(/Lisbon/)).toBeDefined();
  expect(within(history).getByText("$140.00")).toBeDefined();
  expect(
    within(panel("The agent's decision")).getByText(
      "The agent hasn't worked this claim yet.",
    ),
  ).toBeDefined();
  expect(
    within(panel("The agent's work")).getByText("No steps yet."),
  ).toBeDefined();
});

it("shows a decided claim's decision, reasons and payment", async () => {
  serve({
    claim: makeClaim({
      status: "decided",
      decision: "approve",
      payout: 420,
      reason: "The delay is covered.",
      policy_section: "Section 3. Trip Delay",
      paid_amount: 420,
      paid_at: "2026-11-17T22:09:57Z",
    }),
    steps: [],
  });
  render(<ClaimPage claimId="CLM-1001" />);

  const decision = await screen.findByRole("region", {
    name: "The agent's decision",
  });
  expect(within(decision).getByText("Approved")).toBeDefined();
  expect(within(decision).getByText("The delay is covered.")).toBeDefined();
  expect(
    within(decision).getByText("Policy wording: Section 3. Trip Delay"),
  ).toBeDefined();
  expect(within(decision).getByText(/^Paid/).textContent).toMatch(
    /^Paid \$420\.00 on .*2026/,
  );
  expect(within(decision).queryByRole("button")).toBeNull();
});

it("shows a declined claim has nothing to pay", async () => {
  serve({
    claim: makeClaim({ status: "decided", decision: "decline", payout: 0 }),
    steps: [],
  });
  render(<ClaimPage claimId="CLM-1001" />);
  expect(await screen.findByText("Nothing to pay.")).toBeDefined();
});

it("shows the agent's steps as they come, and its decision", async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  const state = {
    claim: makeClaim({ status: "in_progress" }),
    steps: [step(1, "tool_call", "get_claim()")],
  };
  serve(state);
  render(<ClaimPage claimId="CLM-1001" />);

  const steps = await screen.findByRole("list", { name: "The agent's steps" });
  expect(within(steps).getByText("get_claim()")).toBeDefined();
  expect(
    within(panel("The agent's work")).getByText(
      "The agent is working on this claim.",
    ),
  ).toBeDefined();

  state.steps = [
    ...state.steps,
    step(2, "tool_result", '{"claim_id":"CLM-1001"}'),
    step(3, "message", "Approved: $420.00."),
  ];
  state.claim = makeClaim({
    status: "decided",
    decision: "approve",
    payout: 420,
    reason: "The delay is covered.",
    policy_section: "Section 3. Trip Delay",
  });
  await act(() => vi.advanceTimersByTimeAsync(1000));

  const updated = screen.getByRole("list", { name: "The agent's steps" });
  expect(within(updated).getAllByRole("listitem")).toHaveLength(3);
  expect(within(updated).getByText("Show the result")).toBeDefined();
  expect(within(updated).getByText("Approved: $420.00.")).toBeDefined();
  expect(screen.getByText("The delay is covered.")).toBeDefined();
  expect(screen.getByText("Not paid yet.")).toBeDefined();
});

it("signs off a payout over the limit, which pays it", async () => {
  const state: { claim: Claim; steps: Step[]; signOff?: Response } = {
    claim: makeClaim(OVER_LIMIT),
    steps: [],
  };
  const fetch = serve(state);
  render(<ClaimPage claimId="CLM-1001" />);

  expect(
    await screen.findByText(/waits for a handler's sign-off/),
  ).toBeDefined();
  const handler = await screen.findByRole("combobox", { name: "Handler" });
  fireEvent.change(handler, { target: { value: "HND-02" } });

  const signedOff = makeClaim({
    ...OVER_LIMIT,
    status: "decided",
    paid_amount: 3750,
    paid_at: "2026-11-17T23:00:00Z",
    signed_off_by: "HND-02",
    signed_off_at: "2026-11-17T23:00:00Z",
  });
  state.signOff = Response.json(signedOff);
  fireEvent.click(
    screen.getByRole("button", { name: "Sign off and pay $3,750.00" }),
  );
  state.claim = signedOff;

  expect(
    await screen.findByText(/Signed off by Marcus Oyelaran/),
  ).toBeDefined();
  expect(screen.queryByRole("button")).toBeNull();
  expect(fetch).toHaveBeenCalledWith("/api/claims/CLM-1001/sign-off", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ handler_id: "HND-02" }),
  });
});

it("shows why a sign-off was refused", async () => {
  serve({
    claim: makeClaim(OVER_LIMIT),
    steps: [],
    signOff: Response.json(
      { detail: "Claim CLM-1001 is decided, not waiting for sign-off" },
      { status: 409 },
    ),
  });
  render(<ClaimPage claimId="CLM-1001" />);

  fireEvent.click(
    await screen.findByRole("button", { name: "Sign off and pay $3,750.00" }),
  );

  expect((await screen.findByRole("alert")).textContent).toBe(
    "Claim CLM-1001 is decided, not waiting for sign-off",
  );
});

it("says when there is no such claim", async () => {
  serve({ claim: makeClaim(), steps: [] });
  render(<ClaimPage claimId="CLM-9999" />);
  expect(
    await screen.findByRole("heading", { name: "Claim not found" }),
  ).toBeDefined();
});

it("says when the backend is not responding", async () => {
  vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new Error("offline")));
  render(<ClaimPage claimId="CLM-1001" />);
  expect(
    await screen.findByText("The backend is not responding."),
  ).toBeDefined();
});

it("shows the guidance read and the reason a claim needs a handler", async () => {
  serve({
    claim: makeClaim({
      status: "needs_handler",
      attention: "Worker stopped twice.",
    }),
    steps: [
      {
        ...step(1, "section_read", "Section 10. Meals without receipts"),
        attempt_id: "attempt-1",
        evidence: {
          source: "manual",
          section_id: 10,
          version: "2026.2",
          title: "Meals without receipts",
          text: "Meals can be paid without receipts at a flat $35 per traveler.",
        },
      },
    ],
  });
  render(<ClaimPage claimId="CLM-1001" />);
  expect(await screen.findByText("Worker stopped twice.")).toBeDefined();
  expect(screen.getByText(/No decision recorded/)).toBeDefined();
  fireEvent.click(screen.getByText(/Claims manual: Section 10/));
  expect(screen.getByText("Version 2026.2")).toBeDefined();
  expect(screen.getByText(/flat \$35/)).toBeDefined();
  expect(screen.getByText("Attempt 1")).toBeDefined();
});
