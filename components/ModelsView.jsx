"use client";

import { useEffect, useState } from "react";
import AnimatedCardGrid from "./AnimatedCardGrid.jsx";
import PageHero from "./PageHero.jsx";
import { apiJson } from "../lib/api.js";
import { formatLocalTime, formatMetricValue } from "../lib/text-utils.mjs";

const PAGE_TITLE = "模型评测";
const PAGE_SUBTITLE = "查看当前启用的模型版本、离线评测指标与用户反馈统计。";

const BACKEND_LABELS = {
  snownlp: "SnowNLP 基线",
  char_nb: "字符 N-gram 朴素贝叶斯",
  char_linear: "字符 N-gram 哈希逻辑回归",
};

export default function ModelsView() {
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  useEffect(() => {
    let active = true;
    (async () => {
      try {
        const payload = await apiJson("/api/models");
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

  return (
    <AnimatedCardGrid className="dashboard-grid">
      <PageHero title={PAGE_TITLE} subtitle={PAGE_SUBTITLE} />

      {error && (
        <article className="panel panel-full card">
          <p className="lab-error" role="alert">
            {error}
          </p>
        </article>
      )}

      {loading && (
        <article className="panel panel-full card">
          <p className="form-hint">正在读取模型版本…</p>
        </article>
      )}

      {data && (
        <>
          <article className="panel panel-full card">
            <div className="panel-heading panel-heading-row">
              <div>
                <p className="section-kicker">当前生效</p>
                <h3>{data.active_version}</h3>
              </div>
              <span className="status-pill label-positive">active</span>
            </div>
            <div className="metric-grid">
              <div className="metric-card">
                <span>当前会话反馈总数</span>
                <strong>{data.feedback_total}</strong>
              </div>
              <div className="metric-card">
                <span>标记为判断正确</span>
                <strong>{data.feedback_correct}</strong>
              </div>
            </div>
            <p className="form-hint">
              反馈由用户主动提交，仅作为后续评测候选信号，不代表随机抽样准确率，也不自动用于训练。
            </p>
          </article>

          <div className="dashboard-grid full-span-grid">
            {data.versions.map((model) => {
              const metrics = Object.entries(model.metrics ?? {});
              return (
                <article className="panel panel-half card" key={model.version}>
                  <div className="panel-heading panel-heading-row">
                    <div>
                      <p className="section-kicker">
                        {BACKEND_LABELS[model.backend] ?? model.backend}
                      </p>
                      <h3>{model.display_name}</h3>
                    </div>
                    {model.active && (
                      <span className="status-pill label-positive">当前启用</span>
                    )}
                  </div>
                  <dl className="model-meta">
                    <div>
                      <dt>版本</dt>
                      <dd>{model.version}</dd>
                    </div>
                    <div>
                      <dt>后端</dt>
                      <dd>{model.backend}</dd>
                    </div>
                    <div>
                      <dt>制品校验</dt>
                      <dd>
                        {model.artifact_sha256
                          ? `${model.artifact_sha256.slice(0, 12)}…`
                          : "由安装包提供"}
                      </dd>
                    </div>
                    <div>
                      <dt>创建时间</dt>
                      <dd>{formatLocalTime(model.created_at)}</dd>
                    </div>
                  </dl>
                  {metrics.length > 0 ? (
                    <dl className="metric-list">
                      {metrics.map(([key, value]) => (
                        <div key={key}>
                          <dt>{key}</dt>
                          <dd>{formatMetricValue(value)}</dd>
                        </div>
                      ))}
                    </dl>
                  ) : (
                    <p className="notice-box">
                      尚未完成固定语料评测。当前只展示可用版本信息，不编造准确率或性能指标。
                    </p>
                  )}
                </article>
              );
            })}
          </div>
        </>
      )}
    </AnimatedCardGrid>
  );
}
