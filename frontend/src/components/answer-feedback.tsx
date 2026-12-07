"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { ThumbsDown, ThumbsUp } from "lucide-react";
import { useState } from "react";

import { Button } from "@/components/ui";
import { api } from "@/lib/api";
import type { Feedback } from "@/lib/types";

type Saved = { id: string; feedback: Feedback | null; feedback_note: string | null };

/** 👍 / 👎 on an answer. Clicking the active thumb again clears it. A 👎 can say what was wrong.
 *  Answers marked 👍 become examples the AI follows for similar questions. */
export function AnswerFeedback({
  logId,
  initial = null,
  initialNote = null,
  compact = false,
}: {
  logId: string;
  initial?: Feedback | null;
  initialNote?: string | null;
  compact?: boolean;
}) {
  const queryClient = useQueryClient();
  const [rating, setRating] = useState<Feedback | null>(initial);
  const [note, setNote] = useState(initialNote ?? "");
  const [savedNote, setSavedNote] = useState(initialNote ?? "");
  const [justRated, setJustRated] = useState(false);

  const save = useMutation({
    mutationFn: (body: { rating: Feedback | null; note?: string }) =>
      api<Saved>(`/ask/${logId}/feedback`, { method: "PUT", json: body }),
    onSuccess: (data) => {
      setRating(data.feedback);
      setSavedNote(data.feedback_note ?? "");
      setNote(data.feedback_note ?? "");
      setJustRated(true);
      queryClient.invalidateQueries({ queryKey: ["history"] });
    },
  });

  const rate = (value: Feedback) => save.mutate({ rating: rating === value ? null : value });
  const thumb = (value: Feedback, active: boolean) =>
    `inline-flex items-center justify-center rounded-lg border p-1.5 disabled:opacity-50 ${
      active
        ? value === "up"
          ? "border-success bg-success-soft text-success"
          : "border-danger-border bg-danger-soft text-danger"
        : "border-border text-text-secondary hover:text-text"
    }`;

  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center gap-2 text-sm">
        {!compact && <span className="text-text-secondary">Was this answer right?</span>}
        <button
          type="button"
          aria-label="Correct answer"
          aria-pressed={rating === "up"}
          title={rating === "up" ? "Marked correct (click to undo)" : "Correct answer"}
          disabled={save.isPending}
          onClick={() => rate("up")}
          className={thumb("up", rating === "up")}
        >
          <ThumbsUp className="size-4" aria-hidden />
        </button>
        <button
          type="button"
          aria-label="Wrong answer"
          aria-pressed={rating === "down"}
          title={rating === "down" ? "Marked wrong (click to undo)" : "Wrong answer"}
          disabled={save.isPending}
          onClick={() => rate("down")}
          className={thumb("down", rating === "down")}
        >
          <ThumbsDown className="size-4" aria-hidden />
        </button>
        {justRated && rating === "up" && (
          <span className="text-xs text-success">Thanks! Similar questions will follow this answer.</span>
        )}
        {save.isError && <span className="text-xs text-danger">{save.error.message}</span>}
      </div>

      {rating === "down" && (
        <form
          className="flex flex-wrap items-end gap-2"
          onSubmit={(e) => {
            e.preventDefault();
            save.mutate({ rating: "down", note });
          }}
        >
          <label className="min-w-56 flex-1">
            <span className="sr-only">What was wrong?</span>
            <input
              value={note}
              maxLength={500}
              onChange={(e) => setNote(e.target.value)}
              placeholder="What was wrong? e.g. revenue should exclude refunds (optional)"
              className="w-full rounded-lg border border-border bg-surface px-3 py-1.5 text-sm outline-none focus:border-accent"
            />
          </label>
          <Button type="submit" variant="secondary" loading={save.isPending} disabled={note.trim() === savedNote}>
            Save note
          </Button>
          {justRated && savedNote && note.trim() === savedNote && <span className="text-xs text-success">Noted.</span>}
        </form>
      )}
    </div>
  );
}
