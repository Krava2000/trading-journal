/**
 * @jest-environment node
 */
// node environment: NextRequest/NextResponse extend the Fetch API classes,
// which jsdom does not provide.
import { NextRequest } from "next/server";
import { proxy } from "@/proxy";

// Metrika's counter hosts: the "general list of addresses" in Yandex's CSP
// guide (yandex.ru/support/metrica/ru/code/install-counter-csp.html). tag.js
// sends hits to, opens Webvisor's `wss://<host>/solid.ws` socket on and frames
// `match.html` from mcOptions.local_host, which Yandex sets per visitor and can
// be any of these (default mc.yandex.com). A CSP https:// source never covers
// wss://, so connect-src needs both schemes.
const METRIKA_HOSTS = [
  "mc.yandex.ru", "mc.yandex.az", "mc.yandex.by", "mc.yandex.co.il", "mc.yandex.com",
  "mc.yandex.com.am", "mc.yandex.com.ge", "mc.yandex.com.tr", "mc.yandex.ee", "mc.yandex.fr",
  "mc.yandex.kg", "mc.yandex.kz", "mc.yandex.lt", "mc.yandex.lv", "mc.yandex.md",
  "mc.yandex.tj", "mc.yandex.tm", "mc.yandex.uz", "mc.webvisor.com", "mc.webvisor.org",
];

const PUBLIC_PAGE = "http://localhost:3000/blog/kak-poborot-tilt";
const APP_SHELL = "http://localhost:3000/dashboard";
const SESSION_COOKIE = "access_token=session";

async function cspFor(url: string, cookie?: string): Promise<string | null> {
  const response = await proxy(new NextRequest(url, { headers: cookie ? { cookie } : {} }));
  return response.headers.get("Content-Security-Policy");
}

function directive(csp: string | null, name: string): string[] {
  for (const part of (csp ?? "").split(";")) {
    const [key, ...values] = part.trim().split(/\s+/);
    if (key === name) return values;
  }
  return [];
}

it("serves the relaxed policy on public pages and the nonce policy on the app shell", async () => {
  expect(directive(await cspFor(PUBLIC_PAGE), "script-src")).toContain("'unsafe-inline'");
  expect(directive(await cspFor(APP_SHELL, SESSION_COOKIE), "script-src")).toContainEqual(
    expect.stringMatching(/^'nonce-/),
  );
});

describe.each([
  ["relaxed (public pages)", PUBLIC_PAGE, undefined],
  ["strict (app shell)", APP_SHELL, SESSION_COOKIE],
])("proxy CSP, %s policy", (_policy, url, cookie) => {
  it("lets every Metrika counter host take hits and the Webvisor socket", async () => {
    expect(directive(await cspFor(url, cookie), "connect-src")).toEqual(
      expect.arrayContaining(METRIKA_HOSTS.flatMap((h) => [`https://${h}`, `wss://${h}`])),
    );
  });

  it("lets every Metrika counter host serve its match.html frame", async () => {
    expect(directive(await cspFor(url, cookie), "frame-src")).toEqual(
      expect.arrayContaining(METRIKA_HOSTS.map((h) => `https://${h}`)),
    );
  });
});
