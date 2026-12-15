import { PII_TYPE_LABELS, formatLocalTime, labelTone } from "../lib/text-utils.mjs";

function piiEntries(summary) {
  return Object.entries(summary ?? {}).filter(([, count]) => count > 0);
}

export default function ItemRow({ item, compact = false }) {
  const tone = labelTone(item.label);
  const pii = piiEntries(item.pii_summary);

  return (
    <article className={`item-row${compact ? " item-row-compact" : ""}`}>
      <div className="item-row-head">
        <span className={`status-pill label-${tone}`}>{item.label ?? "待分析"}</span>
        {typeof item.score === "number" && (
          <span className="item-score">分数 {item.score}</span>
        )}
        {item.model_version && (
          <span className="item-model">{item.model_version}</span>
        )}
      </div>
      <p className="item-text">{item.text}</p>
      {item.pinyin && <p className="item-pinyin">{item.pinyin}</p>}
      <div className="item-row-foot">
        <span>{formatLocalTime(item.created_at)}</span>
        {pii.length > 0 && (
          <span className="pii-list" aria-label="脱敏命中类型">
            {pii.map(([type, count]) => (
              <span className="pii-badge" key={type}>
                {PII_TYPE_LABELS[type] ?? type} × {count}
              </span>
            ))}
          </span>
        )}
      </div>
    </article>
  );
}
