import { expect, test } from "@playwright/test";

test.describe("appearance theme", () => {
  test("Landing switcher changes theme, persists across reload and applies to workspace", async ({
    page,
  }) => {
    await page.goto("/");

    const toggle = page.getByRole("button", { name: "外观主题" });
    await expect(toggle).toBeVisible();
    await toggle.click();
    await page.getByRole("menuitem", { name: "深色" }).click();

    await expect(page.locator("html")).toHaveClass(/dark/);
    expect(await page.evaluate(() => localStorage.getItem("ma.theme"))).toBe("dark");

    await page.reload();
    await expect(page.locator("html")).toHaveClass(/dark/);

    await page.goto("/app");
    await expect(page.locator("html")).toHaveClass(/dark/);
    await expect(page.getByRole("button", { name: "外观主题" })).toBeVisible();
  });

  test("sidebar switcher switches back to light and persists", async ({ page }) => {
    await page.goto("/app");
    await page.evaluate(() => window.localStorage.setItem("ma.theme", "dark"));
    await page.reload();
    await expect(page.locator("html")).toHaveClass(/dark/);

    const trigger = page.getByRole("button", { name: "外观主题" });
    await expect(trigger).toBeVisible();
    await trigger.click();
    await page.getByRole("menuitem", { name: "浅色" }).click();

    await expect(page.locator("html")).not.toHaveClass(/dark/);
    expect(await page.evaluate(() => window.localStorage.getItem("ma.theme"))).toBe("light");

    await page.reload();
    await expect(page.locator("html")).not.toHaveClass(/dark/);
  });

  test("system preference follows the OS color scheme", async ({ page }) => {
    await page.emulateMedia({ colorScheme: "dark" });
    await page.goto("/");
    await expect(page.locator("html")).toHaveClass(/dark/);

    await page.getByRole("button", { name: "外观主题" }).click();
    await page.getByRole("menuitem", { name: "跟随系统" }).click();
    await expect(page.locator("html")).toHaveClass(/dark/);

    await page.emulateMedia({ colorScheme: "light" });
    await expect(page.locator("html")).not.toHaveClass(/dark/);
  });
});
