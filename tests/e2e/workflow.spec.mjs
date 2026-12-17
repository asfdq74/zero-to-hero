import fs from "node:fs/promises";
import { test, expect } from "@playwright/test";

const PHONE = "13800138000";
const EMAIL = "e2e.user@example.com";
const FIRST_TEXT = `请处理 ${PHONE} 和 ${EMAIL}：非常满意，下次还会再来。`;
const SECOND_TEXT = "=SUM(1,1) 服务很好，整体非常满意。";

async function downloadText(download) {
  const filePath = await download.path();
  expect(filePath).toBeTruthy();
  return fs.readFile(filePath, "utf8");
}

test("real analysis, feedback, export, dashboard, history filters and deletion work end to end", async ({
  page,
}) => {
  await page.goto("/history");
  await expect(page.getByText("当前筛选条件下没有记录。")).toBeVisible();

  await page.goto("/text-lab", { waitUntil: "networkidle" });
  const textarea = page.getByLabel(/文本内容/);
  await textarea.fill(`${FIRST_TEXT}\n${SECOND_TEXT}`);
  await expect(page.getByText(/共 2 条/)).toBeVisible();

  await page.getByRole("button", { name: "脱敏预览" }).click();
  const previewArticle = page
    .locator("article")
    .filter({ has: page.getByRole("heading", { name: "脱敏结果", exact: true }) });
  await expect(previewArticle).toBeVisible();
  await expect(previewArticle).toContainText("[手机号#1]");
  await expect(previewArticle).toContainText("[邮箱#1]");
  await expect(previewArticle).not.toContainText(PHONE);
  await expect(previewArticle).not.toContainText(EMAIL);

  await page.getByRole("button", { name: "脱敏并提交分析" }).click();
  await expect(textarea).toHaveValue("");
  await expect(page.getByRole("heading", { name: "任务 已完成" })).toBeVisible({
    timeout: 20_000,
  });

  const resultSection = page.locator('section[aria-label="分析结果"]');
  await expect(resultSection.locator("article")).toHaveCount(2);
  await expect(resultSection).toContainText("[手机号#1]");
  await expect(resultSection).toContainText("[邮箱#1]");
  await expect(resultSection).not.toContainText(PHONE);
  await expect(resultSection).not.toContainText(EMAIL);
  await expect(
    resultSection.getByText("char-linear-multidomain-v1"),
  ).toHaveCount(2);
  await expect(resultSection.getByText("偏积极", { exact: true })).toHaveCount(2);

  await resultSection.getByRole("button", { name: "正确" }).first().click();
  await expect(resultSection.getByText("感谢反馈，已记录。")).toBeVisible();

  await page.goto("/jobs");
  await expect(page.getByRole("heading", { name: "批量任务" })).toBeVisible();
  await expect(page.getByRole("button", { name: /任务 …/ }).first()).toBeVisible();
  await expect(page.getByText("任务详情")).toBeVisible();
  await expect(page.locator(".detail-items")).toContainText("[手机号#1]");
  await expect(page.locator(".detail-items")).toContainText(
    "char-linear-multidomain-v1",
  );

  const [csvDownload] = await Promise.all([
    page.waitForEvent("download"),
    page.getByRole("button", { name: "导出 CSV" }).click(),
  ]);
  expect(csvDownload.suggestedFilename()).toMatch(/^textlab-.*\.csv$/);
  const csv = await downloadText(csvDownload);
  expect(csv).toContain("[手机号#1]");
  expect(csv).toContain("[邮箱#1]");
  expect(csv).toContain("'=SUM(1,1)");
  expect(csv).toContain("char-linear-multidomain-v1");
  expect(csv).not.toContain(PHONE);
  expect(csv).not.toContain(EMAIL);

  const [jsonDownload] = await Promise.all([
    page.waitForEvent("download"),
    page.getByRole("button", { name: "导出 JSON" }).click(),
  ]);
  expect(jsonDownload.suggestedFilename()).toMatch(/^textlab-.*\.json$/);
  const json = JSON.parse(await downloadText(jsonDownload));
  expect(json.status).toBe("succeeded");
  expect(json.items).toHaveLength(2);
  expect(json.items.map((item) => item.model_version)).toEqual([
    "char-linear-multidomain-v1",
    "char-linear-multidomain-v1",
  ]);
  expect(JSON.stringify(json)).not.toContain(PHONE);
  expect(JSON.stringify(json)).not.toContain(EMAIL);

  await page.goto("/dashboard");
  const totalCard = page.locator(".metric-card").filter({ hasText: "已分析文本" });
  const feedbackCard = page.locator(".metric-card").filter({ hasText: "用户反馈" });
  await expect(totalCard.locator("strong")).toHaveText("2");
  await expect(feedbackCard.locator("strong")).toHaveText("1");
  await expect(feedbackCard.locator("small")).toContainText("1 条认为判断正确");
  const positiveRow = page.locator(".distribution-row").filter({ hasText: "偏积极" });
  await expect(positiveRow).toContainText("2 · 100%");
  await expect(page.locator(".item-stack").first()).toContainText("[手机号#1]");

  const todayUtc = new Date().toISOString().slice(0, 10);
  await page.getByLabel("开始日期").fill(todayUtc);
  await page.getByLabel("结束日期").fill(todayUtc);
  await page.getByRole("button", { name: "更新看板" }).click();
  await expect(totalCard.locator("strong")).toHaveText("2");

  await page.goto("/history");
  await expect(page.locator(".history-card")).toHaveCount(2);
  await expect(page.locator(".history-grid")).not.toContainText(PHONE);
  await expect(page.locator(".history-grid")).not.toContainText(EMAIL);

  await page.getByLabel("关键词（仅搜索脱敏文本）").fill("非常满意");
  await page.getByRole("button", { name: "筛选", exact: true }).click();
  await expect(page.locator(".history-card")).toHaveCount(2);

  await page.getByLabel("情感标签").selectOption("偏消极");
  await page.getByRole("button", { name: "筛选", exact: true }).click();
  await expect(page.getByText("当前筛选条件下没有记录。")).toBeVisible();

  await page.getByLabel("情感标签").selectOption("偏积极");
  await page.getByRole("button", { name: "筛选", exact: true }).click();
  await expect(page.locator(".history-card")).toHaveCount(2);

  page.once("dialog", (dialog) => dialog.accept());
  await page.getByRole("button", { name: "删除" }).first().click();
  await expect(page.locator(".history-card")).toHaveCount(1);

  page.once("dialog", (dialog) => dialog.accept());
  await page.getByRole("button", { name: "清空当前历史" }).click();
  await expect(page.getByText("当前筛选条件下没有记录。")).toBeVisible();

  await page.goto("/jobs");
  await expect(
    page.getByText("还没有任务。前往工作台提交一段文本后，这里会显示处理进度。"),
  ).toBeVisible();
});

test("CSV import populates the batch editor and validates the count", async ({ page }) => {
  await page.goto("/text-lab", { waitUntil: "networkidle" });
  await page.locator("#batch-file").setInputFiles({
    name: "batch.csv",
    mimeType: "text/csv",
    buffer: Buffer.from('text,source\n"第一条",a\n"第二条",b\n', "utf8"),
  });

  await expect(page.getByText("共 2 条，6 字")).toBeVisible();
  await expect(page.getByLabel(/文本内容/)).toHaveValue("第一条\n第二条");
});

test("model page shows both real benchmark entries", async ({ page }) => {
  await page.goto("/models");

  await expect(
    page.getByRole("heading", { name: "char-linear-multidomain-v1" }),
  ).toBeVisible();
  await expect(page.getByText("0.7649", { exact: true }).first()).toBeVisible();
  await expect(page.getByText("0.5518", { exact: true }).first()).toBeVisible();
  await expect(page.getByText("尚未完成固定语料评测")).toHaveCount(0);
});
