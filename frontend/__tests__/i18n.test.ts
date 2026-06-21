import { translate } from "@/lib/i18n";

describe("translate", () => {
  it("localizes a known error code in RU and EN", () => {
    expect(translate("ru", "errors.binance_invalid_key_ip_perms")).toContain("Binance");
    expect(translate("en", "errors.binance_invalid_key_ip_perms")).toContain("Binance");
    expect(translate("ru", "errors.binance_invalid_key_ip_perms")).not.toEqual(
      translate("en", "errors.binance_invalid_key_ip_perms")
    );
  });

  it("interpolates params", () => {
    expect(translate("en", "errors.binance_api_error", { code: -1003 })).toContain("-1003");
  });

  it("falls back to the key when missing", () => {
    expect(translate("en", "errors.__nope__")).toBe("errors.__nope__");
  });
});
