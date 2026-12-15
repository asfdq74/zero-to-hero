import test from "node:test";
import assert from "node:assert/strict";
import {
  BATCH_LIMITS,
  buildQuery,
  formatLocalTime,
  labelTone,
  parseCsvFirstColumn,
  parseDelimitedInput,
  parseImportedText,
  summarizePii,
  validateBatch,
} from "../lib/text-utils.mjs";

test("parseDelimitedInput trims lines and removes blank entries", () => {
  assert.deepEqual(parseDelimitedInput(" 第一条 \n\n 第二条\r\n"), [
    "第一条",
    "第二条",
  ]);
});

test("parseCsvFirstColumn handles header, commas and quoted cells", () => {
  const csv = 'text,extra\n"今天很好,真的",a\n"他说""不错""",b\n';
  assert.deepEqual(parseCsvFirstColumn(csv), ["今天很好,真的", '他说"不错"']);
});

test("parseCsvFirstColumn keeps newlines inside quoted fields", () => {
  const csv = 'content,source\n"第一行\n第二行",x\n';
  assert.deepEqual(parseCsvFirstColumn(csv), ["第一行\n第二行"]);
});

test("parseImportedText uses CSV parser only for csv files", () => {
  assert.deepEqual(parseImportedText("notes.txt", "a,b\nc,d").items, [
    "a,b",
    "c,d",
  ]);
  assert.deepEqual(parseImportedText("notes.csv", "text,a\nhello,x").items, [
    "hello",
  ]);
});

test("validateBatch enforces item, length and total limits", () => {
  const empty = validateBatch([]);
  assert.equal(empty.ok, false);

  const tooMany = validateBatch(
    Array.from({ length: BATCH_LIMITS.maxItems + 1 }, () => "文本"),
  );
  assert.equal(tooMany.ok, false);
  assert.match(tooMany.errors.join(" "), /最多/);

  const tooLong = validateBatch(["字".repeat(BATCH_LIMITS.maxCharsPerItem + 1)]);
  assert.equal(tooLong.ok, false);
  assert.match(tooLong.errors.join(" "), /超过/);

  const valid = validateBatch(["今天很好", "明天也不错"]);
  assert.equal(valid.ok, true);
  assert.equal(valid.totalChars, 9);
});

test("summarizePii merges counts with display labels", () => {
  const result = summarizePii([
    { phone: 1, email: 2 },
    { phone: 2 },
    { secret_token: 0 },
  ]);
  assert.deepEqual(result, [
    { type: "phone", label: "手机号", count: 3 },
    { type: "email", label: "邮箱", count: 2 },
  ]);
});

test("buildQuery drops empty values and encodes input", () => {
  assert.equal(
    buildQuery({ q: "生活 & 天气", label: "", limit: 20, cursor: null }),
    "?q=%E7%94%9F%E6%B4%BB+%26+%E5%A4%A9%E6%B0%94&limit=20",
  );
});

test("labelTone maps known labels safely", () => {
  assert.equal(labelTone("偏积极"), "positive");
  assert.equal(labelTone("偏消极"), "negative");
  assert.equal(labelTone("中性"), "neutral");
  assert.equal(labelTone(undefined), "neutral");
});

test("formatLocalTime handles invalid input", () => {
  assert.equal(formatLocalTime(null), "—");
  assert.equal(formatLocalTime("not-a-date"), "—");
});
