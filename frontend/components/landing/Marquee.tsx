import type { CSSProperties, ReactNode } from "react";

// Infinite horizontal marquee: two identical tracks shifted by -100% give a
// seamless loop. Pauses on hover; edges fade out via a mask.
export default function Marquee({
  children,
  className = "",
  duration = "30s",
}: {
  children: ReactNode;
  className?: string;
  duration?: string;
}) {
  const mask =
    "linear-gradient(to right, transparent, black 12%, black 88%, transparent)";
  return (
    <div
      className={`group flex gap-10 overflow-hidden ${className}`}
      style={{ maskImage: mask, WebkitMaskImage: mask } as CSSProperties}
    >
      {[0, 1].map((i) => (
        <div
          key={i}
          aria-hidden={i === 1}
          className="dt-marquee-track flex min-w-full shrink-0 items-center justify-around gap-10 group-hover:[animation-play-state:paused]"
          style={{ animationDuration: duration }}
        >
          {children}
        </div>
      ))}
    </div>
  );
}
