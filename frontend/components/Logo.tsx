export default function Logo({ size = 28, className = "" }: { size?: number; className?: string }) {
  return (
    <svg width={size} height={size} viewBox="0 0 80 80" fill="none" className={className}>
      <defs>
        <linearGradient id="logo-bg" x1="0" y1="0" x2="80" y2="80" gradientUnits="userSpaceOnUse">
          <stop stopColor="#4338ca"/><stop offset="1" stopColor="#0ea5e9"/>
        </linearGradient>
        <filter id="logo-blur">
          <feGaussianBlur stdDeviation="1.5"/>
        </filter>
      </defs>
      <rect width="80" height="80" rx="18" fill="url(#logo-bg)"/>
      <circle cx="28" cy="56" r="20" fill="#a78bfa" opacity="0.3" filter="url(#logo-blur)"/>
      <circle cx="58" cy="24" r="16" fill="#22d3ee" opacity="0.25" filter="url(#logo-blur)"/>
      {/* Frosted diary */}
      <rect x="12" y="8" width="52" height="64" rx="6" fill="white" opacity="0.15" stroke="white" strokeWidth="1.5" strokeOpacity="0.4"/>
      <line x1="22" y1="8" x2="22" y2="72" stroke="white" strokeWidth="2" opacity="0.25"/>
      <path d="M50 8 L50 22 L53 19 L56 22 L56 8" fill="white" opacity="0.5"/>
      {/* Chart */}
      <polyline points="28,60 38,44 46,52 56,32" stroke="white" strokeWidth="5" fill="none" strokeLinecap="round" strokeLinejoin="round"/>
      <polyline points="48,35 56,32 57,41" stroke="white" strokeWidth="5" fill="none" strokeLinecap="round" strokeLinejoin="round"/>
    </svg>
  );
}
