"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";

import { AuthCard } from "@/components/auth-card";
import { Alert, Button, Field, Spinner } from "@/components/ui";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import type { InviteInfo, Joined } from "@/lib/types";

/** Opened from the invitation email. Join with the signed-in account, log in, or create an account. */
function Invite() {
  const router = useRouter();
  const queryClient = useQueryClient();
  const token = useSearchParams().get("token") ?? "";
  const { ready, token: session, me, logout, switchOrg, signInWithToken } = useAuth();
  const [fullName, setFullName] = useState("");
  const [password, setPassword] = useState("");

  const info = useQuery({
    queryKey: ["invite", token],
    queryFn: () => api<InviteInfo>("/team/invite/lookup", { json: { token } }),
    enabled: token.length >= 20,
    retry: 0,
  });

  const accept = useMutation({
    mutationFn: () => api<Joined>("/team/invite/accept", { json: { token } }),
    onSuccess: async (joined) => {
      await queryClient.invalidateQueries({ queryKey: ["me"] });
      switchOrg(joined.organization_id);
      router.replace("/dashboard");
    },
  });
  const register = useMutation({
    mutationFn: () => api<Joined>("/team/invite/register", { json: { token, full_name: fullName.trim(), password } }),
    onSuccess: (joined) => {
      signInWithToken(joined.access_token!, joined.organization_id);
      router.replace("/ask");
    },
  });

  const here = `/invite?token=${encodeURIComponent(token)}`;
  const footer = { text: "", linkText: "Go to InsightBI", href: "/login" };

  if (!token || info.isError) {
    return (
      <AuthCard title="This invitation didn't work" subtitle="Ask the person who invited you to send a new one." footer={footer}>
        <Alert>{info.error?.message ?? "This link is missing its token. Open it again from the email."}</Alert>
      </AuthCard>
    );
  }
  if (!ready || info.isLoading || !info.data || (session && !me)) {
    return (
      <AuthCard title="Opening your invitation" subtitle="Just a moment…" footer={footer}>
        <Spinner label="Checking the link…" />
      </AuthCard>
    );
  }

  const invite = info.data;
  const title = `Join ${invite.organization}`;
  const subtitle = `${invite.invited_by ?? "Someone"} invited ${invite.email} to join as ${invite.role === "admin" ? "an admin" : "a member"}.`;

  // Signed in already.
  if (session && me) {
    if (me.user.email.toLowerCase() !== invite.email) {
      return (
        <AuthCard title={title} subtitle={subtitle} footer={footer}>
          <div className="space-y-4">
            <Alert kind="info">
              You&apos;re signed in as {me.user.email}. This invitation is for {invite.email}.
            </Alert>
            <Button className="w-full" variant="secondary" onClick={logout}>Log out and continue as {invite.email}</Button>
          </div>
        </AuthCard>
      );
    }
    return (
      <AuthCard title={title} subtitle={subtitle} footer={footer}>
        <div className="space-y-4">
          <Button className="w-full" loading={accept.isPending} onClick={() => accept.mutate()}>Join {invite.organization}</Button>
          {accept.isError && <Alert>{accept.error.message}</Alert>}
        </div>
      </AuthCard>
    );
  }

  // Has an account: log in, then come back here.
  if (invite.account_exists) {
    return (
      <AuthCard title={title} subtitle={subtitle} footer={footer}>
        <div className="space-y-4">
          <p className="text-sm text-text-secondary">You already have an InsightBI account. Log in as {invite.email} to accept.</p>
          <Link href={`/login?next=${encodeURIComponent(here)}`}
            className="block w-full rounded-lg bg-accent px-4 py-2 text-center text-sm font-medium text-white hover:opacity-90">
            Log in to accept
          </Link>
        </div>
      </AuthCard>
    );
  }

  // New here: create the account right from the invitation.
  return (
    <AuthCard title={title} subtitle={subtitle} footer={{ text: "Have an account with Google?", linkText: "Log in", href: `/login?next=${encodeURIComponent(here)}` }}>
      <form
        className="space-y-4"
        onSubmit={(e) => {
          e.preventDefault();
          register.mutate();
        }}
      >
        <Field label="Email" type="email" value={invite.email} disabled readOnly />
        <Field label="Your name" autoComplete="name" required value={fullName} onChange={(e) => setFullName(e.target.value)} />
        <Field label="Password" type="password" autoComplete="new-password" required minLength={8}
          hint="At least 8 characters" value={password} onChange={(e) => setPassword(e.target.value)} />
        {register.isError && <Alert>{register.error.message}</Alert>}
        <Button type="submit" className="w-full" loading={register.isPending} disabled={!fullName.trim() || password.length < 8}>
          Create account and join
        </Button>
      </form>
    </AuthCard>
  );
}

export default function InvitePage() {
  return (
    <Suspense fallback={null}>
      <Invite />
    </Suspense>
  );
}
