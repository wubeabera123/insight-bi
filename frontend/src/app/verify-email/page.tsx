"use client";

import { CircleCheck } from "lucide-react";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useRef, useState } from "react";

import { AuthCard } from "@/components/auth-card";
import { ResendVerification } from "@/components/resend-verification";
import { Alert, Field, Spinner } from "@/components/ui";
import { useAuth } from "@/lib/auth";

/** Opened from the link in the verification email: confirms the address and logs in. */
function VerifyEmail() {
  const router = useRouter();
  const token = useSearchParams().get("token");
  const { verifyEmail } = useAuth();
  const [state, setState] = useState<"checking" | "done" | "error">(token ? "checking" : "error");
  const [error, setError] = useState(token ? "" : "This link is missing its token. Open it again from the email.");
  const [email, setEmail] = useState("");
  const started = useRef(false); // React dev mode runs effects twice: verify only once

  useEffect(() => {
    if (!token || started.current) return;
    started.current = true;
    verifyEmail(token)
      .then(() => {
        setState("done");
        setTimeout(() => router.replace("/datasets"), 1500); // a new account's first step: add data
      })
      .catch((err: Error) => {
        setError(err.message);
        setState("error");
      });
  }, [token, verifyEmail, router]);

  if (state === "checking") {
    return (
      <AuthCard title="Confirming your email" subtitle="Just a moment…" footer={{ text: "", linkText: "Back to log in", href: "/login" }}>
        <Spinner label="Checking your link…" />
      </AuthCard>
    );
  }

  if (state === "done") {
    return (
      <AuthCard title="Email confirmed" subtitle="Your account is active." footer={{ text: "", linkText: "Continue", href: "/datasets" }}>
        <p className="flex items-center gap-2 text-sm text-success">
          <CircleCheck className="size-5" aria-hidden /> You&apos;re signed in. Taking you to your datasets…
        </p>
      </AuthCard>
    );
  }

  return (
    <AuthCard title="This link didn't work" subtitle="It may have expired (links last 24 hours) or been copied incompletely." footer={{ text: "", linkText: "Back to log in", href: "/login" }}>
      <div className="space-y-4">
        <Alert>{error}</Alert>
        <p className="text-sm text-text-secondary">Enter your email to get a new link:</p>
        <Field label="Email" type="email" autoComplete="email" value={email} onChange={(e) => setEmail(e.target.value)} />
        <ResendVerification email={email.trim()} label="Send a new link" />
      </div>
    </AuthCard>
  );
}

export default function VerifyEmailPage() {
  return (
    <Suspense fallback={null}>
      <VerifyEmail />
    </Suspense>
  );
}
