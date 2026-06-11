"use client";

import { m, useScroll, useSpring } from "motion/react";

// Thin scroll-progress bar pinned above the fixed nav. Shared by the landing
// page and blog articles. Requires a LazyMotion provider up the tree.
export default function ReadingProgress() {
  const { scrollYProgress } = useScroll();
  const scaleX = useSpring(scrollYProgress, { stiffness: 220, damping: 36 });
  return (
    <m.div
      style={{ scaleX }}
      className="fixed top-0 left-0 right-0 h-[2px] origin-left z-[60] bg-gradient-to-r from-blue-500 to-violet-500"
    />
  );
}
