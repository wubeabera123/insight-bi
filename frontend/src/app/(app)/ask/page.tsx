"use client";

import { useMutation, useQuery } from "@tanstack/react-query";
import {
  BookA,
  BookOpen,
  CircleCheck,
  CircleHelp,
  CircleX,
  CornerDownRight,
  GraduationCap,
  MessageCircleOff,
  MessageSquarePlus,
  Send,
  Sparkles,
  X,
} from "lucide-react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";

import { AnswerFeedback } from "@/components/answer-feedback";
import { DataTable } from "@/components/data-table";
import { DatasetFilter, newestFirst as sortNewestFirst } from "@/components/dataset-filter";
import { ExportMenu } from "@/components/export-menu";
import { ResultChart } from "@/components/result-chart";
import { SaveToDashboard } from "@/components/save-to-dashboard";
import { SqlBlock } from "@/components/sql-block";
import { Alert, Badge, Button, Card, PageHeader, Spinner } from "@/components/ui";
import { api } from "@/lib/api";
import { formatDuration, formatNumber } from "@/lib/format";
import type { AnswerLanguage, AskResponse, Dataset, Suggestion } from "@/lib/types";

type LanguageChoice = "auto" | AnswerLanguage;
const LANGUAGE_KEY = "insightbi.answerLanguage";
const LANGUAGES: { value: LanguageChoice; label: string; hint: string }[] = [
  { value: "auto", label: "Same as the question", hint: "Ask in Amharic to get the answer in Amharic" },
  { value: "en", label: "English", hint: "Always answer in English" },
  { value: "am", label: "አማርኛ", hint: "Always answer in Amharic" },
];

/** "Answer in: Same as the question / English / አማርኛ", remembered in this browser. */
function LanguagePicker({ value, onChange }: { value: LanguageChoice; onChange: (v: LanguageChoice) => void }) {
  return (
    <div className="mb-3 flex flex-wrap items-center gap-2" role="radiogroup" aria-label="Answer in">
      <span className="text-xs text-text-muted">Answer in:</span>
      {LANGUAGES.map((l) => (
        <button
          key={l.value}
          type="button"
          role="radio"
          aria-checked={value === l.value}
          lang={l.value === "am" ? "am" : undefined}
          onClick={() => onChange(l.value)}
          className={`rounded-full border px-3 py-1 text-xs font-medium ${
            value === l.value ? "border-accent bg-accent-soft text-accent" : "border-border text-text-secondary hover:text-text"
          }`}
        >
          {l.label}
        </button>
      ))}
      <span className="text-xs text-text-muted">{LANGUAGES.find((l) => l.value === value)?.hint}</span>
    </div>
  );
}

function useElapsedSeconds(running: boolean) {
  const [seconds, setSeconds] = useState(0);
  useEffect(() => {
    if (!running) return;
    setSeconds(0);
    const timer = setInterval(() => setSeconds((s) => s + 1), 1000);
    return () => clearInterval(timer);
  }, [running]);
  return seconds;
}

function Explanation({ result }: { result: AskResponse }) {
  const enabled = result.status === "success" && !!result.id && result.rows.length > 0;
  const { data, isLoading, error } = useQuery({
    queryKey: ["explain", result.id],
    queryFn: () => api<{ explanation: string | null }>(`/ask/${result.id}/explain`, { method: "POST" }),
    enabled,
    staleTime: Infinity,
    retry: 0,
  });
  if (!enabled) return null;
  return (
    <Card className="border-info-border bg-accent-soft/60">
      <div className="flex gap-3">
        <Sparkles className="mt-0.5 size-5 shrink-0 text-accent" aria-hidden />
        <div lang={result.language} className="text-sm leading-relaxed">
          {isLoading && <Spinner label="Writing a summary… (the table below is already final)" />}
          {error && <span className="text-text-secondary">Summary unavailable: {error.message}</span>}
          {data && (data.explanation ?? <span className="text-text-secondary">No summary for this result.</span>)}
        </div>
      </div>
    </Card>
  );
}

/** Plain text from the model: "- item" / "* item" lines become a list, the rest paragraphs. */
function FormattedText({ text }: { text: string }) {
  const blocks: { list: boolean; lines: string[] }[] = [];
  for (const raw of text.split("\n")) {
    const line = raw.trim();
    if (!line) continue;
    const bullet = /^[-*•]\s+/.test(line);
    const content = line.replace(/^[-*•]\s+/, "");
    const last = blocks[blocks.length - 1];
    if (last && last.list === bullet && bullet) last.lines.push(content);
    else blocks.push({ list: bullet, lines: [content] });
  }
  return (
    <div className="space-y-2">
      {blocks.map((b, i) =>
        b.list ? (
          <ul key={i} className="list-disc space-y-1 pl-5">
            {b.lines.map((l, j) => (
              <li key={j}>{l}</li>
            ))}
          </ul>
        ) : (
          <p key={i}>{b.lines[0]}</p>
        ),
      )}
    </div>
  );
}

/** When a question can't be answered, show what CAN be asked about. */
function AvailableColumns({ datasets }: { datasets: Dataset[] }) {
  if (datasets.length === 0) return null;
  return (
    <div className="rounded-lg border border-border bg-surface p-3 text-sm">
      <p className="mb-2 font-medium">What your data contains</p>
      <ul className="space-y-1 text-text-secondary">
        {datasets.map((d) => (
          <li key={d.id}>
            <span className="font-medium text-text">{d.name}</span> ({formatNumber(d.row_count)} rows):{" "}
            {d.columns.map((c) => c.original_name).join(", ")}
          </li>
        ))}
      </ul>
    </div>
  );
}

/** Earlier questions of the conversation, oldest first (the latest answer is shown in full below). */
function Conversation({ turns }: { turns: AskResponse[] }) {
  if (turns.length === 0) return null;
  return (
    <ol className="mb-4 space-y-1.5 border-l-2 border-border pl-4 text-sm">
      {turns.map((t, i) => (
        <li key={t.id ?? i} className="text-text-secondary">
          <span className="font-medium text-text">{t.question}</span>
          <span className="ml-2 text-xs text-text-muted">
            {t.status === "success" ? `${formatNumber(t.row_count)} row${t.row_count === 1 ? "" : "s"}` : "no answer"}
          </span>
        </li>
      ))}
    </ol>
  );
}

function ResultView({ result, datasets }: { result: AskResponse; datasets: Dataset[] }) {
  const meta = (
    <div className="flex flex-wrap items-center gap-2 text-xs text-text-muted">
      {result.status === "success" && <Badge tone="success"><CircleCheck className="size-3" aria-hidden /> Answered</Badge>}
      {result.status === "failed" && <Badge tone="danger"><CircleX className="size-3" aria-hidden /> Failed</Badge>}
      {result.status === "cannot_answer" && <Badge tone="warning"><CircleHelp className="size-3" aria-hidden /> Not answerable</Badge>}
      {result.status === "about_data" && <Badge tone="accent"><BookOpen className="size-3" aria-hidden /> About your data</Badge>}
      {result.status === "off_topic" && <Badge tone="neutral"><MessageCircleOff className="size-3" aria-hidden /> Off topic</Badge>}
      <span>{formatDuration(result.duration_ms)}</span>
      <span>·</span>
      <span>{result.model}</span>
      {result.attempts > 1 && (
        <>
          <span>·</span>
          <span>self-corrected after {result.attempts - 1} failed attempt</span>
        </>
      )}
      {result.examples_used > 0 && (
        <>
          <span>·</span>
          <span className="inline-flex items-center gap-1" title="Similar answers your team marked correct were shown to the AI">
            <GraduationCap className="size-3.5" aria-hidden /> followed {result.examples_used} verified answer
            {result.examples_used > 1 ? "s" : ""}
          </span>
        </>
      )}
      {result.glossary_terms.length > 0 && (
        <>
          <span>·</span>
          <span className="inline-flex items-center gap-1" title="Your company's glossary definitions were given to the AI">
            <BookA className="size-3.5" aria-hidden /> followed definitions: {result.glossary_terms.join(", ")}
          </span>
        </>
      )}
    </div>
  );
  // Rated per answer; keyed by id so a new answer starts unrated.
  const feedback = result.id ? <AnswerFeedback key={result.id} logId={result.id} /> : null;

  if (result.status === "about_data") {
    return (
      <div className="space-y-3">
        {meta}
        <Card className="border-info-border bg-accent-soft/60">
          <div className="flex gap-3">
            <BookOpen className="mt-0.5 size-5 shrink-0 text-accent" aria-hidden />
            <div lang={result.language} className="min-w-0 text-sm leading-relaxed">
              <FormattedText text={result.explanation ?? ""} />
              <p className="mt-3 text-xs text-text-muted">
                General answer from the dataset&apos;s description — no query was run, so it contains no calculated numbers.
              </p>
            </div>
          </div>
        </Card>
        {feedback}
      </div>
    );
  }

  if (result.status === "off_topic") {
    return (
      <div className="space-y-3">
        {meta}
        <Alert kind="info" title="That's outside what I can help with">
          <span lang={result.language}>{result.error}</span>
        </Alert>
      </div>
    );
  }

  if (result.status === "cannot_answer") {
    return (
      <div className="space-y-3">
        {meta}
        <Alert kind="info" title="Your data can't answer this question">
          <span lang={result.language}>{result.error ?? "Try rephrasing, or upload a dataset that contains this information."}</span>
        </Alert>
        <AvailableColumns datasets={datasets} />
        {feedback}
      </div>
    );
  }

  if (result.status === "failed") {
    return (
      <div className="space-y-3">
        {meta}
        <Alert title="The AI could not produce a working query">{result.error}</Alert>
        {result.sql && <SqlBlock sql={result.sql} defaultOpen />}
        {feedback}
      </div>
    );
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        {meta}
        {result.id && result.rows.length > 0 && (
          <div className="flex flex-wrap items-start gap-2">
            <SaveToDashboard key={result.id} logId={result.id} />
            <ExportMenu path={`/export/answer/${result.id}`} />
          </div>
        )}
      </div>
      <Explanation result={result} />
      <ResultChart columns={result.columns} rows={result.rows} />
      {result.rows.length === 0 ? (
        <Alert kind="info">The query ran but returned no rows.</Alert>
      ) : (
        <div>
          <p className="mb-2 text-sm text-text-secondary">
            {formatNumber(result.row_count)} row{result.row_count === 1 ? "" : "s"}
            {result.truncated && " (showing the first 1,000)"}
          </p>
          <DataTable columns={result.columns} rows={result.rows} />
        </div>
      )}
      {result.sql && <SqlBlock sql={result.sql} />}
      {feedback}
    </div>
  );
}

function AskPageContent() {
  const searchParams = useSearchParams();
  const [question, setQuestion] = useState(searchParams.get("q") ?? "");
  // Which dataset to ask about: "" = all of them. Opened from the Datasets page as /ask?dataset=<id>.
  const [scope, setScope] = useState(searchParams.get("dataset") ?? "");
  const datasets = useQuery({ queryKey: ["datasets"], queryFn: () => api<Dataset[]>("/datasets") });
  const newestFirst = sortNewestFirst(datasets.data);
  const scopeDataset = newestFirst.find((d) => d.id === scope);
  const activeScope = scopeDataset ? scope : ""; // ignore an id that isn't (or is no longer) ours
  // Rendered only in the browser (inside Suspense, after useSearchParams), so localStorage is there.
  const [language, setLanguageState] = useState<LanguageChoice>(() => {
    const saved = typeof window === "undefined" ? null : window.localStorage.getItem(LANGUAGE_KEY);
    return saved === "en" || saved === "am" ? saved : "auto";
  });
  const setLanguage = (value: LanguageChoice) => {
    setLanguageState(value);
    window.localStorage.setItem(LANGUAGE_KEY, value);
  };
  const suggestionLanguage = language === "am" ? "am" : "en";

  // Built from the uploaded data's own columns and values; refreshes when datasets change.
  const datasetKey = datasets.data?.map((d) => `${d.id}:${d.version}`).join(",") ?? "";
  const suggestions = useQuery({
    queryKey: ["suggestions", datasetKey, activeScope, suggestionLanguage],
    queryFn: () =>
      api<Suggestion[]>(
        `/ask/suggestions?language=${suggestionLanguage}${activeScope ? `&dataset_id=${activeScope}` : ""}`,
      ),
    enabled: !!datasets.data?.length,
    staleTime: Infinity,
  });
  const multipleDatasets = new Set(suggestions.data?.map((s) => s.dataset_id)).size > 1;

  // The conversation: every answer so far, oldest first. A typed question follows up on the latest
  // answer ("now only for Hawassa") until the user starts a new question.
  const [turns, setTurns] = useState<AskResponse[]>([]);
  const [followUp, setFollowUp] = useState(true);
  const latest = turns.at(-1);
  const canFollowUp = latest?.status === "success" && !!latest.id;
  const followingUp = canFollowUp && followUp;

  const ask = useMutation({
    mutationFn: ({ q, datasetId, followUpOf }: { q: string; datasetId: string | null; followUpOf: string | null }) =>
      api<AskResponse>("/ask", {
        json: { question: q, explain: false, dataset_id: datasetId, follow_up_of: followUpOf, language },
      }),
    onSuccess: (result, { followUpOf }) => {
      setTurns((prev) => (followUpOf ? [...prev, result] : [result]));
      setFollowUp(true);
      setQuestion("");
    },
  });
  const elapsed = useElapsedSeconds(ask.isPending);

  /** Typed questions use the selected dataset and follow up on the latest answer;
   * a suggestion always starts a new question about its own dataset. */
  function submit(q: string, datasetId: string | null = activeScope || null, fresh = false) {
    const trimmed = q.trim();
    if (trimmed.length < 3 || ask.isPending) return;
    setQuestion(trimmed);
    ask.mutate({ q: trimmed, datasetId, followUpOf: !fresh && followingUp && latest?.id ? latest.id : null });
  }

  function startOver() {
    setTurns([]);
    setQuestion("");
    ask.reset();
  }

  const noData = datasets.data && datasets.data.length === 0;

  return (
    <>
      <PageHeader title="Ask your data" description="Ask a business question in plain English. You'll get the answer, a chart and the SQL used." />

      {noData && (
        <div className="mb-6">
          <Alert kind="info">
            You have no datasets yet. <Link href="/datasets" className="font-medium underline">Upload a CSV or Excel file</Link> first.
          </Alert>
        </div>
      )}

      <DatasetFilter
        datasets={newestFirst}
        value={activeScope}
        onChange={(id) => {
          setScope(id);
          startOver(); // a conversation is about one set of data
        }}
        label="Ask about"
      />
      <LanguagePicker value={language} onChange={setLanguage} />

      <form
        onSubmit={(e) => {
          e.preventDefault();
          submit(question);
        }}
        className="mb-4"
      >
        {canFollowUp && (
          <div className="mb-2 flex flex-wrap items-center gap-2 text-xs">
            {followingUp ? (
              <span className="inline-flex min-w-0 items-center gap-1.5 rounded-full bg-accent-soft px-2.5 py-1 text-accent">
                <CornerDownRight className="size-3.5 shrink-0" aria-hidden />
                <span className="truncate">Following up on: {latest.question}</span>
                <button type="button" onClick={() => setFollowUp(false)} aria-label="Ask a new question instead" className="rounded-full hover:bg-accent/10">
                  <X className="size-3.5" aria-hidden />
                </button>
              </span>
            ) : (
              <button type="button" onClick={() => setFollowUp(true)} className="inline-flex items-center gap-1.5 text-text-muted hover:text-accent">
                <CornerDownRight className="size-3.5" aria-hidden /> Follow up on the last answer
              </button>
            )}
            {turns.length > 0 && (
              <button type="button" onClick={startOver} className="inline-flex items-center gap-1.5 text-text-muted hover:text-accent">
                <MessageSquarePlus className="size-3.5" aria-hidden /> New conversation
              </button>
            )}
          </div>
        )}
        <div className="flex flex-col gap-3 rounded-xl border border-border bg-surface p-3 shadow-sm focus-within:border-accent focus-within:ring-2 focus-within:ring-accent/20 sm:flex-row sm:items-end">
          <label htmlFor="question" className="sr-only">Your question</label>
          <textarea
            id="question"
            rows={2}
            maxLength={500}
            value={question}
            onChange={(e) => setQuestion(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && !e.shiftKey) {
                e.preventDefault();
                submit(question);
              }
            }}
            placeholder={
              followingUp
                ? language === "am"
                  ? "ተከታይ ጥያቄ ይጠይቁ፣ ለምሳሌ «አሁን ለቦሌ ብቻ» ወይም «በወር ከፋፍለህ አሳየኝ»"
                  : 'Ask a follow-up, e.g. "now only for last month" or "split it by branch"'
                : language === "am"
                  ? `ጥያቄዎን በአማርኛ ይጻፉ፣ ለምሳሌ ${suggestions.data?.[0]?.question ?? "ባለፈው ወር በብዛት የተሸጠው ምርት የትኛው ነው?"}`
                  : scopeDataset
                ? `Ask about "${scopeDataset.name}", e.g. ${suggestions.data?.[0]?.question ?? ""}`
                : `e.g. ${suggestions.data?.[0]?.question ?? "Which product sold the most last month?"}`
            }
            className="min-h-12 flex-1 resize-none bg-transparent px-1 text-sm outline-none"
          />
          <Button type="submit" loading={ask.isPending} disabled={question.trim().length < 3 || !!noData}>
            {!ask.isPending && <Send className="size-4" aria-hidden />} Ask
          </Button>
        </div>
      </form>

      {suggestions.data && suggestions.data.length > 0 && (
        <div className="mb-8">
          <p className="mb-2 text-xs text-text-muted">
            {scopeDataset ? `Suggested for "${scopeDataset.name}"` : "Suggested from your data"}
          </p>
          <div className="flex flex-wrap gap-2">
            {suggestions.data.map((s) => (
              <button
                key={`${s.dataset_id}:${s.question}`}
                type="button"
                disabled={ask.isPending}
                onClick={() => submit(s.question, s.dataset_id, true)}
                lang={suggestionLanguage}
                className="rounded-full border border-border bg-surface px-3 py-1 text-xs text-text-secondary hover:border-accent hover:text-accent disabled:opacity-50"
              >
                {s.question}
                {multipleDatasets && <span className="ml-1.5 text-text-muted">· {s.dataset}</span>}
              </button>
            ))}
          </div>
        </div>
      )}

      {ask.isPending && (
        <Card>
          <Spinner label={`Thinking… ${elapsed}s`} />
          <p className="mt-2 text-xs text-text-muted">
            The AI writes SQL, it is checked for safety, then run read-only on your data. Local models on a CPU can take 10–40 seconds.
          </p>
        </Card>
      )}
      {ask.isError && <Alert>{ask.error.message}</Alert>}
      {latest && (
        <section aria-label="Answer" className={ask.isPending ? "mt-4 opacity-60" : undefined}>
          <Conversation turns={turns.slice(0, -1)} />
          <h2 className="mb-3 font-medium">
            {turns.length > 1 && <CornerDownRight className="mr-1.5 inline size-4 text-text-muted" aria-hidden />}
            {latest.question}
          </h2>
          <ResultView key={latest.id ?? turns.length} result={latest} datasets={scopeDataset ? [scopeDataset] : newestFirst} />
        </section>
      )}
    </>
  );
}

export default function AskPage() {
  // useSearchParams needs a Suspense boundary in the App Router.
  return (
    <Suspense fallback={<Spinner label="Loading…" />}>
      <AskPageContent />
    </Suspense>
  );
}
