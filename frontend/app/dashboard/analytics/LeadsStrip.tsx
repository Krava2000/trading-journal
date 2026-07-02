"use client";
import { Card } from "@/components/ui/card";
import type { LucideIcon } from "lucide-react";

export interface Lead { tab: string; Icon: LucideIcon; title: string; value?: string; }
export interface LeadsStripProps { header: string; leads: Lead[]; onOpen: (tab: string) => void; }

function MiniSpark() {
  return (
    <svg viewBox="0 0 48 16" className="w-12 h-4 opacity-40" aria-hidden>
      <polyline points="0,14 8,10 16,12 24,6 32,8 40,3 48,4" fill="none" stroke="currentColor" strokeWidth="1.5" />
    </svg>
  );
}

export default function LeadsStrip({ header, leads, onOpen }: LeadsStripProps) {
  if (leads.length === 0) return null;
  return (
    <div className="mb-4">
      <p className="text-[11px] uppercase tracking-wide text-muted-foreground/70 mb-2">{header}</p>
      <div className="tabs-scrollbar flex gap-3 overflow-x-auto pb-1">
        {leads.map((l) => {
          const Icon = l.Icon;
          return (
            <button key={l.tab} type="button" onClick={() => onOpen(l.tab)} className="shrink-0 text-left">
              <Card className="p-3 w-44 hover:border-primary/50 transition-colors">
                <div className="flex items-center gap-2 mb-1">
                  <Icon size={15} className="text-muted-foreground" />
                  <span className="text-xs font-medium truncate">{l.title}</span>
                </div>
                <div className="flex items-center justify-between">
                  <span className="text-sm font-semibold">{l.value}</span>
                  <MiniSpark />
                </div>
              </Card>
            </button>
          );
        })}
      </div>
    </div>
  );
}
