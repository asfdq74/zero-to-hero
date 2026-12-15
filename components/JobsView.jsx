"use client";

import { useEffect, useState } from "react";
import AnimatedCardGrid from "./AnimatedCardGrid.jsx";
import PageHero from "./PageHero.jsx";
import ItemRow from "./ItemRow.jsx";
import { apiDownload, apiJson } from "../lib/api.js";
import {
  ITEM_STATUS_LABELS,
  JOB_STATUS_LABELS,
  TERMINAL_JOB_STATUSES,
  formatLocalTime,
} from "../lib/text-utils.mjs";

const PAGE_TITLE = "任务中心";
const PAGE_SUBTITLE = "查看批量分析进度，处理失败项并导出脱敏结果。";

export default function JobsView() {
  const [jobs, setJobs] = useState([]);
  const [selectedId, setSelectedId] = useState(null);
  const [detail, setDetail] = useState(null);
  const [loading, setLoading] = useState(true);
  const [busyAction, setBusyAction] = useState("");
  const [error, setError] = useState("");

  async function loadList() {
    const payload = await apiJson("/api/jobs?limit=20");
    setJobs(payload.items ?? []);
    return payload.items ?? [];
  }

  async function loadDetail(jobId) {
    if (!jobId) return null;
    const payload = await apiJson(`/api/jobs/${jobId}`);
    setDetail(payload);
    return payload;
  }

  useEffect(() => {
    let active = true;
    (async () => {
      try {
        const items = await loadList();
        if (!active) return;
        if (items.length > 0) {
          setSelectedId(items[0].id);
          await loadDetail(items[0].id);
        }
      } catch (loadError) {
        if (active) setError(loadError.message);
      } finally {
        if (active) setLoading(false);
      }
    })();
    return () => {
      active = false;
    };
  }, []);

  const hasActiveJob =
    jobs.some((job) => !TERMINAL_JOB_STATUSES.includes(job.status)) ||
    (detail && !TERMINAL_JOB_STATUSES.includes(detail.status));

  useEffect(() => {
    if (!hasActiveJob) return undefined;
    let active = true;
    const timer = window.setInterval(async () => {
      try {
        const items = await loadList();
        if (!active) return;
        if (selectedId) {
          const stillExists = items.find((job) => job.id === selectedId);
          if (stillExists) await loadDetail(selectedId);
        }
      } catch (pollError) {
        if (active) setError(pollError.message);
      }
    }, 2000);
    return () => {
      active = false;
      window.clearInterval(timer);
    };
  }, [hasActiveJob, selectedId]);

  async function selectJob(jobId) {
    setSelectedId(jobId);
    setError("");
    try {
      await loadDetail(jobId);
    } catch (loadError) {
      setError(loadError.message);
    }
  }

  async function refresh() {
    setError("");
    try {
      const items = await loadList();
      if (selectedId && items.some((job) => job.id === selectedId)) {
        await loadDetail(selectedId);
      } else if (items.length > 0) {
        setSelectedId(items[0].id);
        await loadDetail(items[0].id);
      } else {
        setSelectedId(null);
        setDetail(null);
      }
    } catch (refreshError) {
      setError(refreshError.message);
    }
  }

  async function cancelSelected() {
    if (!detail) return;
    setBusyAction("cancel");
    setError("");
    try {
      const updated = await apiJson(`/api/jobs/${detail.id}/cancel`, {
        method: "POST",
      });
      setDetail(updated);
      await loadList();
    } catch (actionError) {
      setError(actionError.message);
    } finally {
      setBusyAction("");
    }
  }

  async function retrySelected() {
    if (!detail) return;
    setBusyAction("retry");
    setError("");
    try {
      const updated = await apiJson(`/api/jobs/${detail.id}/retry`, {
        method: "POST",
      });
      setDetail(updated);
      await loadList();
    } catch (actionError) {
      setError(actionError.message);
    } finally {
      setBusyAction("");
    }
  }

  async function exportSelected(format) {
    if (!detail) return;
    setBusyAction(`export-${format}`);
    setError("");
    try {
      await apiDownload(
        `/api/jobs/${detail.id}/export?format=${format}`,
        `textlab-job-${detail.id}.${format}`,
      );
    } catch (exportError) {
      setError(exportError.message);
    } finally {
      setBusyAction("");
    }
  }

  const canCancel = detail && ["queued", "running"].includes(detail.status);
  const canRetry =
    detail &&
    detail.failed_items > 0 &&
    detail.status !== "running";

  return (
    <AnimatedCardGrid className="dashboard-grid">
      <PageHero title={PAGE_TITLE} subtitle={PAGE_SUBTITLE} />

      <article className="panel panel-full card">
        <div className="panel-heading panel-heading-row">
          <div>
            <p className="section-kicker">最近 20 个任务</p>
            <h3>批量任务</h3>
          </div>
          <button type="button" className="ghost-button" onClick={refresh}>
            刷新
          </button>
        </div>
        {error && (
          <p className="lab-error" role="alert">
            {error}
          </p>
        )}
        {loading && <p className="form-hint">正在加载任务…</p>}
        {!loading && jobs.length === 0 && (
          <p className="empty-state">
            还没有任务。前往工作台提交一段文本后，这里会显示处理进度。
          </p>
        )}
        {jobs.length > 0 && (
          <div className="job-list">
            {jobs.map((job) => (
              <button
                type="button"
                key={job.id}
                className={`job-list-row${selectedId === job.id ? " active" : ""}`}
                onClick={() => selectJob(job.id)}
              >
                <span className="job-list-main">
                  <strong>任务 …{String(job.id).slice(-8)}</strong>
                  <span>{formatLocalTime(job.created_at)}</span>
                </span>
                <span className="job-list-metrics">
                  <span className={`status-pill status-${job.status}`}>
                    {JOB_STATUS_LABELS[job.status] ?? job.status}
                  </span>
                  <span>
                    {job.succeeded_items}/{job.total_items} 成功
                  </span>
                </span>
              </button>
            ))}
          </div>
        )}
      </article>

      {detail && (
        <article className="panel panel-full card">
          <div className="panel-heading panel-heading-row">
            <div>
              <p className="section-kicker">任务详情</p>
              <h3>…{String(detail.id).slice(-8)}</h3>
            </div>
            <div className="button-row compact">
              {canCancel && (
                <button
                  type="button"
                  className="ghost-button"
                  disabled={busyAction === "cancel"}
                  onClick={cancelSelected}
                >
                  {busyAction === "cancel" ? "正在取消…" : "取消任务"}
                </button>
              )}
              {canRetry && (
                <button
                  type="button"
                  className="ghost-button"
                  disabled={busyAction === "retry"}
                  onClick={retrySelected}
                >
                  {busyAction === "retry" ? "正在重试…" : "重试失败项"}
                </button>
              )}
              {detail.succeeded_items > 0 && (
                <>
                  <button
                    type="button"
                    className="ghost-button"
                    disabled={busyAction === "export-csv"}
                    onClick={() => exportSelected("csv")}
                  >
                    导出 CSV
                  </button>
                  <button
                    type="button"
                    className="ghost-button"
                    disabled={busyAction === "export-json"}
                    onClick={() => exportSelected("json")}
                  >
                    导出 JSON
                  </button>
                </>
              )}
            </div>
          </div>
          <div className="job-counts">
            <span>总数 {detail.total_items}</span>
            <span>排队 {detail.queued_items}</span>
            <span>处理中 {detail.processing_items}</span>
            <span>成功 {detail.succeeded_items}</span>
            <span>失败 {detail.failed_items}</span>
            <span>取消 {detail.canceled_items}</span>
          </div>
          <div className="detail-items">
            {detail.items.map((item) => (
              <div className="detail-item" key={item.id}>
                {item.status === "succeeded" ? (
                  <ItemRow item={item} />
                ) : (
                  <div className="pending-item">
                    <div className="item-row-head">
                      <span className={`status-pill status-${item.status}`}>
                        {ITEM_STATUS_LABELS[item.status] ?? item.status}
                      </span>
                      <span className="item-model">
                        {item.client_ref || `#${item.position + 1}`}
                      </span>
                    </div>
                    <p className="item-text">{item.text}</p>
                    {item.error_code && (
                      <p className="lab-error">错误代码：{item.error_code}</p>
                    )}
                  </div>
                )}
              </div>
            ))}
          </div>
        </article>
      )}
    </AnimatedCardGrid>
  );
}
