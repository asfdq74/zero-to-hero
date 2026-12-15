"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import Nav from "./Nav.jsx";
import AnimatedCardGrid from "./AnimatedCardGrid.jsx";
import { apiJson } from "../lib/api.js";
import { home } from "../data/site.js";

export default function HomeView() {
  const [data, setData] = useState(home);

  useEffect(() => {
    let active = true;
    async function loadProfile() {
      try {
        const profile = await apiJson("/api/profile");
        if (active && profile?.heroTitle === home.heroTitle) {
          setData({
            ...home,
            ...profile,
            primaryAction: profile.primaryAction ?? home.primaryAction,
            secondaryAction: profile.secondaryAction ?? home.secondaryAction,
            highlights: profile.highlights ?? home.highlights,
            capabilities: profile.capabilities ?? home.capabilities,
            workflow: profile.workflow ?? home.workflow,
            privacyBoundary: profile.privacyBoundary ?? home.privacyBoundary,
            closing: profile.closing ?? home.closing,
          });
        }
      } catch (error) {
        // Keep the local fallback content when the API is unavailable.
        if (process.env.NODE_ENV !== "production") {
          console.warn("Profile API unavailable, using local homepage data.");
        }
      }
    }
    loadProfile();
    return () => {
      active = false;
    };
  }, []);

  const capabilities = data.capabilities ?? home.capabilities;
  const workflow = data.workflow ?? home.workflow;
  const privacy = data.privacyBoundary ?? home.privacyBoundary;
  const closing = data.closing ?? home.closing;

  return (
    <AnimatedCardGrid className="dashboard-grid">
      <article className="hero-stage home-hero panel-full">
        <Nav />
        <div className="home-hero-copy">
          <p className="home-eyebrow">{data.heroEyebrow}</p>
          <h1 className="hero-display">{data.heroTitle}</h1>
          <p className="hero-subtitle">{data.heroSubtitle}</p>
          <div className="home-hero-actions">
            <Link
              className="primary-button home-primary-button"
              href={data.primaryAction.href}
            >
              {data.primaryAction.label}
              <span aria-hidden="true">→</span>
            </Link>
            <Link
              className="secondary-button home-secondary-button"
              href={data.secondaryAction.href}
            >
              {data.secondaryAction.label}
            </Link>
          </div>
          <div className="home-highlights" aria-label="工作台约束">
            {(data.highlights ?? home.highlights).map((item) => (
              <div className="home-highlight" key={item.label}>
                <strong>{item.value}</strong>
                <span>{item.label}</span>
              </div>
            ))}
          </div>
        </div>
      </article>

      <article className="panel panel-full card home-capabilities-panel">
        <div className="home-section-heading">
          <div>
            <p className="section-kicker">核心能力</p>
            <h2>一条完整、可解释的中文文本分析链路</h2>
          </div>
          <p>从输入、处理到沉淀和模型追踪，每一环都保留清晰边界。</p>
        </div>
        <div className="home-capability-grid">
          {capabilities.map((item) => (
            <Link className="home-capability" href={item.href} key={item.index}>
              <span className="home-capability-index">{item.index}</span>
              <h3>{item.title}</h3>
              <p>{item.description}</p>
              <span className="home-capability-action">
                {item.action} <span aria-hidden="true">↗</span>
              </span>
            </Link>
          ))}
        </div>
      </article>

      <article className="panel panel-half card home-workflow-panel">
        <p className="section-kicker">工作流程</p>
        <h2>先脱敏，再进入后台任务</h2>
        <ol className="home-workflow-list">
          {workflow.map((item) => (
            <li className="home-workflow-step" key={item.step}>
              <span className="home-step-number">{item.step}</span>
              <div>
                <h3>{item.title}</h3>
                <p>{item.detail}</p>
              </div>
            </li>
          ))}
        </ol>
      </article>

      <article className="panel panel-half card home-privacy-panel">
        <p className="section-kicker">{privacy.kicker}</p>
        <h2>{privacy.title}</h2>
        <p className="home-privacy-copy">{privacy.copy}</p>
        <ul className="home-privacy-list">
          {privacy.items.map((item) => (
            <li key={item}>{item}</li>
          ))}
        </ul>
        <div className="home-privacy-links">
          <Link href="/history">管理历史</Link>
          <Link href="/models">查看模型说明</Link>
        </div>
      </article>

      <article className="panel panel-full card home-closing-panel">
        <div>
          <p className="section-kicker">{closing.kicker}</p>
          <h2>{closing.title}</h2>
          <p>{closing.copy}</p>
        </div>
        <div className="home-closing-actions">
          <Link className="primary-button home-primary-button" href="/text-lab">
            去分析一段文本
          </Link>
          <Link className="secondary-button home-secondary-button" href={closing.href}>
            {closing.action}
          </Link>
        </div>
      </article>
    </AnimatedCardGrid>
  );
}
