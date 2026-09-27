/**
 * @jest-environment node
 */
// node environment: NextRequest/NextResponse extend the Fetch API classes,
// which jsdom does not provide.
import { NextRequest } from "next/server";
import { proxy } from "@/proxy";

// Webvisor streams session replay over a websocket (Metrika's tag.js opens
// `wss://<counter host>/solid.ws`), and a CSP https:// source never covers
// wss://, so every Metrika host needs its own wss:// entry in connect-src.
const METRIKA_WSS_HOSTS = [
  "wss://mc.yandex.ru",
  "wss://mc.yandex.com",
  "wss://mc.webvisor.org",
  "wss://mc.webvisor.com",
];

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

describe("proxy CSP connect-src", () => {
  it("relaxed policy (public pages) allows the Metrika websocket hosts", async () => {
    const csp = await cspFor("http://localhost:3000/blog/kak-poborot-tilt");

    expect(directive(csp, "script-src")).toContain("'unsafe-inline'");
    expect(directive(csp, "connect-src")).toEqual(expect.arrayContaining(METRIKA_WSS_HOSTS));
  });

  it("strict policy (app shell) allows the Metrika websocket hosts", async () => {
    const csp = await cspFor("http://localhost:3000/dashboard", "access_token=session");

    expect(directive(csp, "script-src")).toContainEqual(expect.stringMatching(/^'nonce-/));
    expect(directive(csp, "connect-src")).toEqual(expect.arrayContaining(METRIKA_WSS_HOSTS));
  });
});
