"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import AnimatedCardGrid from "./AnimatedCardGrid.jsx";
import PageHero from "./PageHero.jsx";
import ResultCard from "./ResultCard.jsx";
import { apiJson } from "../lib/api.js";
import {
  BATCH_LIMITS,
  JOB_STATUS_LABELS,
  PII_TYPE_LABELS,
  TERMINAL_JOB_STATUSES,
  parseDelimitedInput,
  parseImportedText,
  summarizePii,
  validateBatch,
} from "../lib/text-utils.mjs";
import { textLab } from "../data/site.js";

const SAMPLE_TEXT = "今天的风很轻，适合把脑海里的想法慢慢写下来。";

function piiEntries(summary) {
  return Object.entries(summary ?? {}).filter(([, count]) => count > 0);
}

export default function TextLabView() {
  const [rawText, setRawText] = useState(SAMPLE_TEXT);
  const [importedItems, setImportedItems] = useState(null);
  const [preview, setPreview] = useState(null);
  const [previewing, setPreviewing] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");
  const [fileError, setFileError] = useState("");
  const [job, setJob] = useState(null);
  const idempotencyRef = useRef(null);
  const fileInputRef = useRef(null);

  const items = useMemo(
    () => importedItems ?? parseDelimitedInput(rawText),
    [importedItems, rawText],
  );
  const validation = useMemo(() => validateBatch(items), [items]);
  const isTerminal = job && TERMINAL_JOB_STATUSES.includes(job.status);
  const progressBase = job
    ? job.succeeded_items +
      job.failed_items +
      job.canceled_items
    : 0;
  const progress = job?.total_items
    ? Math.round((progressBase / job.total_items) * 100)
    : 0;

  useEffect(() => {
    if (!job || TERMINAL_JOB_STATUSES.includes(job.status)) return undefined;
    let active = true;
    const timer = window.setInterval(async () => {
      try {
        const next = await apiJson(`/api/jobs/${job.id}`);
        if (active) setJob(next);
      } catch (pollError) {
        if (active) setError(pollError.message);
      }
    }, 1000);
    return () => {
      active = false;
      window.clearInterval(timer);
    };
  }, [job?.id, job?.status]);

  function resetIdempotency() {
    idempotencyRef.current = null;
  }

  function handleTextChange(event) {
    setRawText(event.target.value);
    setImportedItems(null);
    setPreview(null);
    setError("");
    setFileError("");
    resetIdempotency();
  }

  async function handleFile(event) {
    const file = event.target.files?.[0];
    if (!file) return;
    setFileError("");
    setError("");
    try {
      const content = await file.text();
      const parsed = parseImportedText(file.name, content);
      if (!parsed.ok) {
        setFileError(parsed.errors.join("；"));
        setImportedItems(null);
        return;
      }
      setImportedItems(parsed.items);
      setRawText(parsed.items.join("\n"));
      setPreview(null);
      resetIdempotency();
    } catch {
      setFileError("文件读取失败，请确认文件为 UTF-8 编码的 TXT 或 CSV");
    } finally {
      if (fileInputRef.current) fileInputRef.current.value = "";
    }
  }

  async function handlePreview() {
    setError("");
    if (!validation.ok) {
      setError(validation.errors.join("；"));
      return;
    }
    setPreviewing(true);
    try {
      const results = await Promise.all(
        items.map((text) =>
          apiJson("/api/redactions/preview", {
            method: "POST",
            body: { text },
          }),
        ),
      );
      setPreview(results);
    } catch (previewError) {
      setError(previewError.message);
    } finally {
      setPreviewing(false);
    }
  }

  async function handleSubmit(event) {
    event.preventDefault();
    setError("");
    if (!validation.ok) {
      setError(validation.errors.join("；"));
      return;
    }
    setSubmitting(true);
    try {
      if (!idempotencyRef.current) {
        idempotencyRef.current = crypto.randomUUID();
      }
      const created = await apiJson("/api/jobs", {
        method: "POST",
        body: {
          idempotency_key: idempotencyRef.current,
          items: items.map((text, index) => ({
            client_ref: `item-${index + 1}`,
            text,
          })),
        },
      });
      setJob(created);
      setRawText("");
      setImportedItems(null);
      setPreview(null);
      resetIdempotency();
    } catch (submitError) {
      setError(submitError.message);
    } finally {
      setSubmitting(false);
    }
  }

  async function cancelCurrentJob() {
    if (!job || isTerminal) return;
    setError("");
    try {
      setJob(await apiJson(`/api/jobs/${job.id}/cancel`, { method: "POST" }));
    } catch (cancelError) {
      setError(cancelError.message);
    }
  }

  const previewSummary = preview ? summarizePii(preview.map((item) => item.pii_summary)) : [];
  const completedItems = (job?.items ?? []).filter(
    (item) => item.status === "succeeded",
  );

  return (
    <>
      <AnimatedCardGrid className="dashboard-grid">
        <PageHero title={textLab.heroTitle} subtitle={textLab.heroSubtitle} />

        <article className="panel panel-full lab-panel card">
          <div className="panel-heading panel-heading-row">
            <div>
              <p className="section-kicker">分析与脱敏</p>
              <h3>输入待分析文本</h3>
            </div>
            <span className="subtle-note">原始文本仅在请求内存中处理，不写入数据库</span>
          </div>
          <form className="lab-form" onSubmit={handleSubmit}>
            <div className="form-label-row">
              <label htmlFor="text-input">文本内容（每行一条）</label>
              <label className="file-button" htmlFor="batch-file">
                导入 TXT / CSV
              </label>
              <input
                ref={fileInputRef}
                id="batch-file"
                className="sr-only"
                type="file"
                accept=".txt,.csv,text/plain,text/csv"
                onChange={handleFile}
              />
            </div>
            <textarea
              id="text-input"
              rows="8"
              placeholder="每行输入一条中文文本，最多 50 条。"
              value={rawText}
              onChange={handleTextChange}
              aria-describedby="batch-count batch-validation"
            />
            <div className="form-meta">
              <p id="batch-count" className="lab-count">
                共 {items.length} 条，{validation.totalChars} 字
              </p>
              <p className="lab-count">
                单条 ≤ {BATCH_LIMITS.maxCharsPerItem} 字，单任务 ≤{" "}
                {BATCH_LIMITS.maxTotalChars} 字
              </p>
            </div>
            <p
              id="batch-validation"
              className={validation.ok ? "form-hint" : "lab-error"}
              aria-live="polite"
            >
              {validation.ok
                ? "输入长度符合限制。提交前可先预览脱敏结果。"
                : validation.errors.join("；")}
            </p>
            {fileError && (
              <p className="lab-error" role="alert">
                {fileError}
              </p>
            )}
            {error && (
              <p className="lab-error" role="alert">
                {error}
              </p>
            )}
            <div className="button-row">
              <button
                className="secondary-button"
                type="button"
                onClick={handlePreview}
                disabled={previewing || submitting || !validation.ok}
              >
                {previewing ? "正在脱敏预览…" : "脱敏预览"}
              </button>
              <button
                className="primary-button"
                type="submit"
                disabled={submitting || !validation.ok}
              >
                {submitting ? "正在创建任务…" : "脱敏并提交分析"}
              </button>
            </div>
          </form>
        </article>

        {preview && (
          <article className="panel panel-full card">
            <div className="panel-heading panel-heading-row">
              <div>
                <p className="section-kicker">仅预览，不入库</p>
                <h3>脱敏结果</h3>
              </div>
              <span className="subtle-note">
                规则版本 {preview[0]?.policy_version || "—"}
              </span>
            </div>
            {previewSummary.length > 0 && (
              <div className="pii-list preview-summary">
                {previewSummary.map((entry) => (
                  <span className="pii-badge" key={entry.type}>
                    {entry.label} × {entry.count}
                  </span>
                ))}
              </div>
            )}
            {previewSummary.length === 0 && (
              <p className="form-hint">未命中当前规则集中的敏感信息类型。</p>
            )}
            <ol className="preview-list">
              {preview.map((entry, index) => (
                <li key={`${index}-${entry.masked_text}`}>
                  <p>{entry.masked_text}</p>
                  <span className="item-row-foot">
                    {piiEntries(entry.pii_summary)
                      .map(
                        ([type, count]) =>
                          `${PII_TYPE_LABELS[type] ?? type} × ${count}`,
                      )
                      .join(" · ") || "未命中"}
                  </span>
                </li>
              ))}
            </ol>
          </article>
        )}

        {job && (
          <article className="panel panel-full card" aria-live="polite">
            <div className="panel-heading panel-heading-row">
              <div>
                <p className="section-kicker">当前任务</p>
                <h3>任务 {JOB_STATUS_LABELS[job.status] ?? job.status}</h3>
              </div>
              {!isTerminal && (
                <button
                  type="button"
                  className="ghost-button"
                  onClick={cancelCurrentJob}
                >
                  取消任务
                </button>
              )}
            </div>
            <div
              className="progress-track"
              role="progressbar"
              aria-valuemin="0"
              aria-valuemax="100"
              aria-valuenow={progress}
              aria-label="任务进度"
            >
              <span style={{ width: `${progress}%` }} />
            </div>
            <div className="job-counts">
              <span>总数 {job.total_items}</span>
              <span>排队 {job.queued_items}</span>
              <span>处理中 {job.processing_items}</span>
              <span>成功 {job.succeeded_items}</span>
              <span>失败 {job.failed_items}</span>
              <span>取消 {job.canceled_items}</span>
            </div>
            <p className="form-hint">
              任务保存在任务中心，可查看重试、取消和导出选项。
            </p>
          </article>
        )}
      </AnimatedCardGrid>

      {completedItems.length > 0 && (
        <section className="result-section" aria-label="分析结果">
          <div className="result-section-heading">
            <h2>最新结果</h2>
            <p>仅展示脱敏文本；完整结果可在任务中心导出。</p>
          </div>
          <div className="dashboard-grid">
            {completedItems.slice(0, 6).map((item) => (
              <ResultCard key={item.id} result={item} />
            ))}
          </div>
        </section>
      )}
    </>
  );
}
