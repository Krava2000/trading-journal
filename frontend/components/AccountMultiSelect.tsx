"use client";

import { useRef, useState } from "react";
import { ChevronDown, Check } from "lucide-react";
import { useT } from "@/lib/useT";
import type { Account } from "@/lib/types";

type Props = {
  accounts: Account[];
  selected: Set<string>;
  onChange: (next: Set<string>) => void;
  className?: string;
};

export function AccountMultiSelect({ accounts, selected, onChange, className }: Props) {
  const t = useT();
  const [open, setOpen] = useState(false);
  const [search, setSearch] = useState("");
  // Anchor position is measured in the click handler (refs must not be read
  // during render) and kept for the lifetime of the popover.
  const [posStyle, setPosStyle] = useState<React.CSSProperties | null>(null);
  const btnRef = useRef<HTMLDivElement>(null);

  const toggleOpen = () => {
    if (!open && btnRef.current) {
      const rect = btnRef.current.getBoundingClientRect();
      const spaceBelow = window.innerHeight - rect.bottom - 8;
      const spaceAbove = rect.top - 8;
      const flipUp = spaceBelow < 240 && spaceAbove > spaceBelow;
      const maxH = Math.max(160, Math.min(360, flipUp ? spaceAbove : spaceBelow));
      setPosStyle(
        flipUp
          ? { bottom: window.innerHeight - rect.top + 4, left: rect.left, width: Math.max(rect.width, 220), maxHeight: maxH }
          : { top: rect.bottom + 4, left: rect.left, width: Math.max(rect.width, 220), maxHeight: maxH }
      );
    }
    setOpen((v) => !v);
  };

  const real = accounts.filter((a) => !a.is_backtest);
  const backtest = accounts.filter((a) => a.is_backtest);
  const flat = accounts.length <= 3;

  const filteredReal = real.filter((a) => a.name.toLowerCase().includes(search.toLowerCase()));
  const filteredBacktest = backtest.filter((a) => a.name.toLowerCase().includes(search.toLowerCase()));

  const toggle = (id: string) => {
    const next = new Set(selected);
    if (next.has(id)) next.delete(id); else next.add(id);
    onChange(next);
  };

  const toggleGroup = (group: Account[]) => {
    const ids = group.map((a) => String(a.id));
    const allOn = ids.every((i) => selected.has(i));
    const next = new Set(selected);
    if (allOn) ids.forEach((i) => next.delete(i));
    else ids.forEach((i) => next.add(i));
    onChange(next);
  };

  const labelText = () => {
    if (selected.size === 0) return t("filters.allAccounts");
    return accounts
      .filter((a) => selected.has(String(a.id)))
      .map((a) => a.name)
      .join(", ");
  };

  return (
    <div className={`relative ${className ?? ""}`} ref={btnRef}>
      <button
        type="button"
        onClick={toggleOpen}
        className="w-full h-9 rounded-md border border-input bg-background px-3 text-sm text-left flex items-center justify-between gap-2"
      >
        <span className={`truncate ${selected.size > 0 ? "text-foreground" : "text-muted-foreground"}`}>
          {labelText()}
        </span>
        <ChevronDown size={14} className="text-muted-foreground shrink-0" />
      </button>
      {open && posStyle && (
          <>
            <div className="fixed inset-0 z-[100]" onClick={() => { setOpen(false); setSearch(""); }} />
            <div className="fixed rounded-lg border border-border bg-popover shadow-xl z-[101] flex flex-col" style={posStyle}>
              {accounts.length > 7 && (
                <div className="p-1.5 border-b border-border shrink-0">
                  <input
                    autoFocus
                    value={search}
                    onChange={(e) => setSearch(e.target.value)}
                    placeholder={t("filters.searchAccount")}
                    className="w-full px-2.5 py-1.5 rounded-md bg-muted text-sm outline-none placeholder:text-muted-foreground"
                  />
                </div>
              )}
              <div className="overflow-y-auto p-1">
                {flat ? (
                  accounts.map((a) => (
                    <Row key={a.id} account={a} checked={selected.has(String(a.id))} onClick={() => toggle(String(a.id))} />
                  ))
                ) : (
                  <>
                    {filteredReal.length > 0 && (
                      <>
                        <GroupHeader
                          label={t("filters.accountsReal")}
                          allOn={filteredReal.every((a) => selected.has(String(a.id)))}
                          onClick={() => toggleGroup(filteredReal)}
                        />
                        {filteredReal.map((a) => (
                          <Row key={a.id} account={a} checked={selected.has(String(a.id))} onClick={() => toggle(String(a.id))} indent />
                        ))}
                      </>
                    )}
                    {filteredBacktest.length > 0 && (
                      <>
                        <GroupHeader
                          label={t("filters.accountsBacktest")}
                          allOn={filteredBacktest.every((a) => selected.has(String(a.id)))}
                          onClick={() => toggleGroup(filteredBacktest)}
                        />
                        {filteredBacktest.map((a) => (
                          <Row key={a.id} account={a} checked={selected.has(String(a.id))} onClick={() => toggle(String(a.id))} indent />
                        ))}
                      </>
                    )}
                  </>
                )}
              </div>
            </div>
          </>
      )}
    </div>
  );
}

function GroupHeader({ label, allOn, onClick }: { label: string; allOn: boolean; onClick: () => void }) {
  return (
    <button
      type="button"
      onClick={onClick}
      className="w-full text-left px-2 py-1.5 text-xs font-semibold text-muted-foreground hover:bg-muted rounded-md flex items-center gap-2"
    >
      <span className={`w-3.5 h-3.5 rounded border flex items-center justify-center shrink-0 ${allOn ? "bg-primary border-primary" : "border-muted-foreground/30"}`}>
        {allOn && <Check size={10} className="text-primary-foreground" />}
      </span>
      {label}
    </button>
  );
}

function Row({ account, checked, onClick, indent }: { account: Account; checked: boolean; onClick: () => void; indent?: boolean }) {
  return (
    <button
      type="button"
      onClick={onClick}
      className={`w-full text-left ${indent ? "pl-7 pr-2" : "px-3"} py-1.5 rounded-md text-sm flex items-center gap-2 transition-colors ${checked ? "bg-primary/10 text-primary" : "text-foreground hover:bg-muted"}`}
    >
      <span className={`w-3.5 h-3.5 rounded border flex items-center justify-center shrink-0 ${checked ? "bg-primary border-primary" : "border-muted-foreground/30"}`}>
        {checked && <Check size={10} className="text-primary-foreground" />}
      </span>
      <span className="truncate">{account.name}</span>
    </button>
  );
}
