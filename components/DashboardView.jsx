"use client";

import { useEffect, useState } from "react";
import AnimatedCardGrid from "./AnimatedCardGrid.jsx";
import PageHero from "./PageHero.jsx";
import ItemRow from "./ItemRow.jsx";
import { apiJson } from "../lib/api.js";
import { buildQuery } from "../lib/text-utils.mjs";

const PAGE_TITLE = "个人看板";
const PAGE_SUBTITLE = "用聚合视角回看当前会话中的脱敏分析趋势。";

function percent(count, total) {
  if (!total) return "0%";
  return `${Math.round((count / total) * 100)}%`;
}

export default function DashboardView() {
  const [filters, setFilters] = useState({ from: "", to: "" });
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  async function load(range) {
    const query = buildQuery(range);
    return apiJson(`/api/dashboard${query}`);
  }

  useEffect(() => {
    let active = true;
    (async () => {
      try {
        const payload = await load({ from: "", to: "" });
        if (active) setData(payload);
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

  async function applyRange(event) {
    event.preventDefault();
    setLoading(true);
    setError("");
    try {
      setData(await load(filters));
    } catch (rangeError) {
      setError(rangeError.message);
    } finally {
      setLoading(false);
    }
  }

  const labels = data?.labels ?? { positive: 0, neutral: 0, negative: 0 };
  const maxTrend = Math.max(1, ...(data?.trend ?? []).map((point) => point.count));

  return (
    <AnimatedCardGrid className="dashboard-grid">
      <PageHero title={PAGE_TITLE} subtitle={PAGE_SUBTITLE} />

      <article className="panel panel-full card">
        <form className="filter-grid" onSubmit={applyRange}>
          <div className="field">
            <label htmlFor="dashboard-from">开始日期</label>
            <input
              id="dashboard-from"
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
            <label htmlFor="dashboard-to">结束日期</label>
            <input
              id="dashboard-to"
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
              {loading ? "加载中…" : "更新看板"}
            </button>
          </div>
        </form>
        {error && (
          <p className="lab-error" role="alert">
            {error}
          </p>
        )}
      </article>

      {data && (
        <>
          <article className="panel panel-half card">
            <p className="section-kicker">总览</p>
            <div className="metric-grid">
              <div className="metric-card">
                <span>已分析文本</span>
                <strong>{data.total}</strong>
              </div>
              <div className="metric-card">
                <span>用户反馈</span>
                <strong>{data.feedback_total}</strong>
                <small>{data.feedback_correct} 条认为判断正确</small>
              </div>
            </div>
            <p className="form-hint">
              用户反馈是主动选择的结果，不等同于模型整体准确率。
            </p>
          </article>

          <article className="panel panel-half card">
            <p className="section-kicker">情感分布</p>
            <div className="distribution-list">
              {[
                ["偏积极", labels.positive, "positive"],
                ["中性", labels.neutral, "neutral"],
                ["偏消极", labels.negative, "negative"],
              ].map(([label, count, tone]) => (
                <div className="distribution-row" key={label}>
                  <div className="distribution-label">
                    <span>{label}</span>
                    <strong>
                      {count} · {percent(count, data.total)}
                    </strong>
                  </div>
                  <div className={`bar-track bar-${tone}`}>
                    <span style={{ width: percent(count, data.total) }} />
                  </div>
                </div>
              ))}
            </div>
          </article>

          <article className="panel panel-full card">
            <div className="panel-heading panel-heading-row">
              <div>
                <p className="section-kicker">时间趋势</p>
                <h3>每日分析量</h3>
              </div>
              <span className="subtle-note">按 UTC 日期聚合，空区间不补零</span>
            </div>
            {data.trend.length === 0 ? (
              <p className="empty-state">所选范围内暂无分析数据。</p>
            ) : (
              <div className="trend-chart" role="img" aria-label="每日分析量柱状图">
                {data.trend.map((point) => (
                  <div className="trend-column" key={point.day}>
                    <span className="trend-value">{point.count}</span>
                    <div
                      className="trend-bar"
                      style={{
                        height: `${Math.max(6, Math.round((point.count / maxTrend) * 120))}px`,
                      }}
                    />
                    <span className="trend-day">{point.day.slice(5)}</span>
                  </div>
                ))}
              </div>
            )}
          </article>

          <article className="panel panel-half card">
            <div className="panel-heading">
              <p className="section-kicker">代表文本</p>
              <h3>积极分数较高</h3>
            </div>
            <div className="item-stack">
              {data.representative_high.length === 0 && (
                <p className="empty-state">暂无已完成的脱敏文本。</p>
              )}
              {data.representative_high.map((item) => (
                <ItemRow item={item} compact key={item.id} />
              ))}
            </div>
          </article>

          <article className="panel panel-half card">
            <div className="panel-heading">
              <p className="section-kicker">代表文本</p>
              <h3>积极分数较低</h3>
            </div>
            <div className="item-stack">
              {data.representative_low.length === 0 && (
                <p className="empty-state">暂无已完成的脱敏文本。</p>
              )}
              {data.representative_low.map((item) => (
                <ItemRow item={item} compact key={item.id} />
              ))}
            </div>
          </article>
        </>
      )}
    </AnimatedCardGrid>
  );
}
