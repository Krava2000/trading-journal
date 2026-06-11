import { useId } from "react";

// Chart-paper grid background with a few cells slowly lighting up.
// Square positions are fixed (no Math.random) so SSR and client match.
const SQUARES: [number, number][] = [
  [4, 1],
  [9, 3],
  [14, 2],
  [6, 5],
  [12, 6],
  [2, 7],
  [16, 4],
  [8, 8],
  [18, 6],
  [11, 1],
];

const SIZE = 56;

export default function GridPattern({ className = "" }: { className?: string }) {
  const id = useId();
  return (
    <svg
      aria-hidden
      className={`pointer-events-none absolute inset-0 h-full w-full ${className}`}
    >
      <defs>
        <pattern id={id} width={SIZE} height={SIZE} patternUnits="userSpaceOnUse">
          <path
            d={`M ${SIZE} 0 L 0 0 0 ${SIZE}`}
            fill="none"
            stroke="currentColor"
            strokeWidth="1"
          />
        </pattern>
      </defs>
      <rect width="100%" height="100%" fill={`url(#${id})`} />
      {SQUARES.map(([x, y], i) => (
        <rect
          key={i}
          className="dt-grid-square fill-blue-500/10"
          style={{ animationDelay: `${i * 0.9}s` }}
          width={SIZE - 1}
          height={SIZE - 1}
          x={x * SIZE + 0.5}
          y={y * SIZE + 0.5}
        />
      ))}
    </svg>
  );
}
