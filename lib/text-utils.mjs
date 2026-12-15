export const BATCH_LIMITS = Object.freeze({
  maxItems: 50,
  maxCharsPerItem: 1000,
  maxTotalChars: 20000,
});

export const LABELS = Object.freeze(["偏积极", "中性", "偏消极"]);

export const PII_TYPE_LABELS = Object.freeze({
  secret_token: "密钥/令牌",
  id_card: "身份证",
  bank_card: "银行卡",
  phone: "手机号",
  email: "邮箱",
});

export const JOB_STATUS_LABELS = Object.freeze({
  queued: "排队中",
  running: "分析中",
  succeeded: "已完成",
  partial: "部分完成",
  failed: "失败",
  canceled: "已取消",
});

export const ITEM_STATUS_LABELS = Object.freeze({
  queued: "排队中",
  processing: "分析中",
  succeeded: "已完成",
  failed: "失败",
  canceled: "已取消",
});

export const TERMINAL_JOB_STATUSES = Object.freeze([
  "succeeded",
  "partial",
  "failed",
  "canceled",
]);

export function parseDelimitedInput(raw) {
  return String(raw ?? "")
    .split(/\r?\n/)
    .map((line) => line.trim())
    .filter(Boolean);
}

export function parseCsvFirstColumn(content) {
  const rows = [];
  let row = [];
  let field = "";
  let inQuotes = false;
  const text = String(content ?? "");

  for (let index = 0; index < text.length; index += 1) {
    const char = text[index];
    if (char === '"') {
      if (inQuotes && text[index + 1] === '"') {
        field += '"';
        index += 1;
      } else {
        inQuotes = !inQuotes;
      }
      continue;
    }
    if (char === "," && !inQuotes) {
      row.push(field);
      field = "";
      continue;
    }
    if ((char === "\n" || char === "\r") && !inQuotes) {
      if (char === "\r" && text[index + 1] === "\n") {
        index += 1;
      }
      row.push(field);
      rows.push(row);
      row = [];
      field = "";
      continue;
    }
    field += char;
  }
  if (field.length > 0 || row.length > 0) {
    row.push(field);
    rows.push(row);
  }

  const values = rows.map((cells) => (cells[0] ?? "").trim()).filter(Boolean);
  if (values.length > 0 && /^(text|content|文本|内容)$/i.test(values[0])) {
    values.shift();
  }
  return values;
}

export function parseImportedText(filename, content) {
  const lowerName = String(filename ?? "").toLowerCase();
  const items = lowerName.endsWith(".csv")
    ? parseCsvFirstColumn(content)
    : parseDelimitedInput(content);
  return { items, ...validateBatch(items) };
}

export function validateBatch(items, limits = BATCH_LIMITS) {
  const normalized = items.map((item) => String(item ?? "").trim());
  const errors = [];
  if (normalized.length === 0) {
    errors.push("至少输入一条文本");
  }
  if (normalized.length > limits.maxItems) {
    errors.push(`单个任务最多 ${limits.maxItems} 条文本`);
  }
  const tooLong = normalized.findIndex(
    (item) => item.length > limits.maxCharsPerItem,
  );
  if (tooLong >= 0) {
    errors.push(
      `第 ${tooLong + 1} 条超过 ${limits.maxCharsPerItem} 字限制`,
    );
  }
  const totalChars = normalized.reduce((sum, item) => sum + item.length, 0);
  if (totalChars > limits.maxTotalChars) {
    errors.push(`总字数不能超过 ${limits.maxTotalChars} 字`);
  }
  if (normalized.some((item) => item.length === 0)) {
    errors.push("文本内容不能为空");
  }
  return {
    ok: errors.length === 0,
    errors,
    items: normalized,
    totalChars,
  };
}

export function summarizePii(summaries) {
  const totals = {};
  for (const summary of summaries ?? []) {
    for (const [type, count] of Object.entries(summary ?? {})) {
      totals[type] = (totals[type] ?? 0) + Number(count);
    }
  }
  return Object.entries(totals)
    .filter(([, count]) => count > 0)
    .map(([type, count]) => ({
      type,
      label: PII_TYPE_LABELS[type] ?? type,
      count,
    }));
}

export function buildQuery(params) {
  const query = new URLSearchParams();
  for (const [key, value] of Object.entries(params ?? {})) {
    if (value !== undefined && value !== null && String(value).trim() !== "") {
      query.set(key, String(value));
    }
  }
  const serialized = query.toString();
  return serialized ? `?${serialized}` : "";
}

export function formatLocalTime(value) {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "—";
  return date.toLocaleString("zh-CN", {
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export function labelTone(label) {
  if (label === "偏积极") return "positive";
  if (label === "偏消极") return "negative";
  return "neutral";
}

export function formatMetricValue(value) {
  if (typeof value === "number") {
    return Number.isInteger(value) ? String(value) : value.toFixed(4);
  }
  if (typeof value === "object" && value !== null) {
    return JSON.stringify(value);
  }
  return String(value ?? "—");
}
