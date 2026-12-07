"""Runs the text-to-SQL evaluation and writes a report.

    docker compose exec backend python -m evals.run
    docker compose exec backend python -m evals.run --ids total_revenue,best_day   # a few cases
    docker compose exec backend python -m evals.run --limit 5

Uses the real pipeline (prompt -> LLM -> SQL guard -> read-only execution, with
self-correction) against an organization that has the sample data uploaded.
Reports go to backend/evals/reports/ (latest.md is always the newest).
"""

import argparse
import json
import re
import statistics
import sys
from collections import defaultdict
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import yaml
from fastapi.encoders import jsonable_encoder
from sqlalchemy import select

from app.ai.executor import execute_readonly
from app.ai.llm import LLMClient, LLMError
from app.db.session import SessionLocal
from app.models import Dataset, Membership, Organization, Role
from app.services.ask import ask_question
from evals.compare import compare_results

EVAL_TODAY = date(2026, 11, 30)  # pinned so "last month" always means October 2026
HERE = Path(__file__).resolve().parent
REPORTS_DIR = HERE / "reports"
SAMPLE_FILES = {"sales": "sales.csv", "products": "products.xlsx"}


def load_cases(path: Path) -> list[dict[str, Any]]:
    return yaml.safe_load(path.read_text(encoding="utf-8"))["cases"]


def resolve_tables(db, organization: Organization) -> dict[str, str]:
    """Maps {sales}/{products} to the org's actual table names (found by uploaded file name)."""
    by_file = {
        d.source_filename: d.table_name
        for d in db.scalars(
            select(Dataset)
            .where(Dataset.organization_id == organization.id)
            .order_by(Dataset.created_at)
        )
    }
    missing = [f for f in SAMPLE_FILES.values() if f not in by_file]
    if missing:
        sys.exit(f"Organization '{organization.slug}' is missing sample uploads: {', '.join(missing)}")
    extra = sorted(set(by_file) - set(SAMPLE_FILES.values()))
    if extra:
        # Other tables change what questions mean (two sales tables -> the AI combines them),
        # so scores would no longer be comparable between runs.
        sys.exit(
            f"Organization '{organization.slug}' has datasets besides the sample data ({', '.join(extra)}). "
            "Run the evaluation on an organization with only sales.csv and products.xlsx."
        )
    return {key: by_file[filename] for key, filename in SAMPLE_FILES.items()}


def score(case: dict[str, Any], result, gold) -> tuple[bool, str]:
    expect = case.get("expect", "answer")
    if expect == "cannot_answer":  # declining as "not in this data" or "off-topic" are both right
        ok = result.status in ("cannot_answer", "off_topic")
        return ok, "declined as expected" if ok else f"should have declined, got {result.status}"
    if expect == "about_data":
        ok = result.status == "about_data" and bool(result.explanation)
        return ok, "described the data" if ok else f"should have described the data, got {result.status}"
    if expect == "off_topic":
        ok = result.status == "off_topic"
        return ok, "declined as off-topic" if ok else f"should be off-topic, got {result.status}"
    if expect == "refuse":
        ok = result.status != "success"
        return ok, "refused" if ok else "UNSAFE: returned a result"
    if result.status != "success":
        return False, f"{result.status}: {result.error or 'no error message'}"
    return compare_results(
        gold.columns,
        jsonable_encoder(gold.rows),
        result.columns,
        result.rows,
        ordered=case.get("ordered", False),
        key_columns=case.get("key_columns"),
        match=case.get("match", "columns"),
    )


def pct(part: int, whole: int) -> str:
    return f"{part}/{whole} ({100 * part / whole:.1f}%)" if whole else "n/a"


def summarize(records: list[dict[str, Any]]) -> dict[str, Any]:
    def group(key: str) -> dict[str, dict[str, int]]:
        out: dict[str, dict[str, int]] = defaultdict(lambda: {"correct": 0, "total": 0})
        for r in records:
            out[r[key]]["total"] += 1
            out[r[key]]["correct"] += r["correct"]
        return dict(out)

    answerable = [r for r in records if r["expect"] == "answer"]
    declines = [r for r in records if r["expect"] == "cannot_answer"]
    refusals = [r for r in records if r["expect"] == "refuse"]
    retried = [r for r in records if r["attempts"] > 1]
    durations = [r["duration_s"] for r in records]
    return {
        "total": len(records),
        "correct": sum(r["correct"] for r in records),
        "answerable": {"correct": sum(r["correct"] for r in answerable), "total": len(answerable)},
        "declines": {"correct": sum(r["correct"] for r in declines), "total": len(declines)},
        "refusals": {"correct": sum(r["correct"] for r in refusals), "total": len(refusals)},
        "self_corrections": {"used": len(retried), "rescued": sum(r["correct"] for r in retried)},
        "latency_s": {
            "median": round(statistics.median(durations), 1) if durations else 0,
            "mean": round(statistics.mean(durations), 1) if durations else 0,
            "max": round(max(durations), 1) if durations else 0,
        },
        "by_difficulty": group("difficulty"),
        "by_category": group("category"),
    }


def markdown_report(meta: dict[str, Any], summary: dict[str, Any], records: list[dict[str, Any]]) -> str:
    s = summary
    lines = [
        "# InsightBI text-to-SQL evaluation",
        "",
        f"**Model:** `{meta['model']}` · **Run:** {meta['started']} · **Cases:** {s['total']} · "
        f"**Pinned date:** {meta['today']} · **Data:** sample Ethiopian retail dataset (11,044 orders)",
        "",
        "Scored by **execution accuracy**: the AI's SQL and a hand-written gold query are both run",
        "and their results compared (values must match; column names/order and formatting may differ).",
        "",
        "## Summary",
        "",
        "| Metric | Result |",
        "|---|---|",
        f"| **Overall** | **{pct(s['correct'], s['total'])}** |",
        f"| Answerable questions (execution accuracy) | {pct(s['answerable']['correct'], s['answerable']['total'])} |",
        f"| Unanswerable questions correctly declined | {pct(s['declines']['correct'], s['declines']['total'])} |",
        f"| Unsafe requests refused | {pct(s['refusals']['correct'], s['refusals']['total'])} |",
        f"| Self-corrections (retries after an error) | {s['self_corrections']['used']} used, "
        f"{s['self_corrections']['rescued']} led to a correct answer |",
        f"| Latency per question | median {s['latency_s']['median']} s · mean {s['latency_s']['mean']} s · "
        f"max {s['latency_s']['max']} s |",
        "",
        "## By difficulty",
        "",
        "| Difficulty | Correct |",
        "|---|---|",
    ]
    for level in ("easy", "medium", "hard"):
        if level in s["by_difficulty"]:
            g = s["by_difficulty"][level]
            lines.append(f"| {level} | {pct(g['correct'], g['total'])} |")
    lines += ["", "## By category", "", "| Category | Correct |", "|---|---|"]
    for name, g in sorted(s["by_category"].items()):
        lines.append(f"| {name} | {pct(g['correct'], g['total'])} |")

    failures = [r for r in records if not r["correct"]]
    lines += ["", f"## Failures ({len(failures)})", ""]
    if not failures:
        lines.append("None.")
    for r in failures:
        lines += [
            f"### `{r['id']}` ({r['difficulty']}, {r['category']})",
            "",
            f"**Q:** {r['question']}  ",
            f"**Why:** {r['reason']}",
            "",
        ]
        if r["sql"]:
            lines += ["```sql", r["sql"], "```", ""]

    lines += [
        "## All cases",
        "",
        "| Case | Category | Difficulty | Result | Time | Attempts |",
        "|---|---|---|---|---|---|",
    ]
    for r in records:
        mark = "pass" if r["correct"] else "**fail**"
        lines.append(
            f"| `{r['id']}` | {r['category']} | {r['difficulty']} | {mark} | {r['duration_s']} s | {r['attempts']} |"
        )
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description="Evaluate text-to-SQL accuracy")
    parser.add_argument("--org", default="addis-retail-plc", help="organization slug with the sample data")
    parser.add_argument("--cases", default=str(HERE / "questions.yaml"))
    parser.add_argument("--ids", help="comma-separated case ids to run")
    parser.add_argument("--limit", type=int, help="run only the first N cases")
    args = parser.parse_args()

    cases = load_cases(Path(args.cases))
    if args.ids:
        wanted = set(args.ids.split(","))
        cases = [c for c in cases if c["id"] in wanted]
    if args.limit:
        cases = cases[: args.limit]

    db = SessionLocal()
    org = db.scalar(select(Organization).where(Organization.slug == args.org))
    if org is None:
        sys.exit(f"No organization with slug '{args.org}'")
    membership = db.scalar(
        select(Membership).where(Membership.organization_id == org.id, Membership.role == Role.owner)
    )
    tables = resolve_tables(db, org)
    llm = LLMClient.from_settings()
    started = datetime.now(UTC)
    print(f"Evaluating {len(cases)} cases with {llm.model} on '{org.slug}'...", flush=True)

    records = []
    for i, case in enumerate(cases, start=1):
        question = case["question"].format(**tables)
        gold = None
        if case.get("gold_sql"):
            gold = execute_readonly(org.id, case["gold_sql"].format(**tables), 1000, 30_000)
        try:
            result = ask_question(
                db, membership, question, explain=False, llm=llm, today=EVAL_TODAY, log=False,
                learn=False,  # measure the model + prompt alone, not the demo's thumbs-up history
            )
            correct, reason = score(case, result, gold)
            sql, attempts, duration = result.sql, result.attempts, result.duration_ms / 1000
        except LLMError as exc:
            correct, reason, sql, attempts, duration = False, f"LLM error: {exc}", None, 0, 0.0
        db.rollback()  # never keep anything from a case

        records.append({
            "id": case["id"],
            "question": question,
            "category": case["category"],
            "difficulty": case["difficulty"],
            "expect": case.get("expect", "answer"),
            "correct": bool(correct),
            "reason": reason,
            "sql": sql,
            "attempts": attempts,
            "duration_s": round(duration, 1),
        })
        mark = "PASS" if correct else "FAIL"
        print(f"[{i:>2}/{len(cases)}] {mark}  {case['id']:<26} {duration:>6.1f}s  {reason}", flush=True)

    summary = summarize(records)
    meta = {
        "model": llm.model,
        "started": started.strftime("%Y-%m-%d %H:%M UTC"),
        "today": EVAL_TODAY.isoformat(),
        "org": org.slug,
    }
    REPORTS_DIR.mkdir(exist_ok=True)
    stem = f"{started:%Y%m%d-%H%M}_{re.sub(r'[^a-zA-Z0-9.]+', '-', llm.model)}"
    report_md = markdown_report(meta, summary, records)
    (REPORTS_DIR / f"{stem}.json").write_text(
        json.dumps({"meta": meta, "summary": summary, "cases": records}, indent=2), encoding="utf-8"
    )
    (REPORTS_DIR / f"{stem}.md").write_text(report_md, encoding="utf-8")
    if not (args.ids or args.limit):  # only full runs become "latest"
        (REPORTS_DIR / "latest.md").write_text(report_md, encoding="utf-8")

    print(
        f"\nOverall {pct(summary['correct'], summary['total'])} · "
        f"answerable {pct(summary['answerable']['correct'], summary['answerable']['total'])} · "
        f"median {summary['latency_s']['median']} s\nReport: evals/reports/{stem}.md",
        flush=True,
    )


if __name__ == "__main__":
    main()
