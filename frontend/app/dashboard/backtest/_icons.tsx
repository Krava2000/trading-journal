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

// Long / Short toolbar icons. Filled directional arrow with a base line —
// reads as "buy at price" / "sell at price" the moment a trader sees it.
// Buttons tint via ``text-green-600`` / ``text-red-600``, so we use
// ``currentColor`` for stroke + fill.
export function LongIcon({ size = 16 }: { size?: number }) {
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
      <line x1="4" y1="20" x2="20" y2="20" />
      <path d="M12 20 L12 6" />
      <path d="M6 12 L12 6 L18 12 Z" fill="currentColor" />
    </svg>
  );
}

export function ShortIcon({ size = 16 }: { size?: number }) {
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
      <line x1="4" y1="4" x2="20" y2="4" />
      <path d="M12 4 L12 18" />
      <path d="M6 12 L12 18 L18 12 Z" fill="currentColor" />
    </svg>
  );
}

// Fixed-range volume profile — vertical bracket on the left + horizontal
// bars of varying length emanating right, evoking the histogram. The
// brackets read as "this is a ranged tool" (two time anchors) at a glance.
export function VolumeProfileIcon({ size = 16 }: { size?: number }) {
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
      {/* Left bracket = the range's anchor edge */}
      <path d="M4 3 L4 21" />
      <path d="M3 3 L7 3" />
      <path d="M3 21 L7 21" />
      {/* Histogram bars of varying length — different widths suggest
          a non-uniform volume distribution. */}
      <line x1="6" y1="6"  x2="13" y2="6" />
      <line x1="6" y1="9"  x2="17" y2="9" />
      <line x1="6" y1="12" x2="20" y2="12" />
      <line x1="6" y1="15" x2="15" y2="15" />
      <line x1="6" y1="18" x2="11" y2="18" />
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
