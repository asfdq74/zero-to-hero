"use client";

import { useEffect, useState } from "react";
import AnimatedCardGrid from "./AnimatedCardGrid.jsx";
import PageHero from "./PageHero.jsx";
import ItemRow from "./ItemRow.jsx";
import { apiJson } from "../lib/api.js";
import { LABELS, buildQuery } from "../lib/text-utils.mjs";

const PAGE_TITLE = "历史记录";
const PAGE_SUBTITLE = "筛选、回看或删除当前浏览器会话中的脱敏分析记录。";

export default function HistoryView() {
  const [items, setItems] = useState([]);
  const [nextCursor, setNextCursor] = useState(null);
  const [filters, setFilters] = useState({
    label: "",
    q: "",
    from: "",
    to: "",
  });
  const [loading, setLoading] = useState(true);
  const [loadingMore, setLoadingMore] = useState(false);
  const [error, setError] = useState("");

  async function fetchPage(cursor = null, append = false) {
    const query = buildQuery({
      ...filters,
      cursor,
      limit: 20,
    });
    const payload = await apiJson(`/api/history${query}`);
    setItems((current) =>
      append ? [...current, ...(payload.items ?? [])] : payload.items ?? [],
    );
    setNextCursor(payload.next_cursor ?? null);
  }

  useEffect(() => {
    let active = true;
    (async () => {
      try {
        const query = buildQuery({ limit: 20 });
        const payload = await apiJson(`/api/history${query}`);
        if (!active) return;
        setItems(payload.items ?? []);
        setNextCursor(payload.next_cursor ?? null);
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

  async function applyFilters(event) {
    event.preventDefault();
    setLoading(true);
    setError("");
    try {
      await fetchPage(null, false);
    } catch (filterError) {
      setError(filterError.message);
    } finally {
      setLoading(false);
    }
  }

  async function loadMore() {
    if (!nextCursor) return;
    setLoadingMore(true);
    setError("");
    try {
      await fetchPage(nextCursor, true);
    } catch (moreError) {
      setError(moreError.message);
    } finally {
      setLoadingMore(false);
    }
  }

  async function deleteItem(itemId) {
    if (!window.confirm("确认删除这条历史记录？删除后无法恢复。")) return;
    setError("");
    try {
      await apiJson(`/api/history/${itemId}`, { method: "DELETE" });
      setItems((current) => current.filter((item) => item.id !== itemId));
    } catch (deleteError) {
      setError(deleteError.message);
    }
  }

  async function clearHistory() {
    if (!window.confirm("确认清空当前会话的全部历史记录？删除后无法恢复。")) {
      return;
    }
    setError("");
    try {
      await apiJson("/api/history", { method: "DELETE" });
      setItems([]);
      setNextCursor(null);
    } catch (clearError) {
      setError(clearError.message);
    }
  }

  return (
    <AnimatedCardGrid className="dashboard-grid">
      <PageHero title={PAGE_TITLE} subtitle={PAGE_SUBTITLE} />

      <article className="panel panel-full card">
        <form className="filter-grid" onSubmit={applyFilters}>
          <div className="field">
            <label htmlFor="history-label">情感标签</label>
            <select
              id="history-label"
              value={filters.label}
              onChange={(event) =>
                setFilters((current) => ({
                  ...current,
                  label: event.target.value,
                }))
              }
            >
              <option value="">全部</option>
              {LABELS.map((label) => (
                <option key={label} value={label}>
                  {label}
                </option>
              ))}
            </select>
          </div>
          <div className="field field-grow">
            <label htmlFor="history-query">关键词（仅搜索脱敏文本）</label>
            <input
              id="history-query"
              type="search"
              value={filters.q}
              placeholder="例如：生活"
              onChange={(event) =>
                setFilters((current) => ({ ...current, q: event.target.value }))
              }
            />
          </div>
          <div className="field">
            <label htmlFor="history-from">开始日期</label>
            <input
              id="history-from"
              type="date"
              value={filters.from}
              onChange={(event) =>
                setFilters((current) => ({
                  ...current,
                  from: event.target.value,
                }))
              }
            />
          </div>
          <div className="field">
            <label htmlFor="history-to">结束日期</label>
            <input
              id="history-to"
              type="date"
              value={filters.to}
              onChange={(event) =>
                setFilters((current) => ({
                  ...current,
                  to: event.target.value,
                }))
              }
            />
          </div>
          <div className="filter-actions">
            <button type="submit" className="primary-button" disabled={loading}>
              {loading ? "查询中…" : "筛选"}
            </button>
            <button
              type="button"
              className="ghost-button danger"
              onClick={clearHistory}
              disabled={items.length === 0}
            >
              清空当前历史
            </button>
          </div>
        </form>
        {error && (
          <p className="lab-error" role="alert">
            {error}
          </p>
        )}
      </article>

      <article className="panel panel-full card">
        <div className="panel-heading panel-heading-row">
          <div>
            <p className="section-kicker">当前会话</p>
            <h3>脱敏记录</h3>
          </div>
          <span className="subtle-note">默认保留 30 天</span>
        </div>
        {loading && <p className="form-hint">正在加载历史记录…</p>}
        {!loading && items.length === 0 && (
          <p className="empty-state">当前筛选条件下没有记录。</p>
        )}
        <div className="history-grid">
          {items.map((item) => (
            <div className="history-card" key={item.id}>
              <ItemRow item={item} />
              <button
                type="button"
                className="ghost-button danger"
                onClick={() => deleteItem(item.id)}
              >
                删除
              </button>
            </div>
          ))}
        </div>
        {nextCursor && (
          <button
            type="button"
            className="secondary-button load-more"
            onClick={loadMore}
            disabled={loadingMore}
          >
            {loadingMore ? "正在加载…" : "加载更多"}
          </button>
        )}
      </article>
    </AnimatedCardGrid>
  );
}
