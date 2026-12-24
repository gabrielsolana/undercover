import { expect, test } from "@playwright/test";

// The test plays the agent through the API, with no model, while the page watches.
test("a handler watches the agent work a claim and signs off its payout", async ({
  page,
  request,
}) => {
  const api = "/api/claims/CLM-1003";
  await page.goto("/claims/CLM-1003");
  const heading = page.getByRole("heading", { name: /CLM-1003/ });
  await expect(heading).toContainText("Waiting");
  await expect(page.getByText("No steps yet.")).toBeVisible();

  const created = await request.post("/api/runs", {
    data: { claim_ids: ["CLM-1003"], limit: 0 },
  });
  expect(created.ok()).toBe(true);
  const { run_id: runId } = (await created.json()) as { run_id: string };
  const run = `/api/runs/${runId}`;
  expect(
    (
      await request.put(`${run}/plan`, {
        data: { claim_ids: ["CLM-1003"] },
      })
    ).ok(),
  ).toBe(true);
  const attemptId = "e2e-claim-1003";
  expect(
    (
      await request.post(`${run}/attempts`, {
        data: { claim_id: "CLM-1003", attempt_id: attemptId },
      })
    ).ok(),
  ).toBe(true);
  await expect(heading).toContainText("In progress");

  await request.post(`${api}/steps`, {
    data: { attempt_id: attemptId, kind: "tool_call", text: "get_claim()" },
  });
  const steps = page.getByRole("list", { name: "The agent's steps" });
  await expect(steps).toContainText("get_claim()");
  await request.post(`${api}/steps`, {
    data: {
      attempt_id: attemptId,
      kind: "tool_result",
      text: '{"claim_id":"CLM-1003"}',
    },
  });
  await expect(steps.getByRole("listitem")).toHaveCount(2);

  for (const section of ["wording/7", "manual/5"]) {
    expect(
      (
        await request.post(`${api}/guidance/${section}`, {
          data: { attempt_id: attemptId },
        })
      ).ok(),
    ).toBe(true);
  }
  await request.post(`${api}/decision`, {
    data: {
      attempt_id: attemptId,
      decision: "approve",
      payout: 3750,
      calculation: "$4,000 less the $250 deductible",
      reason: "The fractured wrist is covered.",
      policy_section: "Section 7. Emergency Medical",
    },
  });
  await expect(heading).toContainText("Waiting for sign-off");
  const decision = page.getByRole("region", { name: "The agent's decision" });
  await expect(decision).toContainText("The fractured wrist is covered.");
  await expect(decision).toContainText("Not paid.");
  expect(
    (
      await request.post(`${run}/attempts/${attemptId}/finish`, {
        data: { failure: "", reconcile_payment: true },
      })
    ).ok(),
  ).toBe(true);
  expect((await request.post(`${run}/finish`)).ok()).toBe(true);

  await page.getByRole("combobox", { name: "Handler" }).selectOption("HND-01");
  await page
    .getByRole("button", { name: "Sign off and pay $3,750.00" })
    .click();
  await expect(heading).toContainText("Decided");
  await expect(decision).toContainText("Paid $3,750.00");
  await expect(decision).toContainText("Signed off by Dana Whitfield.");

  await page.getByRole("link", { name: "Back to the queue" }).click();
  const row = page.getByRole("row", { name: /CLM-1003/ });
  await expect(row).toContainText("Decided");
  await expect(row).toContainText("$3,750.00");
});

test("an unknown claim says so", async ({ page }) => {
  await page.goto("/claims/CLM-9999");
  await expect(
    page.getByRole("heading", { name: "Claim not found" }),
  ).toBeVisible();
});
