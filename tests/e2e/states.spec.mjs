import { test, expect } from "@playwright/test";

const corsHeaders = {
  "access-control-allow-origin": "http://127.0.0.1:3010",
  "access-control-allow-credentials": "true",
};

function jsonResponse(body, status = 200) {
  return {
    status,
    headers: corsHeaders,
    contentType: "application/json",
    body: JSON.stringify(body),
  };
}

test("models page shows loading then an error state when the API fails", async ({ page }) => {
  await page.route("**/api/models", async (route) => {
    await new Promise((resolve) => setTimeout(resolve, 450));
    await route.fulfill(
      jsonResponse({ code: "http_503", message: "模型服务暂时不可用" }, 503),
    );
  });

  await page.goto("/models");
  await expect(page.getByText("正在读取模型版本…")).toBeVisible();
  await expect(page.locator('p.lab-error[role="alert"]')).toContainText(
    "模型服务暂时不可用",
  );
});

test("workspace keeps input and shows an error when task creation fails", async ({ page }) => {
  await page.route("**/api/jobs", async (route) => {
    if (route.request().method() !== "POST") {
      await route.continue();
      return;
    }
    await route.fulfill(
      jsonResponse({ code: "http_503", message: "分析服务暂时不可用" }, 503),
    );
  });

  await page.goto("/text-lab", { waitUntil: "networkidle" });
  const input = "输入失败时保留这段文本";
  await page.getByLabel(/文本内容/).fill(input);
  await page.getByRole("button", { name: "脱敏并提交分析" }).click();

  await expect(page.locator('p.lab-error[role="alert"]')).toContainText(
    "分析服务暂时不可用",
  );
  await expect(page.getByLabel(/文本内容/)).toHaveValue(input);
});

test("jobs partial state exposes failure details and retries failed items", async ({ page }) => {
  const jobId = "11111111-1111-4111-8111-111111111111";
  const item1Id = "22222222-2222-4222-8222-222222222221";
  const item2Id = "22222222-2222-4222-8222-222222222222";
  const now = new Date().toISOString();
  let retried = false;
  let retryCalled = false;

  const successItem = {
    id: item1Id,
    position: 0,
    client_ref: "item-1",
    status: "succeeded",
    text: "第一条脱敏文本",
    pii_summary: {},
    redaction_policy: "rules-v1",
    source_length: 8,
    score: 0.91,
    label: "偏积极",
    pinyin: "dì yī tiáo tuō mǐn wén běn",
    model_version: "char-linear-multidomain-v1",
    error_code: null,
    attempts: 1,
    created_at: now,
    finished_at: now,
  };
  const failedItem = {
    ...successItem,
    id: item2Id,
    position: 1,
    client_ref: "item-2",
    status: "failed",
    text: "第二条脱敏文本",
    score: null,
    label: null,
    pinyin: null,
    error_code: "RuntimeError",
    attempts: 2,
  };

  function summary() {
    return {
      id: jobId,
      status: retried ? "queued" : "partial",
      total_items: 2,
      queued_items: retried ? 1 : 0,
      processing_items: 0,
      succeeded_items: 1,
      failed_items: retried ? 0 : 1,
      canceled_items: 0,
      created_at: now,
      started_at: now,
      finished_at: retried ? null : now,
    };
  }

  function detail() {
    return {
      ...summary(),
      items: [
        successItem,
        retried
          ? { ...failedItem, status: "queued", error_code: null, attempts: 0, finished_at: null }
          : failedItem,
      ],
    };
  }

  await page.route("**/api/jobs**", async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    if (url.pathname === "/api/jobs" && request.method() === "GET") {
      await route.fulfill(jsonResponse({ items: [summary()] }));
      return;
    }
    if (url.pathname === `/api/jobs/${jobId}` && request.method() === "GET") {
      await route.fulfill(jsonResponse(detail()));
      return;
    }
    if (url.pathname === `/api/jobs/${jobId}/retry` && request.method() === "POST") {
      retried = true;
      retryCalled = true;
      await route.fulfill(jsonResponse(detail()));
      return;
    }
    await route.continue();
  });

  await page.goto("/jobs");
  await expect(page.getByText("部分完成", { exact: true }).first()).toBeVisible();
  await expect(page.getByText("错误代码：RuntimeError")).toBeVisible();
  await page.getByRole("button", { name: "重试失败项" }).click();

  await expect.poll(() => retryCalled).toBe(true);
  await expect(page.getByText("排队中", { exact: true }).first()).toBeVisible();
  await expect(page.getByRole("button", { name: "重试失败项" })).toHaveCount(0);
});
