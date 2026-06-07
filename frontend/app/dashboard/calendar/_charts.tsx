"use client";
import {
  BarChart, Bar, Cell, LineChart, Line, ScatterChart, Scatter,
  XAxis, YAxis, CartesianGrid, Tooltip, ResponsiveContainer, ReferenceLine, Area, AreaChart,
} from "recharts";
import { chartDateFormatters } from "@/lib/utils";

// recharts-only helpers, relocated here so the calendar route's first-load JS
// no longer bundles recharts (this module is loaded on demand via next/dynamic).
const tt = {
  contentStyle: { background: "#111827", border: "1px solid #374151", borderRadius: 8, fontSize: 11, color: "#e5e7eb" },
  labelStyle: { color: "#9ca3af" },
};
const kFmt = (currSym: string) => (v: number) => `${currSym}${Math.abs(v) >= 1000 ? (v / 1000).toFixed(0) + "k" : v}`;
const formatMins = (mins: number) =>
  `${Math.floor(mins / 60).toString().padStart(2, "0")}:${(mins % 60).toString().padStart(2, "0")}`;

type DateFmt = ReturnType<typeof chartDateFormatters>;

export function DailyPnlChart({ data, currSym }: { data: { date: string; pnl: number }[]; currSym: string }) {
  return (
    <ResponsiveContainer width="100%" height="100%">
      <BarChart data={data} barSize={6}>
        <CartesianGrid strokeDasharray="3 3" stroke="#1f2937" vertical={false} />
        <XAxis dataKey="date" tick={{ fontSize: 9, fill: "#6b7280" }} tickLine={false} interval="preserveStartEnd" />
        <YAxis tick={{ fontSize: 9, fill: "#6b7280" }} tickLine={false} axisLine={false} tickFormatter={kFmt(currSym)} />
        <Tooltip {...tt} formatter={(v) => [`${currSym}${Number(v)}`, "P&L"]} />
        <ReferenceLine y={0} stroke="#374151" />
        <Bar dataKey="pnl" radius={[2, 2, 0, 0]}>
          {data.map((e, i) => <Cell key={i} fill={e.pnl >= 0 ? "#22c55e" : "#ef4444"} />)}
        </Bar>
      </BarChart>
    </ResponsiveContainer>
  );
}

export function EquityChart({ data, currSym, dateFmt }: { data: { date: string; balance: number }[]; currSym: string; dateFmt: DateFmt }) {
  return (
    <ResponsiveContainer width="100%" height="100%">
      <LineChart data={data}>
        <CartesianGrid strokeDasharray="3 3" stroke="#1f2937" />
        <XAxis dataKey="date" tick={{ fontSize: 9, fill: "#6b7280" }} tickLine={false} interval="preserveStartEnd" tickFormatter={dateFmt.tick} />
        <YAxis tick={{ fontSize: 9, fill: "#6b7280" }} tickLine={false} axisLine={false} tickFormatter={kFmt(currSym)} />
        <Tooltip {...tt} formatter={(v) => [`${currSym}${Number(v).toFixed(2)}`, "Balance"]} labelFormatter={dateFmt.label} />
        <Line type="monotone" dataKey="balance" stroke="#6366f1" strokeWidth={2} dot={false} />
      </LineChart>
    </ResponsiveContainer>
  );
}

export function DrawdownChart({ data, dateFmt }: { data: { date: string; drawdown: number }[]; dateFmt: DateFmt }) {
  return (
    <ResponsiveContainer width="100%" height="100%">
      <AreaChart data={data}>
        <defs>
          <linearGradient id="ddGradCal" x1="0" y1="0" x2="0" y2="1">
            <stop offset="5%" stopColor="#ef4444" stopOpacity={0.3} />
            <stop offset="95%" stopColor="#ef4444" stopOpacity={0} />
          </linearGradient>
        </defs>
        <CartesianGrid strokeDasharray="3 3" stroke="#1f2937" />
        <XAxis dataKey="date" tick={{ fontSize: 9, fill: "#6b7280" }} tickLine={false} interval="preserveStartEnd" tickFormatter={dateFmt.tick} />
        <YAxis tick={{ fontSize: 9, fill: "#6b7280" }} tickLine={false} axisLine={false} tickFormatter={(v) => `${v}%`} />
        <Tooltip {...tt} formatter={(v) => [`${Number(v).toFixed(2)}%`, "Drawdown"]} labelFormatter={dateFmt.label} />
        <Area type="monotone" dataKey="drawdown" stroke="#ef4444" strokeWidth={1.5} fill="url(#ddGradCal)" />
      </AreaChart>
    </ResponsiveContainer>
  );
}

export function TimePerfChart({ data, currSym }: { data: { time: number; pnl: number; win: boolean }[]; currSym: string }) {
  return (
    <ResponsiveContainer width="100%" height="100%">
      <ScatterChart>
        <CartesianGrid strokeDasharray="3 3" stroke="#1f2937" />
        <XAxis dataKey="time" type="number" domain={[0, 1440]} tick={{ fontSize: 9, fill: "#6b7280" }}
          tickLine={false} tickFormatter={formatMins} ticks={[0, 360, 720, 1080, 1440]} />
        <YAxis dataKey="pnl" tick={{ fontSize: 9, fill: "#6b7280" }} tickLine={false} axisLine={false}
          tickFormatter={(v) => `${currSym}${v}`} />
        <Tooltip {...tt} formatter={(v, name) =>
          name === "time" ? [formatMins(Number(v)), "Time"] : [`${currSym}${Number(v).toFixed(2)}`, "P&L"]} />
        <Scatter data={data.filter((t) => t.win)} fill="#22c55e" opacity={0.7} r={3} />
        <Scatter data={data.filter((t) => !t.win)} fill="#ef4444" opacity={0.7} r={3} />
      </ScatterChart>
    </ResponsiveContainer>
  );
}
