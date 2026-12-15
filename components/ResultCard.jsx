"use client";

import { useEffect, useRef, useState } from "react";
import { animate, scrambleText } from "animejs";
import { apiJson } from "../lib/api.js";
import { LABELS, PII_TYPE_LABELS, labelTone } from "../lib/text-utils.mjs";

function piiEntries(summary) {
  return Object.entries(summary ?? {}).filter(([, count]) => count > 0);
}

function FeedbackButtons({ itemId }) {
  const [state, setState] = useState("idle");
  const [showCorrections, setShowCorrections] = useState(false);
  const [message, setMessage] = useState("");

  async function submit(payload) {
    setState("submitting");
    setMessage("");
    try {
      await apiJson(`/api/analyses/${itemId}/feedback`, {
        method: "POST",
        body: payload,
      });
      setState("done");
      setShowCorrections(false);
      setMessage("感谢反馈，已记录。");
    } catch (error) {
      setState("idle");
      setMessage(error.message || "反馈提交失败");
    }
  }

  if (state === "done") {
    return (
      <p className="feedback-message" role="status">
        {message}
      </p>
    );
  }

  return (
    <div className="feedback-area">
      <span>这个判断准确吗？</span>
      <div className="feedback-actions">
        <button
          type="button"
          className="mini-button"
          disabled={state === "submitting"}
          onClick={() => submit({ is_correct: true })}
        >
          正确
        </button>
        <button
          type="button"
          className="mini-button"
          disabled={state === "submitting"}
          onClick={() => setShowCorrections((value) => !value)}
        >
          不准确
        </button>
      </div>
      {showCorrections && (
        <div className="feedback-corrections" aria-label="选择正确标签">
          {LABELS.map((label) => (
            <button
              type="button"
              className="mini-button"
              key={label}
              disabled={state === "submitting"}
              onClick={() =>
                submit({ is_correct: false, corrected_label: label })
              }
            >
              {label}
            </button>
          ))}
        </div>
      )}
      {message && (
        <p className="feedback-message error" role="alert">
          {message}
        </p>
      )}
    </div>
  );
}

export default function ResultCard({ result }) {
  const cardRef = useRef(null);
  const scoreRef = useRef(null);
  const tone = labelTone(result.label);
  const pii = piiEntries(result.pii_summary);

  useEffect(() => {
    if (!cardRef.current || !result?.id) return;
    const reduceMotion = window.matchMedia?.(
      "(prefers-reduced-motion: reduce)",
    ).matches;
    if (reduceMotion) return;
    animate(cardRef.current, {
      opacity: [0, 1],
      translateY: [18, 0],
      duration: 500,
      ease: "outCubic",
    });
    if (scoreRef.current && typeof result.score === "number") {
      animate(scoreRef.current, {
        innerHTML: scrambleText({ chars: "0-9." }),
        duration: 900,
      });
    }
  }, [result?.id]);

  return (
    <article
      ref={cardRef}
      className="panel panel-half lab-panel result-panel card"
    >
      <div className="panel-heading panel-heading-row">
        <div>
          <p className="section-kicker">分析结果</p>
          <h3>脱敏文本分析</h3>
        </div>
        <span className={`status-pill label-${tone}`}>{result.label}</span>
      </div>
      <div className="result-stack">
        <div className="result-item">
          <span>脱敏文本</span>
          <p>{result.text}</p>
        </div>
        <div className="result-item">
          <span>带声调拼音</span>
          <p>{result.pinyin || "—"}</p>
        </div>
        <div className="result-grid">
          <div className="result-badge">
            <span>情感分数</span>
            <strong data-score ref={scoreRef}>
              {result.score}
            </strong>
          </div>
          <div className="result-badge">
            <span>模型版本</span>
            <strong className="model-version-value">
              {result.model_version || "—"}
            </strong>
          </div>
        </div>
        {pii.length > 0 && (
          <div className="pii-list">
            {pii.map(([type, count]) => (
              <span className="pii-badge" key={type}>
                已脱敏：{PII_TYPE_LABELS[type] ?? type} × {count}
              </span>
            ))}
          </div>
        )}
        <FeedbackButtons itemId={result.id} />
      </div>
    </article>
  );
}
