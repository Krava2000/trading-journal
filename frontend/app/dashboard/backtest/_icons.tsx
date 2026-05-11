// Custom SVGs for the drawing toolbar — lucide-react has no exact matches
// for these shapes (line with two anchor dots, fib retracement, wide
// rectangle). They consume ``currentColor`` so the toolbar's active/ghost
// button states tint them correctly without extra plumbing.

export function TrendlineIcon({ size = 16 }: { size?: number }) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
    >
      <line x1="5" y1="19" x2="19" y2="5" />
      <circle cx="4" cy="20" r="2" />
      <circle cx="20" cy="4" r="2" />
    </svg>
  );
}

export function HorizontalLineIcon({ size = 16 }: { size?: number }) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
    >
      <line x1="3" y1="12" x2="21" y2="12" />
      <circle cx="2" cy="12" r="1.5" />
      <circle cx="22" cy="12" r="1.5" />
    </svg>
  );
}

export function RectangleIcon({ size = 16 }: { size?: number }) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
    >
      <rect x="2" y="7" width="20" height="10" rx="1" />
    </svg>
  );
}

export function FibIcon({ size = 16 }: { size?: number }) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
    >
      <line x1="6" y1="5" x2="22" y2="5" />
      <line x1="6" y1="11" x2="22" y2="11" />
      <line x1="6" y1="17" x2="22" y2="17" />
      <circle cx="4" cy="5" r="1.5" />
      <circle cx="4" cy="11" r="1.5" />
      <circle cx="4" cy="17" r="1.5" />
    </svg>
  );
}
