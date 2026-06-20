"use client";
import {
  AreaChart, Area, BarChart, Bar, Cell,
  XAxis, YAxis, CartesianGrid,
  Tooltip, ResponsiveContainer, ReferenceLine,
} from "recharts";
import { chartDateFormatters } from "@/lib/utils";

// Shared tooltip styling (was in page.tsx; recharts-only, lives here so the page
// bundle no longer pulls it in alongside recharts).
const tt = {
  contentStyle: { background: "#111827", border: "1px solid #374151", borderRadius: 8, fontSize: 11, color: "#e5e7eb" },
  itemStyle: { color: "#e5e7eb" },
  labelStyle: { color: "#9ca3af" },
};

type DateFmt = ReturnType<typeof chartDateFormatters>;
type Common = { fmtK: (v: number) => string; currSym: string };

// Each chart fills its parent (height="100%"); the page wraps the lazy component
// in a fixed-height div so there's no layout shift while the chunk loads.

// Net-result bars. Metric-agnostic: caller supplies axis/tooltip formatters, the
// tooltip series name, and a per-value colour fn (P&L by sign, win-rate by 50%
// threshold, count a flat colour).
export function DailyPnlChart({ data, yFmt, tipFmt, tipName, colorOf }: {
  data: { date: string; value: number | null }[];
  yFmt: (v: number) => string;
  tipFmt: (v: number) => string;
  tipName: string;
  colorOf: (v: number | null) => string;
}) {
  return (
    <ResponsiveContainer width="100%" height="100%">
      <BarChart data={data} barSize={6}>
        <CartesianGrid strokeDasharray="3 3" stroke="#1f2937" vertical={false} />
        <XAxis dataKey="date" tick={{ fontSize: 9, fill: "#6b7280" }} tickLine={false} interval="preserveStartEnd" />
        <YAxis tick={{ fontSize: 9, fill: "#6b7280" }} tickLine={false} axisLine={false} tickFormatter={yFmt} />
        <Tooltip {...tt} formatter={(v: unknown) => [tipFmt(Number(v)), tipName]} />
        <ReferenceLine y={0} stroke="#374151" />
        <Bar dataKey="value" radius={[2, 2, 0, 0]}>
          {data.map((e, i) => <Cell key={i} fill={colorOf(e.value)} />)}
        </Bar>
      </BarChart>
    </ResponsiveContainer>
  );
}

export function EquityChart({ data, fmtK, currSym, dateFmt }: { data: { date: string; balance: number }[]; dateFmt: DateFmt } & Common) {
  return (
    <ResponsiveContainer width="100%" height="100%">
      <AreaChart data={data}>
        <defs>
          <linearGradient id="eqGrad" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor="#6366f1" stopOpacity={0.3} />
            <stop offset="100%" stopColor="#6366f1" stopOpacity={0} />
          </linearGradient>
        </defs>
        <CartesianGrid strokeDasharray="3 3" stroke="#1f2937" />
        <XAxis dataKey="date" tick={{ fontSize: 9, fill: "#6b7280" }} tickLine={false} interval="preserveStartEnd" tickFormatter={dateFmt.tick} />
        <YAxis tick={{ fontSize: 9, fill: "#6b7280" }} tickLine={false} axisLine={false} tickFormatter={fmtK} domain={["dataMin", "dataMax"]} />
        <Tooltip {...tt} formatter={(v: unknown) => [`${currSym}${Number(v).toFixed(2)}`, "Balance"]} labelFormatter={dateFmt.label} />
        <Area type="monotone" dataKey="balance" stroke="#6366f1" strokeWidth={2} fill="url(#eqGrad)" />
      </AreaChart>
    </ResponsiveContainer>
  );
}

export function DrawdownChart({ data, dateFmt }: { data: { date: string; drawdown: number }[]; dateFmt: DateFmt }) {
  return (
    <ResponsiveContainer width="100%" height="100%">
      <AreaChart data={data}>
        <defs>
          <linearGradient id="ddGrad" x1="0" y1="0" x2="0" y2="1">
            <stop offset="5%" stopColor="#ef4444" stopOpacity={0.3} />
            <stop offset="95%" stopColor="#ef4444" stopOpacity={0} />
          </linearGradient>
        </defs>
        <CartesianGrid strokeDasharray="3 3" stroke="#1f2937" />
        <XAxis dataKey="date" tick={{ fontSize: 9, fill: "#6b7280" }} tickLine={false} interval="preserveStartEnd" tickFormatter={dateFmt.tick} />
        <YAxis tick={{ fontSize: 9, fill: "#6b7280" }} tickLine={false} axisLine={false} tickFormatter={(v) => `${v}%`} />
        <Tooltip {...tt} formatter={(v: unknown) => [`${Number(v).toFixed(2)}%`, "Drawdown"]} labelFormatter={dateFmt.label} />
        <Area type="monotone" dataKey="drawdown" stroke="#ef4444" strokeWidth={1.5} fill="url(#ddGrad)" />
      </AreaChart>
    </ResponsiveContainer>
  );
}
