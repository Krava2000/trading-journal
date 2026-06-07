"use client";
import { ResponsiveContainer, AreaChart, Area, XAxis, YAxis, Tooltip, CartesianGrid } from "recharts";
import { format, parseISO } from "date-fns";

type ActivePoint = { date: string; count: number };

/** Lazy-loaded so recharts (a large dep) is code-split out of the admin route's
 *  first-load JS — imported on demand when this chart renders. */
export function ActiveUsersChart({ data }: { data: ActivePoint[] }) {
  return (
    <ResponsiveContainer width="100%" height="100%">
      <AreaChart data={data} margin={{ top: 10, right: 10, left: -10, bottom: 0 }}>
        <defs>
          <linearGradient id="activeFill" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor="#10b981" stopOpacity={0.6} />
            <stop offset="100%" stopColor="#10b981" stopOpacity={0} />
          </linearGradient>
        </defs>
        <CartesianGrid strokeDasharray="3 3" stroke="#2a2a2a" />
        <XAxis
          dataKey="date"
          tick={{ fill: "#888", fontSize: 11 }}
          tickFormatter={(v) => { try { return format(parseISO(v), "dd.MM"); } catch { return v; } }}
        />
        <YAxis allowDecimals={false} tick={{ fill: "#888", fontSize: 11 }} />
        <Tooltip
          contentStyle={{ background: "#111", border: "1px solid #333", borderRadius: 8, fontSize: 12 }}
          labelFormatter={(v) => { try { return format(parseISO(v as string), "dd MMM yyyy"); } catch { return v as string; } }}
          formatter={(v) => [v as number, "Active users"]}
        />
        <Area type="monotone" dataKey="count" stroke="#10b981" fill="url(#activeFill)" strokeWidth={2} />
      </AreaChart>
    </ResponsiveContainer>
  );
}
