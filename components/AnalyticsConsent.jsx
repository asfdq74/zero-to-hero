"use client";

import Script from "next/script";
import { useEffect, useState } from "react";

const STORAGE_KEY = "textlab_analytics_consent";

export default function AnalyticsConsent({ measurementId }) {
  const [consent, setConsent] = useState("pending");

  useEffect(() => {
    if (!measurementId) return;
    const stored = window.localStorage.getItem(STORAGE_KEY);
    if (stored === "granted" || stored === "denied") {
      setConsent(stored);
    }
  }, [measurementId]);

  if (!measurementId) return null;

  function choose(value) {
    window.localStorage.setItem(STORAGE_KEY, value);
    setConsent(value);
  }

  return (
    <>
      {consent === "granted" && (
        <>
          <Script
            src={`https://www.googletagmanager.com/gtag/js?id=${measurementId}`}
            strategy="afterInteractive"
          />
          <Script id="google-analytics" strategy="afterInteractive">
            {`window.dataLayer = window.dataLayer || [];
function gtag(){dataLayer.push(arguments);}
gtag('js', new Date());
gtag('config', '${measurementId}');`}
          </Script>
        </>
      )}
      {consent === "pending" && (
        <aside className="consent-banner" aria-label="统计授权">
          <p>是否允许匿名访问统计？不会上传你输入或分析的文本。</p>
          <div className="consent-actions">
            <button type="button" onClick={() => choose("granted")}>
              允许
            </button>
            <button type="button" onClick={() => choose("denied")}>
              拒绝
            </button>
          </div>
        </aside>
      )}
    </>
  );
}
