"use client";
import { useCurrency } from "@/lib/useCurrency";

// Display a P&L amount with the standard +sign / red-green coloring used
// across dashboard, analytics, calendar, journal, etc. Replaces ~30
// hand-rolled `<span className={... text-green-400 ... text-red-400}>{format(x)}</span>`
// patterns. Keep it dumb on purpose — rare variations (300/500 shade,
// no-font-medium, custom width) just keep their inline classes.

type Shade = 300 | 400 | 500;

interface Props {
  value: number | null | undefined;
  /** Source currency for conversion. Default = user's base. */
  sourceCurrency?: string | null;
  /** Tailwind shade for the green/red text. Default 400. */
  shade?: Shade;
  /** Extra classes — append (e.g. font-medium, width, text size). */
  className?: string;
  /** When true, omit the explicit + sign for positive values. Default false. */
  noSign?: boolean;
}

const SHADE_GREEN: Record<Shade, string> = {
  300: "text-green-300",
  400: "text-green-400",
  500: "text-green-500",
};
const SHADE_RED: Record<Shade, string> = {
  300: "text-red-300",
  400: "text-red-400",
  500: "text-red-500",
};

export function PnLBadge({ value, sourceCurrency, shade = 400, className = "", noSign = false }: Props) {
  const { format, formatNoSign } = useCurrency();
  if (value == null) {
    return <span className={`text-muted-foreground ${className}`}>—</span>;
  }
  const colorClass = value >= 0 ? SHADE_GREEN[shade] : SHADE_RED[shade];
  const text = noSign ? formatNoSign(value, sourceCurrency) : format(value, sourceCurrency);
  return <span className={`${colorClass} ${className}`}>{text}</span>;
}
