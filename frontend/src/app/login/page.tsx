"use client";

import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";

import { AuthCard } from "@/components/auth-card";
import { GoogleSignIn } from "@/components/google-sign-in";
import { ResendVerification } from "@/components/resend-verification";
import { ServerStatus } from "@/components/server-status";
import { Alert, Button, Field } from "@/components/ui";
import { ApiError, safeNext } from "@/lib/api";
import { useAuth } from "@/lib/auth";

function LoginForm() {
  const router = useRouter();
  // Where to go after logging in, e.g. back to an invitation: /login?next=/invite?token=...
  const next = safeNext(useSearchParams().get("next"));
  const { login, token, ready } = useAuth();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [unverified, setUnverified] = useState(false);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    if (ready && token) router.replace(next ?? "/ask");
  }, [ready, token, router, next]);

  async function signIn(address: string, secret: string) {
    setError(null);
    setUnverified(false);
    setLoading(true);
    try {
      await login(address, secret);
      router.replace(next ?? "/ask");
    } catch (err) {
      setError((err as Error).message);
      setUnverified(err instanceof ApiError && err.code === "email_not_verified");
    } finally {
      setLoading(false);
    }
  }

  function onSubmit(e: React.FormEvent) {
    e.preventDefault();
    signIn(email, password);
  }

  return (
    <AuthCard
      title="Welcome back"
      subtitle="Log in to ask questions about your data."
      footer={{ text: "No account yet?", linkText: "Create one", href: "/register" }}
    >
      <ServerStatus />
      <GoogleSignIn next={next} />
      <form onSubmit={onSubmit} className="mt-4 space-y-4">
        {error && !unverified && <Alert>{error}</Alert>}
        {unverified && (
          <div className="space-y-3">
            <Alert kind="info" title="Confirm your email first">
              We sent a confirmation link to {email} when you signed up. Click it, then log in.
            </Alert>
            <ResendVerification email={email} label="Send the link again" />
          </div>
        )}
        <Field label="Email" type="email" autoComplete="email" required value={email} onChange={(e) => setEmail(e.target.value)} />
        <Field
          label="Password"
          type="password"
          autoComplete="current-password"
          required
          value={password}
          onChange={(e) => setPassword(e.target.value)}
        />
        <Button type="submit" className="w-full" loading={loading}>
          Log in
        </Button>
      </form>
    </AuthCard>
  );
}

export default function LoginPage() {
  // useSearchParams needs a Suspense boundary in the App Router.
  return (
    <Suspense fallback={null}>
      <LoginForm />
    </Suspense>
  );
}
