"use client";
import { m } from "motion/react";
import type { ReactNode } from "react";

// Scroll-reveal wrapper: fades the children up once when they enter the
// viewport. Always a wrapper element, so children keep their own opacity
// and transform classes untouched.
export default function Reveal({
  children,
  className,
  delay = 0,
  y = 24,
}: {
  children: ReactNode;
  className?: string;
  delay?: number;
  y?: number;
}) {
  return (
    <m.div
      className={className}
      initial={{ opacity: 0, y }}
      whileInView={{ opacity: 1, y: 0 }}
      viewport={{ once: true, margin: "0px 0px -80px 0px" }}
      transition={{ duration: 0.55, delay, ease: [0.21, 0.47, 0.32, 0.98] }}
    >
      {children}
    </m.div>
  );
}
