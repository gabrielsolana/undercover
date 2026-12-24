import { expect, type Page, test } from "@playwright/test";

async function checkResponsive(page: Page, heading: string) {
  for (const width of [390, 1200]) {
    await page.setViewportSize({ width, height: 900 });
    await expect(page.getByRole("heading", { name: heading })).toBeVisible();
    const scrollWidth = await page.evaluate(
      () => document.documentElement.scrollWidth,
    );
    expect(scrollWidth).toBeLessThanOrEqual(width);
  }
}

// The test plays the agent through the API without a model.
test("a handler watches the worklist and claim evidence, then signs off", async ({
  page,
  request,
}) => {
  test.setTimeout(60_000);
  const claimId = "CLM-1003";
  const api = `/api/claims/${claimId}`;
  await page.goto("/");
  const current = page.getByRole("region", { name: "Current run" });
  await expect(current.getByText("No run has started yet.")).toBeVisible();

  const created = await request.post("/api/runs", {
    data: { claim_ids: [claimId], limit: 0 },
  });
  expect(created.ok()).toBe(true);
  const { run_id: runId } = (await created.json()) as { run_id: string };
  const run = `/api/runs/${runId}`;
  expect(
    (await request.put(`${run}/plan`, { data: { claim_ids: [claimId] } })).ok(),
  ).toBe(true);
  const plan = current.getByRole("list", { name: "Run to-do list" });
  await expect(plan).toContainText("To do");
  await checkResponsive(page, "Current run");

  expect(
    (
      await request.post(`${run}/attempts`, {
        data: { claim_id: claimId, attempt_id: "e2e-first" },
      })
    ).ok(),
  ).toBe(true);
  await expect(plan).toContainText("In progress");
  expect(
    (
      await request.post(`${run}/attempts/e2e-first/finish`, {
        data: { failure: "Provider timed out.", reconcile_payment: true },
      })
    ).ok(),
  ).toBe(true);
  await expect(plan).toContainText("Retry pending");

  const attemptId = "e2e-retry";
  expect(
    (
      await request.post(`${run}/attempts`, {
        data: { claim_id: claimId, attempt_id: attemptId },
      })
    ).ok(),
  ).toBe(true);
  await expect(plan).toContainText("Attempt 2");
  await plan.getByRole("link", { name: claimId }).click();
  const heading = page.getByRole("heading", { name: /CLM-1003/ });
  await expect(heading).toContainText("In progress");

  expect(
    (
      await request.post(`${api}/steps`, {
        data: { attempt_id: attemptId, kind: "tool_call", text: "get_claim()" },
      })
    ).ok(),
  ).toBe(true);
  const steps = page.getByRole("list", { name: "The agent's steps" });
  await expect(steps).toContainText("get_claim()");
  for (const section of ["wording/7", "manual/5"]) {
    expect(
      (
        await request.post(`${api}/guidance/${section}`, {
          data: { attempt_id: attemptId },
        })
      ).ok(),
    ).toBe(true);
  }
  await steps
    .getByText("Claims manual: Section 5. Documents and document requests")
    .click();
  await expect(steps.getByText("Version 2026.2")).toBeVisible();
  await expect(steps.getByText(/The itemized bill/)).toBeVisible();
  await checkResponsive(page, "The agent's work");

  expect(
    (
      await request.post(`${api}/decision`, {
        data: {
          attempt_id: attemptId,
          decision: "approve",
          payout: 3750,
          calculation: "$4,000 less the $250 deductible",
          reason: "The fractured wrist is covered.",
          policy_section: "Section 7. Emergency Medical",
        },
      })
    ).ok(),
  ).toBe(true);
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
  await expect(current).toContainText("Finished");
  await expect(plan).toContainText("Done");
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
