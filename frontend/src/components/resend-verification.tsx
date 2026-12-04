"use client";

import { useState } from "react";

import { Button } from "@/components/ui";
import { useAuth } from "@/lib/auth";

/** "Didn't get the email?" button. Shows the server's (deliberately generic) answer. */
export function ResendVerification({ email, label = "Resend email" }: { email: string; label?: string }) {
  const { resendVerification } = useAuth();
  const [status, setStatus] = useState<"idle" | "sending" | "sent" | "error">("idle");
  const [message, setMessage] = useState("");

  async function resend() {
    setStatus("sending");
    try {
      setMessage(await resendVerification(email));
      setStatus("sent");
    } catch (err) {
      setMessage((err as Error).message);
      setStatus("error");
    }
  }

  return (
    <div className="space-y-2">
      <Button type="button" variant="secondary" className="w-full" loading={status === "sending"} onClick={resend} disabled={!email}>
        {label}
      </Button>
      {status === "sent" && <p className="text-xs text-success">{message}</p>}
      {status === "error" && <p className="text-xs text-danger">{message}</p>}
    </div>
  );
}
