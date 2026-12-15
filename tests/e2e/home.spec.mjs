import { test, expect } from "@playwright/test";

test("homepage presents the product entry points and active navigation", async ({ page }) => {
  await page.goto("/");

  await expect(page.getByRole("heading", { level: 1, name: "文字实验室" })).toBeVisible();
  await expect(page.getByText("关于我", { exact: true })).toHaveCount(0);
  await expect(page.getByRole("link", { name: "开始批量分析" })).toBeVisible();
  await expect(page.getByRole("link", { name: "查看模型评测" }).first()).toBeVisible();
  await expect(page.getByText("规则脱敏", { exact: true })).toBeVisible();

  await expect(page.getByRole("link", { name: "主页", exact: true })).toHaveAttribute(
    "aria-current",
    "page",
  );

  await page.getByRole("link", { name: "工作台", exact: true }).click();
  await expect(page).toHaveURL(/\/text-lab$/);
  await expect(page.getByRole("link", { name: "工作台", exact: true })).toHaveAttribute(
    "aria-current",
    "page",
  );
  await expect(page.getByRole("heading", { name: "输入待分析文本" })).toBeVisible();
});
