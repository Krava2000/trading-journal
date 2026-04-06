export default function Logo({ size = 28, className = "" }: { size?: number; className?: string }) {
  return (
    <svg width={size} height={size} viewBox="0 0 80 80" fill="none" className={className}>
      <defs>
        <linearGradient id="logo-grad" x1="0" y1="0" x2="80" y2="80" gradientUnits="userSpaceOnUse">
          <stop stopColor="#3b82f6"/>
          <stop offset="1" stopColor="#8b5cf6"/>
        </linearGradient>
      </defs>
      <rect width="80" height="80" rx="18" fill="url(#logo-grad)"/>
      <line x1="22" y1="24" x2="44" y2="24" stroke="white" strokeWidth="3.5" strokeLinecap="round"/>
      <line x1="33" y1="24" x2="33" y2="56" stroke="white" strokeWidth="3.5" strokeLinecap="round"/>
      <polyline points="42,56 42,35 52,42 58,32" stroke="white" strokeWidth="3" fill="none" strokeLinecap="round" strokeLinejoin="round"/>
    </svg>
  );
}
