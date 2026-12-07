"use client";

import { useQuery } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import Script from "next/script";
import { useCallback, useEffect, useRef, useState } from "react";

import { Alert } from "@/components/ui";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { useTheme } from "@/lib/theme";
import type { AuthProviders } from "@/lib/types";

// Minimal typing for Google Identity Services (https://accounts.google.com/gsi/client).
interface GoogleIdentityServices {
  accounts: {
    id: {
      initialize(config: {
        client_id: string;
        callback: (response: { credential: string }) => void;
        ux_mode?: "popup" | "redirect";
        auto_select?: boolean;
      }): void;
      renderButton(
        parent: HTMLElement,
        options: {
          theme?: string;
          size?: string;
          text?: string;
          shape?: string;
          width?: number;
          logo_alignment?: string;
          locale?: string;
        },
      ): void;
    };
  };
}
declare global {
  interface Window {
    google?: GoogleIdentityServices;
  }
}

/**
 * "Continue with Google". Google gives us a signed ID token; the backend verifies
 * it and returns our own access token. Renders nothing if Google isn't configured.
 */
export function GoogleSignIn({ next }: { next?: string | null } = {}) {
  const router = useRouter();
  const { loginWithGoogle } = useAuth();
  const { resolved } = useTheme();
  const buttonRef = useRef<HTMLDivElement>(null);
  const [scriptReady, setScriptReady] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const { data: providers } = useQuery({
    queryKey: ["auth-providers"],
    queryFn: () => api<AuthProviders>("/auth/providers"),
    staleTime: Infinity,
  });
  const clientId = providers?.google ? providers.google_client_id : null;

  const onCredential = useCallback(
    async ({ credential }: { credential: string }) => {
      setError(null);
      try {
        const isNew = await loginWithGoogle(credential);
        router.replace(next ?? (isNew ? "/datasets" : "/ask"));
      } catch (err) {
        setError((err as Error).message);
      }
    },
    [loginWithGoogle, router, next],
  );

  // (Re)draw Google's button when the script is ready or the theme changes.
  useEffect(() => {
    if (!clientId || !scriptReady || !window.google || !buttonRef.current) return;
    window.google.accounts.id.initialize({ client_id: clientId, callback: onCredential, ux_mode: "popup" });
    buttonRef.current.innerHTML = "";
    window.google.accounts.id.renderButton(buttonRef.current, {
      theme: resolved === "dark" ? "filled_black" : "outline",
      size: "large",
      text: "continue_with",
      shape: "rectangular",
      logo_alignment: "center",
      locale: "en", // match the app's language (Google otherwise uses the browser's)
      width: Math.min(400, buttonRef.current.offsetWidth || 320),
    });
  }, [clientId, scriptReady, resolved, onCredential]);

  if (!clientId) return null;

  return (
    <div className="space-y-4">
      <Script src="https://accounts.google.com/gsi/client?hl=en" strategy="afterInteractive" onReady={() => setScriptReady(true)} />
      {error && <Alert>{error}</Alert>}
      <div ref={buttonRef} className="flex min-h-10 w-full justify-center" />
      <div className="flex items-center gap-3 text-xs text-text-muted">
        <span className="h-px flex-1 bg-border" />
        or continue with email
        <span className="h-px flex-1 bg-border" />
      </div>
    </div>
  );
}
