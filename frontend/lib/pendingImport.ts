// One-shot hand-off for the "format not recognized" flow on the accounts
// page. The user creates a Universal account with a file, auto-detect fails,
// and they accept the offer to open the manual mapper on the trades page.
// We stash the original file here so the trades page can skip the file picker
// and jump straight to column mapping. Module-level (not Zustand) because the
// File object is non-serializable and the lifetime is a single navigation.

type Pending = { file: File; accountId: number; currency: string };

let pending: Pending | null = null;

export function setPendingImport(v: Pending | null) {
  pending = v;
}

export function consumePendingImport(): Pending | null {
  const v = pending;
  pending = null;
  return v;
}
