"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import { AuthCard } from "@/components/auth-card";
import { GoogleSignIn } from "@/components/google-sign-in";
import { ServerStatus } from "@/components/server-status";
import { Alert, Button, Field } from "@/components/ui";
import { useAuth } from "@/lib/auth";

// Public demo account (a read-only "member"); shown only when configured at build time.
const DEMO_EMAIL = process.env.NEXT_PUBLIC_DEMO_EMAIL;
const DEMO_PASSWORD = process.env.NEXT_PUBLIC_DEMO_PASSWORD;

export default function LoginPage() {
  const router = useRouter();
  const { login, token, ready } = useAuth();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    if (ready && token) router.replace("/ask");
  }, [ready, token, router]);

  async function signIn(address: string, secret: string) {
    setError(null);
    setLoading(true);
    try {
      await login(address, secret);
      router.replace("/ask");
    } catch (err) {
      setError((err as Error).message);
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
      {DEMO_EMAIL && DEMO_PASSWORD && (
        <div className="mb-4 rounded-lg border border-info-border bg-accent-soft p-3">
          <p className="mb-2 text-sm text-info-text">
            Just looking? Explore a sample Ethiopian retail company (11k orders) without signing up.
          </p>
          <Button type="button" className="w-full" loading={loading} onClick={() => signIn(DEMO_EMAIL, DEMO_PASSWORD)}>
            Try the demo
          </Button>
        </div>
      )}
      <GoogleSignIn />
      <form onSubmit={onSubmit} className="mt-4 space-y-4">
        {error && <Alert>{error}</Alert>}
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
