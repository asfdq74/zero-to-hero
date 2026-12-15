import { test, expect } from "@playwright/test";

test("keyboard navigation and reduced motion remain usable", async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 900 });
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.goto("/");

  await expect(page.getByRole("heading", { level: 1, name: "文字实验室" })).toBeVisible();
  const cardOpacities = await page
    .locator(".card")
    .evaluateAll((cards) => cards.map((card) => getComputedStyle(card).opacity));
  expect(cardOpacities.length).toBeGreaterThan(0);
  expect(cardOpacities.every((value) => value === "1")).toBe(true);

  await page.keyboard.press("Tab");
  const firstFocus = await page.evaluate(() => {
    const element = document.activeElement;
    const style = element ? getComputedStyle(element) : null;
    return {
      text: element?.textContent?.trim(),
      outlineStyle: style?.outlineStyle,
      outlineWidth: style?.outlineWidth,
    };
  });
  expect(firstFocus.text).toBe("主页");
  expect(firstFocus.outlineStyle).not.toBe("none");
  expect(firstFocus.outlineWidth).not.toBe("0px");

  await page.keyboard.press("Tab");
  const secondFocus = await page.evaluate(() => document.activeElement?.textContent?.trim());
  expect(secondFocus).toBe("工作台");
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(/\/text-lab$/);
  await expect(page.getByRole("link", { name: "工作台", exact: true })).toHaveAttribute(
    "aria-current",
    "page",
  );
});

test("key product routes have no horizontal overflow on a mobile viewport", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  const routes = ["/", "/text-lab", "/jobs", "/history", "/dashboard", "/models"];

  for (const route of routes) {
    await page.goto(route);
    await expect(page.locator("h1")).toBeVisible();
    await page.waitForTimeout(250);
    const dimensions = await page.evaluate(() => ({
      scrollWidth: document.documentElement.scrollWidth,
      innerWidth: window.innerWidth,
    }));
    expect(
      dimensions.scrollWidth,
      `${route} overflows horizontally: ${dimensions.scrollWidth}px > ${dimensions.innerWidth}px`,
    ).toBeLessThanOrEqual(dimensions.innerWidth + 1);
  }
});
