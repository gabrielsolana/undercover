import { expect, test } from "@playwright/test";

test("the queue shows the 25 claims", async ({ page }) => {
  await page.goto("/");
  await expect(
    page.getByRole("heading", { name: "Claims queue" }),
  ).toBeVisible();
  await expect(page.getByText("25 claims, in order")).toBeVisible();
  await expect(page.getByRole("row")).toHaveCount(26);

  const first = page.getByRole("row", { name: /CLM-1001/ });
  await expect(first).toContainText("Maya Patel");
  await expect(first).toContainText("$420.00");
  await expect(first).toContainText("Waiting");
});

test("a claim in the queue links to its page", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("link", { name: "CLM-1005" })).toHaveAttribute(
    "href",
    "/claims/CLM-1005",
  );
});

test("the instructions page shows both prompts", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("link", { name: "Agent instructions" }).click();
  await expect(
    page.getByRole("heading", { name: "Agent instructions" }),
  ).toBeVisible();
  await expect(
    page.getByRole("region", { name: "Queue planner" }),
  ).toContainText("# Running the queue");
  await expect(
    page.getByRole("region", { name: "Claim worker" }),
  ).toContainText("# Working one claim");
  await expect(page.getByRole("textbox")).toHaveCount(0);
});

test("launch controls are above the queue and send the selected provider", async ({
  page,
}) => {
  await page.setViewportSize({ width: 390, height: 900 });
  let busy = false;
  await page.route("**/api/agent/launch", async (route) => {
    busy ||= route.request().method() === "POST";
    await route.fulfill({
      json: { state: busy ? "running" : "idle", busy, message: "" },
    });
  });
  await page.goto("/");
  const panel = page.getByRole("region", { name: "Run the agent" });
  const title = page.getByRole("heading", { name: "Claims queue" });
  await expect(panel).toBeVisible();
  await expect(title).toBeVisible();
  expect((await panel.boundingBox())?.y).toBeLessThan(
    (await title.boundingBox())?.y ?? 0,
  );
  await panel
    .getByRole("combobox", { name: "Model provider" })
    .selectOption("ollama");
  const submitted = page.waitForRequest(
    (request) =>
      request.method() === "POST" &&
      request.url().endsWith("/api/agent/launch"),
  );
  await panel.getByRole("button", { name: "Run 5 claims" }).click();
  expect((await submitted).postData()).toBe(
    JSON.stringify({ scope: "five", provider: "ollama", confirm_paid: false }),
  );
  await expect(panel.getByRole("status")).toHaveText("An agent run is active.");
  await expect(
    panel.getByRole("button", { name: "Run all claims" }),
  ).toBeDisabled();
});
