// Regression guard for the manual-import mapper labels.
//
// The backend (/trades/import-mapped) writes the mapped price columns into
// Trade.entry_price / Trade.exit_price verbatim — there is NO direction-based
// swap. Labeling these fields "Цена покупки / Цена продажи" (buy/sell price)
// promises transaction-side semantics ("for a short, the sell is the entry")
// that the backend does not implement: a short imported through such labels
// ends up with entry and exit inverted (support ticket, 2026-08).
// The labels must therefore speak position language (вход/выход, entry/exit),
// matching the trades table columns, and the hints must spell out what entry
// means for a short.
import { MAPPABLE_FIELDS } from "@/lib/importFields";
import { translations } from "@/lib/i18n";

const field = (key: string) => {
  const f = MAPPABLE_FIELDS.find((f) => f.key === key);
  if (!f) throw new Error(`mappable field ${key} missing`);
  return f;
};

const ru = (key: string) => translations.ru[key] ?? "";
const en = (key: string) => translations.en[key] ?? "";

describe("import mapper price-field labels", () => {
  it("entry_price is labeled as entry (вход), not buy (покупка)", () => {
    const f = field("entry_price");
    expect(ru(f.labelKey).toLowerCase()).toContain("вход");
    expect(ru(f.labelKey).toLowerCase()).not.toContain("покупк");
    expect(en(f.labelKey).toLowerCase()).toContain("entry");
    expect(en(f.labelKey).toLowerCase()).not.toContain("buy");
  });

  it("exit_price is labeled as exit (выход), not sell (продажа)", () => {
    const f = field("exit_price");
    expect(ru(f.labelKey).toLowerCase()).toContain("выход");
    expect(ru(f.labelKey).toLowerCase()).not.toContain("продаж");
    expect(en(f.labelKey).toLowerCase()).toContain("exit");
    expect(en(f.labelKey).toLowerCase()).not.toContain("sell");
  });

  it("price-field hints explain what entry/exit mean for a short", () => {
    for (const key of ["entry_price", "exit_price"]) {
      const f = field(key);
      expect(ru(f.hintKey).toLowerCase()).toContain("шорт");
      expect(en(f.hintKey).toLowerCase()).toContain("short");
    }
  });

  it("every mappable field resolves label and hint in both languages", () => {
    for (const f of MAPPABLE_FIELDS) {
      expect(ru(f.labelKey)).not.toBe("");
      expect(en(f.labelKey)).not.toBe("");
      expect(ru(f.hintKey)).not.toBe("");
      expect(en(f.hintKey)).not.toBe("");
    }
  });
});
