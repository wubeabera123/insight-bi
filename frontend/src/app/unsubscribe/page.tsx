"use client";

import { CircleCheck } from "lucide-react";
import { useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";

import { AuthCard } from "@/components/auth-card";
import { Alert, Button } from "@/components/ui";
import { api } from "@/lib/api";

/** Opened from the link in a report email. Asks for a click before unsubscribing:
 *  email scanners open links automatically, and must not unsubscribe anyone. */
function Unsubscribe() {
  const token = useSearchParams().get("token");
  const [state, setState] = useState<"ask" | "working" | "done" | "error">(token ? "ask" : "error");
  const [message, setMessage] = useState(token ? "" : "This link is missing its token. Open it again from the email.");

  async function confirm() {
    setState("working");
    try {
      const result = await api<{ report: string }>("/reports/unsubscribe", { json: { token } });
      setMessage(result.report);
      setState("done");
    } catch (err) {
      setMessage((err as Error).message);
      setState("error");
    }
  }

  const footer = { text: "", linkText: "Go to InsightBI", href: "/login" };
  if (state === "done") {
    return (
      <AuthCard title="Unsubscribed" subtitle={`You won't receive "${message}" anymore.`} footer={footer}>
        <p className="flex items-center gap-2 text-sm text-success">
          <CircleCheck className="size-5" aria-hidden /> Done. Other reports you receive are not affected.
        </p>
      </AuthCard>
    );
  }
  if (state === "error") {
    return (
      <AuthCard title="This link didn't work" subtitle="It may have been copied incompletely." footer={footer}>
        <Alert>{message}</Alert>
      </AuthCard>
    );
  }
  return (
    <AuthCard title="Unsubscribe from this report?" subtitle="You'll stop receiving this scheduled report by email." footer={footer}>
      <Button className="w-full" loading={state === "working"} onClick={confirm}>Unsubscribe</Button>
    </AuthCard>
  );
}

export default function UnsubscribePage() {
  return (
    <Suspense fallback={null}>
      <Unsubscribe />
    </Suspense>
  );
}
