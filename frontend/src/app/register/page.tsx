"use client";

import { MailCheck } from "lucide-react";
import { useState } from "react";

import { AuthCard } from "@/components/auth-card";
import { GoogleSignIn } from "@/components/google-sign-in";
import { ResendVerification } from "@/components/resend-verification";
import { Alert, Button, Field } from "@/components/ui";
import { useAuth } from "@/lib/auth";

export default function RegisterPage() {
  const { register } = useAuth();
  const [form, setForm] = useState({ full_name: "", email: "", organization_name: "", password: "" });
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [sentTo, setSentTo] = useState<string | null>(null);

  const set = (key: keyof typeof form) => (e: React.ChangeEvent<HTMLInputElement>) =>
    setForm((f) => ({ ...f, [key]: e.target.value }));

  async function onSubmit(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    setLoading(true);
    try {
      const res = await register(form);
      setSentTo(res.email); // not logged in yet: the email link does that
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setLoading(false);
    }
  }

  if (sentTo) {
    return (
      <AuthCard
        title="Check your inbox"
        subtitle="One last step to activate your account."
        footer={{ text: "Already confirmed?", linkText: "Log in", href: "/login" }}
      >
        <div className="space-y-4 text-sm">
          <div className="flex gap-3 rounded-lg border border-info-border bg-accent-soft p-3 text-info-text">
            <MailCheck className="mt-0.5 size-5 shrink-0" aria-hidden />
            <p>
              We sent a confirmation link to <strong className="break-all">{sentTo}</strong>. Click it to activate your
              account. The link expires in 24 hours.
            </p>
          </div>
          <p className="text-text-secondary">Not there after a minute? Check your spam folder, or send it again.</p>
          <ResendVerification email={sentTo} />
        </div>
      </AuthCard>
    );
  }

  return (
    <AuthCard
      title="Create your account"
      subtitle="You'll be the owner of a new organization."
      footer={{ text: "Already have an account?", linkText: "Log in", href: "/login" }}
    >
      <GoogleSignIn />
      <form onSubmit={onSubmit} className="mt-4 space-y-4">
        {error && <Alert>{error}</Alert>}
        <Field label="Full name" required autoComplete="name" value={form.full_name} onChange={set("full_name")} />
        <Field label="Email" type="email" required autoComplete="email" value={form.email} onChange={set("email")} />
        <Field label="Organization name" required placeholder="e.g. Addis Retail PLC" value={form.organization_name} onChange={set("organization_name")} />
        <Field
          label="Password"
          type="password"
          required
          minLength={8}
          autoComplete="new-password"
          hint="At least 8 characters."
          value={form.password}
          onChange={set("password")}
        />
        <Button type="submit" className="w-full" loading={loading}>
          Create account
        </Button>
      </form>
    </AuthCard>
  );
}
