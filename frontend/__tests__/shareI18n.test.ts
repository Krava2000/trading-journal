import { translations } from "@/lib/i18n";

const KEYS = [
  "share.button", "share.title", "share.download", "share.copy", "share.copied",
  "share.shareNative", "share.settings", "share.customize", "share.tagline",
  "share.toggle.date", "share.toggle.direction", "share.toggle.amount",
  "share.toggle.r", "share.toggle.prices", "share.toggle.lots", "share.toggle.setups",
  "share.label.entry", "share.label.exit", "share.label.stop", "share.label.lots",
];

describe("share i18n", () => {
  it.each(KEYS)("ru has %s", (k) => expect(typeof translations.ru[k]).toBe("string"));
  it.each(KEYS)("en has %s", (k) => expect(typeof translations.en[k]).toBe("string"));
});
