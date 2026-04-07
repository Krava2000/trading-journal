export default function Logo({ size = 28, className = "" }: { size?: number; className?: string }) {
  return (
    <svg width={size} height={size} viewBox="0 0 80 80" fill="none" className={className}>
      <defs>
        <linearGradient id="logo-grad" x1="0" y1="0" x2="80" y2="80" gradientUnits="userSpaceOnUse">
          <stop stopColor="#2563eb"/>
          <stop offset="1" stopColor="#06b6d4"/>
        </linearGradient>
      </defs>
      <rect width="80" height="80" rx="18" fill="url(#logo-grad)"/>
      <rect x="16" y="12" width="48" height="56" rx="6" stroke="white" strokeWidth="3" fill="none"/>
      <line x1="28" y1="12" x2="28" y2="68" stroke="white" strokeWidth="2.5" opacity="0.9"/>
      {/* Chart line inside notebook */}
      <polyline points="34,52 40,42 46,46 52,32 58,36" stroke="white" strokeWidth="2.5" fill="none" strokeLinecap="round" strokeLinejoin="round" opacity="0.9"/>
      {/* Small candles */}
      <line x1="37" y1="48" x2="37" y2="38" stroke="white" strokeWidth="2" strokeLinecap="round" opacity="0.5"/>
      <line x1="43" y1="50" x2="43" y2="40" stroke="white" strokeWidth="2" strokeLinecap="round" opacity="0.5"/>
      <line x1="49" y1="44" x2="49" y2="30" stroke="white" strokeWidth="2" strokeLinecap="round" opacity="0.5"/>
      <line x1="55" y1="42" x2="55" y2="34" stroke="white" strokeWidth="2" strokeLinecap="round" opacity="0.5"/>
    </svg>
  );
}
