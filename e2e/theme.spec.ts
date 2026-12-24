import { expect, test } from "@playwright/test";

const LIGHT = "rgb(240, 244, 245)";
const DARK = "rgb(4, 35, 46)";

for (const width of [390, 1200]) {
  test(`the theme respects the system and remembers manual choices at ${String(width)}px`, async ({
    page,
  }) => {
    await page.setViewportSize({ width, height: 900 });
    await page.emulateMedia({ colorScheme: "dark" });
    await page.goto("/");
    const theme = page.getByRole("combobox", { name: "Theme" });
    const body = page.locator("body");
    await expect(theme).toHaveValue("system");
    await expect(body).toHaveCSS("background-color", DARK);

    await theme.selectOption("light");
    await expect(body).toHaveCSS("background-color", LIGHT);
    await page.reload();
    await expect(theme).toHaveValue("light");
    await expect(body).toHaveCSS("background-color", LIGHT);
    const claim = page.getByRole("row", { name: /CLM-1001/ });
    await claim.getByRole("link", { name: "CLM-1001" }).click();
    await expect(page.getByRole("heading", { name: /CLM-1001/ })).toBeVisible();
    await expect(body).toHaveCSS("background-color", LIGHT);

    await page.emulateMedia({ colorScheme: "light" });
    await theme.selectOption("dark");
    await expect(body).toHaveCSS("background-color", DARK);
    await theme.selectOption("system");
    await expect(body).toHaveCSS("background-color", LIGHT);
    await page.emulateMedia({ colorScheme: "dark" });
    await expect(body).toHaveCSS("background-color", DARK);
    const scrollWidth = await page.evaluate(
      () => document.documentElement.scrollWidth,
    );
    expect(scrollWidth).toBeLessThanOrEqual(width);
  });
}
