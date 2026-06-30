"use client";
import { useEffect, useRef } from "react";
import { useLangStore } from "@/store/lang";
import { Button } from "@/components/ui/button";

declare global {
  interface Window {
    google?: {
      accounts: {
        id: {
          initialize: (config: {
            client_id: string;
            callback: (response: { credential: string }) => void;
          }) => void;
          renderButton: (element: HTMLElement | null, config: Record<string, unknown>) => void;
        };
      };
    };
  }
}

const GSI_SRC = "https://accounts.google.com/gsi/client";

interface Props {
  /** Receives the Google ID token (response.credential) to POST to /auth/google. */
  onCredential: (credential: string) => void;
  /** Visible label on the app-styled button. */
  label: string;
}

/**
 * Google sign-in that keeps the app's own button design.
 *
 * The real Google button (`google.accounts.id.renderButton`) is rendered into a
 * transparent overlay stacked on top of an app-styled button: the user sees our
 * outline button, clicks land on Google's hidden iframe. We deliberately do NOT
 * use One Tap `prompt()` — current Chrome silently aborts it under FedCM
 * (`get()` rejects with AbortError), so a button that called prompt() did nothing.
 * renderButton opens the standard account-chooser popup and is unaffected.
 *
 * Renders nothing when NEXT_PUBLIC_GOOGLE_CLIENT_ID is absent at build time (the
 * value is inlined by Next at build, not runtime).
 */
export default function GoogleSignInButton({ onCredential, label }: Props) {
  const clientId = process.env.NEXT_PUBLIC_GOOGLE_CLIENT_ID;
  const containerRef = useRef<HTMLDivElement>(null);
  const lang = useLangStore((s) => s.lang);

  // Keep the latest callback in a ref so the once-bound GSI callback always sees
  // fresh state (e.g. a referral code resolved after the script loaded).
  const onCredentialRef = useRef(onCredential);
  useEffect(() => {
    onCredentialRef.current = onCredential;
  }, [onCredential]);

  useEffect(() => {
    if (!clientId) return;
    let cancelled = false;
    let initialized = false;
    let lastWidth = 0;

    // Re-render the Google button at the container's CURRENT width. The overlay
    // must always cover the full-width app button, so the rendered width has to
    // track the container — otherwise a stale/zero width leaves a dead strip where
    // clicks fall through to the inert decoy. Skipped while width is 0 (not laid
    // out yet); the ResizeObserver re-fires once a real width exists.
    const render = () => {
      const el = containerRef.current;
      if (cancelled || !window.google || !el) return;
      const width = el.offsetWidth;
      if (!width || (initialized && width === lastWidth)) return;
      if (!initialized) {
        window.google.accounts.id.initialize({
          client_id: clientId,
          callback: (response) => onCredentialRef.current(response.credential),
        });
        initialized = true;
      }
      el.innerHTML = ""; // clear prior render (width/locale change) before re-rendering
      window.google.accounts.id.renderButton(el, {
        type: "standard",
        theme: "outline",
        size: "large",
        text: "continue_with",
        shape: "rectangular",
        width,
        locale: lang,
      });
      lastWidth = width;
    };

    let observer: ResizeObserver | undefined;
    const start = () => {
      if (cancelled || !containerRef.current) return;
      render();
      // Keep the overlay width in sync with responsive reflow (window resize,
      // device rotation) and recover the initial not-yet-laid-out (width 0) case.
      observer = new ResizeObserver(render);
      observer.observe(containerRef.current);
    };

    let script: HTMLScriptElement | null = null;
    if (window.google) {
      start();
    } else {
      script = document.querySelector<HTMLScriptElement>(`script[src="${GSI_SRC}"]`);
      if (!script) {
        script = document.createElement("script");
        script.src = GSI_SRC;
        script.async = true;
        document.body.appendChild(script);
      }
      script.addEventListener("load", start);
    }

    return () => {
      cancelled = true;
      observer?.disconnect();
      script?.removeEventListener("load", start);
    };
  }, [clientId, lang]);

  if (!clientId) return null;

  return (
    // h-10 (40px) matches Google's "large" rendered button height exactly, so the
    // transparent overlay fully covers the visible app button (no dead strip).
    <div className="relative h-10">
      {/* App-styled button the user sees. pointer-events-none so the click falls
          through to the transparent Google button stacked on top. tabIndex/aria-hidden
          keep it out of the tab order and the a11y tree — the real Google button (with
          its own label) is the single focusable, screen-reader-announced control. */}
      <Button type="button" variant="outline" tabIndex={-1} aria-hidden="true" className="w-full h-10 gap-3 pointer-events-none">
        <svg width="18" height="18" viewBox="0 0 24 24" aria-hidden="true">
          <path d="M22.56 12.25c0-.78-.07-1.53-.2-2.25H12v4.26h5.92a5.06 5.06 0 01-2.2 3.32v2.77h3.57c2.08-1.92 3.28-4.74 3.28-8.1z" fill="#4285F4" />
          <path d="M12 23c2.97 0 5.46-.98 7.28-2.66l-3.57-2.77c-.98.66-2.23 1.06-3.71 1.06-2.86 0-5.29-1.93-6.16-4.53H2.18v2.84C3.99 20.53 7.7 23 12 23z" fill="#34A853" />
          <path d="M5.84 14.09c-.22-.66-.35-1.36-.35-2.09s.13-1.43.35-2.09V7.07H2.18C1.43 8.55 1 10.22 1 12s.43 3.45 1.18 4.93l2.85-2.22.81-.62z" fill="#FBBC05" />
          <path d="M12 5.38c1.62 0 3.06.56 4.21 1.64l3.15-3.15C17.45 2.09 14.97 1 12 1 7.7 1 3.99 3.47 2.18 7.07l3.66 2.84c.87-2.6 3.3-4.53 6.16-4.53z" fill="#EA4335" />
        </svg>
        {label}
      </Button>
      {/* Real Google button: transparent, on top, captures the click. */}
      <div ref={containerRef} className="absolute inset-0 z-10 opacity-0" />
    </div>
  );
}
