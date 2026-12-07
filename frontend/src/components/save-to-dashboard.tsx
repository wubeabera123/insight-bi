"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { CircleCheck, LayoutDashboard } from "lucide-react";
import Link from "next/link";

import { Button } from "@/components/ui";
import { api } from "@/lib/api";

/** Saves an answered question (by its log id) as a dashboard tile. */
export function SaveToDashboard({ logId }: { logId: string }) {
  const queryClient = useQueryClient();
  const save = useMutation({
    mutationFn: () => api("/dashboard/tiles", { json: { log_id: logId } }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["dashboard-tiles"] }),
  });

  if (save.isSuccess) {
    return (
      <span className="inline-flex items-center gap-2 text-sm text-success">
        <CircleCheck className="size-4" aria-hidden /> Saved
        <Link href="/dashboard" className="font-medium text-accent hover:underline">
          View dashboard
        </Link>
      </span>
    );
  }
  return (
    <span className="inline-flex items-center gap-2">
      <Button variant="secondary" loading={save.isPending} onClick={() => save.mutate()}>
        {!save.isPending && <LayoutDashboard className="size-4" aria-hidden />} Save to dashboard
      </Button>
      {save.isError && <span className="text-xs text-danger">{save.error.message}</span>}
    </span>
  );
}
