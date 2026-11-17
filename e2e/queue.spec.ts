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

test("the instructions page shows the policy wording", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("link", { name: "Agent instructions" }).click();
  await expect(
    page.getByRole("heading", { name: "Agent instructions" }),
  ).toBeVisible();
  const instructions = page.getByRole("region", {
    name: "The agent's instructions",
  });
  await expect(instructions).toContainText("# The UnderCover Agent");
  await expect(instructions).toContainText("Version 2026.1");
  await expect(page.getByRole("textbox")).toHaveCount(0);
});
