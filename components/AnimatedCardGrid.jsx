"use client";

import { useEffect, useRef } from "react";
import { animate, stagger } from "animejs";

export default function AnimatedCardGrid({ className, children }) {
  const ref = useRef(null);

  useEffect(() => {
    const cards = ref.current?.querySelectorAll(".card");
    if (!cards || cards.length === 0) return;
    const reduceMotion = window.matchMedia?.(
      "(prefers-reduced-motion: reduce)",
    ).matches;
    if (reduceMotion) {
      cards.forEach((card) => {
        card.style.opacity = "1";
        card.style.transform = "none";
      });
      return;
    }
    cards.forEach((card) => {
      card.style.opacity = "0";
      card.style.transform = "translateY(24px)";
    });
    animate(cards, {
      opacity: [0, 1],
      translateY: [24, 0],
      delay: stagger(120),
      duration: 700,
      ease: "outBack",
    });
  }, []);

  return (
    <section ref={ref} className={className}>
      {children}
    </section>
  );
}
