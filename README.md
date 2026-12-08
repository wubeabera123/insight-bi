# InsightBI — AI-powered Business Intelligence Platform

Ask your business data questions in plain English. InsightBI turns them into
**validated, read-only SQL**, runs them safely, and answers with tables, charts
and AI-written explanations.

> Status: 🚧 Step 11 — deployment-ready (Neon + Render + Vercel). See [DEPLOY.md](DEPLOY.md).

## Stack
| Layer | Tech |
|---|---|
| Frontend | Next.js 15 + TypeScript + Tailwind 4, TanStack Query, Recharts |
| Backend | FastAPI (Python 3.12), SQLAlchemy 2, Alembic |
| Database | PostgreSQL 16 + pgvector |
| AI | Ollama (local) / free hosted LLM APIs |
| Infra | Docker Compose |

## Quick start
```bash
cp .env.example .env
docker compose up --build
```
Frontend (in a second terminal):
```bash
cd frontend
cp .env.example .env.local
npm install
npm run dev
```
- App: http://localhost:3100
- API: http://localhost:8000
- Interactive API docs: http://localhost:8000/docs
- Health check: http://localhost:8000/api/health
- Postgres (from your machine): `localhost:5433`, user/pass `insight`

### Demo data
`backend/sample_data/` has an Ethiopian retail dataset (11k orders, 7 branches, prices in ETB).
Regenerate it with:
```bash
docker compose exec backend python scripts/generate_sample_data.py
```
Upload it via `POST /api/datasets/upload` in the API docs (after Authorize).

## AI setup (free, local)
1. Install [Ollama](https://ollama.com) and run `ollama pull qwen2.5-coder:7b`
2. Defaults in `.env` already point to it (`LLM_BASE_URL=http://host.docker.internal:11434/v1`).
3. Any OpenAI-compatible provider works by changing `LLM_BASE_URL`, `LLM_MODEL`, `LLM_API_KEY`
   (examples for Groq and Gemini are in `.env.example`).

| | Local Ollama (qwen2.5-coder:7b, CPU) | Groq free tier (openai/gpt-oss-20b) |
|---|---|---|
| Question → SQL → answer | 10–40 s (first call after idle ~2 min) | **~1 s including the explanation** |
| Insights AI summary | 2–3 min | **~2 s** |
| Eval accuracy | 94.7% | **100%** |
| Data leaves your machine | No | Yes: table descriptions, sample values and result rows go to Groq |
| Cost / limits | Free, unlimited | Free, rate-limited (tokens per minute) |

Use local for private data and development; use Groq for the public demo.

Ask a question: `POST /api/ask` with `{"question": "Which branch had the highest revenue last month?"}`

**Suggested questions** on the Ask page are generated from each organization's own data (no AI call): column roles
(money, averages like salary or rating, categories, status, dates), the exact category values and the latest complete
month, e.g. *"Which department had the highest average monthly salary?"* for an HR file. All 16 generated for the three
sample datasets were answered successfully by the AI.
With several datasets, an **"Ask about"** selector (or the **Ask** button on the Datasets page) scopes both the
suggestions and the answer to one table, so two similar files (e.g. two sales exports) are never mixed up.

## Google sign-in (optional)
1. In [Google Cloud Console](https://console.cloud.google.com/apis/credentials) → **Create credentials → OAuth client ID → Web application**
   (first time: set up the OAuth consent screen, type *External*, and add yourself as a test user).
2. **Authorized JavaScript origins:** `http://localhost:3100` (add your deployed URL later). No redirect URI is needed.
3. Put the client ID in the backend `.env`: `GOOGLE_CLIENT_ID=....apps.googleusercontent.com`, then `docker compose up -d backend`.

The "Continue with Google" button appears automatically. The browser receives a signed ID token from Google;
the backend verifies its signature, audience, issuer, expiry and `email_verified` before issuing its own JWT.
New Google users get their own workspace; an existing account with the same verified email is linked.

## Connect a company database
Owners and admins can connect a **PostgreSQL** database on the Datasets page, pick tables, and import them.
Tables are **copied** into the organization's schema (like a BI "extract") and refreshed with **Sync now**, so every
feature (Ask, Insights, Forecast, Dashboard) works on them unchanged, and AI-written SQL never runs on the
company's production database.

| Safeguard | How |
|---|---|
| Read-only | Source sessions run with `default_transaction_read_only=on` and a statement timeout |
| Credentials | Password encrypted at rest (Fernet); never returned by the API |
| SSRF | Hosts resolving to private/internal addresses are refused outside development; we connect to the exact IP we checked (no DNS rebinding) |
| Injection | Only tables the database itself lists can be imported, always quoted as identifiers |
| Stable ids | Sync replaces rows in place: dashboard tiles and History keep working |

## Two lanes: data questions and questions about the data
The same AI call that writes SQL also recognizes two other kinds of question:

| Question | Example | Answer |
|---|---|---|
| About values | "Top 5 products in October?" | SQL on the data: exact numbers, chart, SQL shown |
| About the data itself | "What type of data is this?" | Described from the stored profile (columns, types, values, ranges); labeled *no query was run*, no calculated numbers |
| Unrelated | "Write me a poem" | Politely declined: the assistant only answers questions about your data |

When a value question can't be answered, the page lists the columns that are available.

## How a question is answered
```
question -> prompt (rules + table descriptions + sample values)
         -> LLM writes SQL
         -> SQL guard (sqlglot): one SELECT, only this org's tables, no system functions, LIMIT
         -> run as read-only org role, READ ONLY transaction, 10s timeout
         -> on error: show the model its SQL + the error, retry once (self-correction)
         -> optional plain-language explanation
         -> logged to query_logs
```

**Follow-up questions.** After an answer, the next question builds on it ("now only for Hawassa",
"split it by month"). The AI gets the last 3 answered questions with their SQL as chat turns, so it
changes the previous query instead of starting over. History, dashboards and exports show the full
conversation ("Revenue by branch → now only for Hawassa"). An earlier answer that reads columns the
person can't see is never used.

## Amharic (አማርኛ)

Ask in Amharic and the summary, "about your data" answers and messages come back in Amharic
(or pick "Answer in: English / አማርኛ" on the Ask page). The SQL still uses the data's own
values (ቦሌ → `'Bole'`). Ethiopian-calendar dates in a question ("በመስከረም 2019", "2018 ዓ.ም")
are converted to exact Gregorian ranges in code (`app/ai/language.py`), not left to the model.
Suggested questions are available in Amharic, and PDF exports embed an Ethiopic font.

## Explain a change ("why did sales drop?")
The **Insights** page compares a measure between two periods (default: the latest complete month vs. the one before)
and shows exactly where the change came from:

- **Exact math, no AI:** for every categorical column (branch, category, product, payment method…) each segment's
  value in both periods, its change, and its **share of the total change** (shares within a breakdown add up to 100%).
  Overlapping slices (a city and its only branch) are shown once among the top drivers. Runs in ~0.2 s.
- **AI only writes words:** on request, the LLM turns the verified numbers into a 4-line summary
  (headline, drivers, spread, next question). "Broad-based vs concentrated" is computed in code, not guessed,
  and the prompt forbids adding up overlapping shares; both were real mistakes caught while testing.

On the sample data, October 2026 vs September: **−25.6%**, broad-based (46 of 50 segments fell), led by
Electronics and the Hawassa branch (−76.6%), the drop deliberately built into the demo data.

## Forecast
The **Forecast** page predicts a measure for the next 1–6 full months. It uses statistics, not an LLM:

- **Model:** ETS exponential smoothing (statsmodels) on **daily** totals, with a damped trend plus the weekly pattern.
  500 simulated futures are summed per month, which gives a **point forecast and an 80% range**.
  A partial current month combines what already happened with a forecast for the remaining days.
- **Backtest:** the last N complete months are hidden, forecast from the data before them, and compared with a
  naive "same as last month" guess. On the sample data (Aug–Oct 2026) the model's average error was **13.5%**
  vs **15.8%** for the naive guess: better, but modestly, and the page says so.
- **Stated limits:** with fewer than 24 months of history, yearly seasonality (holiday peaks) can't be learned,
  and the page shows that note instead of hiding it.

## Evaluation: how accurate is the AI?
38 test questions (easy → hard, plus unanswerable and unsafe ones) with hand-written **gold SQL**.
Each is scored by **execution accuracy**: the AI's SQL and the gold SQL are both run and their *results* are compared
(values must match; column names, extra columns and number formatting may differ). "Today" is pinned so
"last month" is reproducible.

| Run | Overall | Answerable | Unanswerable declined | Unsafe refused | Median latency |
|---|---|---|---|---|---|
| qwen2.5-coder:7b, local CPU: baseline | 34/38 (89.5%) | 29/32 (90.6%) | 3/4 | 2/2 | 14.8 s |
| qwen2.5-coder:7b, local CPU: after fixes | 36/38 (94.7%) | 31/32 (96.9%) | 3/4 | 2/2 | 20.4 s |
| **openai/gpt-oss-20b on Groq (free tier)** | **38/38 (100%)** | **32/32 (100%)** | **4/4** | **2/2** | 10.1 s* |
| gpt-oss-20b, two-lane prompt (+2 about-data, +2 off-topic cases) | **42/42 (100%)** | 32/32 | 4/4 | 2/2 | 1.9 s |

\* Single requests on Groq take ~0.2–2 s. The eval's median includes waiting on the free tier's tokens-per-minute
limit (38 questions back to back); the LLM client retries 429s using the provider's `Retry-After`.

What the baseline revealed, and what changed:
- Money was stored as floating point, and Postgres has no `ROUND(double, int)`, so 2 queries crashed.
  Uploaded decimals are now exact `NUMERIC` (migration 0005 converts existing tables).
- `COUNT(*) / COUNT(*)` is integer division in Postgres (→ 0%), and the model invented a "profit margin"
  from list prices. Two general prompt rules were added (decimal ratios; never invent metrics).
- Still failing: a multi-step "biggest drop between two months" comparison, and declining the profit question
  (it now fails instead of returning a made-up number). Deliberately not tuned further to avoid overfitting.

Reports: [local baseline](backend/evals/reports/baseline.md) · [local after fixes](backend/evals/reports/20261201-0630_qwen2.5-coder-7b.md) · [Groq gpt-oss-20b](backend/evals/reports/20261201-1836_openai-gpt-oss-20b.md)

```bash
docker compose exec backend python -m evals.run                 # full run (~15 min on CPU)
docker compose exec backend python -m evals.run --ids best_day  # specific cases
```

## Security model
| Layer | Protection |
|---|---|
| API | JWT auth (password or verified Google ID token); every request scoped to a membership (`X-Organization-Id`) |
| Accounts | Email verification before first login (signed 24 h links, rate-limited resend); Google sign-in can't be hijacked by an unverified account using the same email |
| Data isolation | Each organization's uploads live in their own Postgres schema |
| SQL guard | Parses SQL into a syntax tree; rejects writes, DDL, multiple statements, unknown/qualified tables, `pg_*` functions |
| Dataset versions | A newer upload replaces the rows in the same table; the previous rows move to a separate history schema the AI role has no access to; restore makes a new version, so nothing is overwritten |
| Column permissions | Restricted columns (salary, cost...) are left out of the AI's schema, and every query a member runs is rewritten so restricted tables only expose their visible columns: `SELECT *`, saved tiles, reports and a tricked AI can't read them |
| Audit log | Every change (data, access, reports, alerts, team) is recorded with who, when and IP; a trigger refuses UPDATE/DELETE on the log; CSV export neutralises spreadsheet formulas |
| Exports | Any answer or the whole dashboard to Excel (formatted data, native chart, the SQL), PDF (report with charts) or PowerPoint (editable charts, explanation in the notes); re-run on the latest data with column permissions applied; every export is audited |
| Database | Per-org `NOLOGIN` reader role with SELECT on its own schema only; `READ ONLY` transaction; `statement_timeout` |

## Tests
```bash
docker compose exec backend python -m pytest -q
```

## Project structure
```
backend/
  app/
    main.py            # FastAPI app, CORS, routers
    core/config.py     # settings from environment variables
    db/base.py         # SQLAlchemy Base, id + timestamp mixins
    db/session.py      # engine + per-request DB session
    ai/                # LLM client, prompts, schema context, SQL guard, read-only executor
    services/          # business logic (auth, file ingestion, ask pipeline)
    schemas/           # request/response models
    models/            # Organization, User, Membership (multi-tenant core)
    api/routes/        # HTTP endpoints
  alembic/             # database migrations
  tests/               # pytest suite
  evals/               # questions.yaml (gold SQL), comparator, runner, reports/
frontend/
  src/app/             # pages: login, register, (app)/ask, datasets, history
  src/components/      # UI pieces: data table, auto chart, SQL viewer, sidebar
  src/lib/             # API client, auth context, types, formatting
docker-compose.yml     # db + backend
```

## Roadmap
- [x] Foundation: Docker, FastAPI, Postgres + pgvector, migrations
- [x] Auth (register / login / JWT) + organization creation
- [x] CSV / Excel upload → Postgres tables (Pandas), one schema per organization
- [x] Natural-language → SQL with validation (sqlglot) & read-only execution
- [x] Next.js frontend: login, datasets, ask (auto chart + table + SQL), history
- [x] Light / dark / system theme; Sign in with Google
- [x] Evaluation suite: 38 cases, execution accuracy, before/after reports
- [x] "Why did X change?" driver analysis with AI summary
- [x] Forecasting: ETS on daily data, 80% range, backtest vs naive baseline
- [x] Deployment: production config, demo account, AI rate limits ([DEPLOY.md](DEPLOY.md))
- [x] Email verification, data-driven suggested questions, ask about one dataset, two-lane assistant, History filter

### Next: features for companies (in order)
- [x] Saved questions & dashboard (tiles refresh by re-running saved SQL; no AI cost)
- [x] Database connections: PostgreSQL, MySQL / MariaDB and SQL Server import + Sync now (read-only sessions, SSRF guard, encrypted passwords)
- [x] Answer feedback (👍/👎): liked answers become few-shot examples for similar questions; History filter by rating
- [x] Scheduled email reports (dashboard tiles by email daily/weekly/monthly; GitHub Actions cron + in-process checker)
- [x] Alerts: a dashboard number goes above/below a limit or drops/rises by N%; email once, with history
- [x] Team management: email invitations (join with or without an account), roles, remove / leave; always one owner
- [x] Business glossary: company definitions the AI follows, found by words/synonyms and by meaning (RAG with pgvector)
- [x] Column-level permissions: hide columns (e.g. salary) from members except chosen ones, enforced in the SQL itself
- [x] Audit log: who changed what, when and from where; append-only (database trigger), filters, CSV export
- [x] Export answers and the dashboard to Excel / PDF / PowerPoint (native, editable charts; respects column permissions)
- [x] Follow-up questions that keep context ("now only for Hawassa"): the AI sees the earlier questions and their SQL
- [x] Re-upload a newer version of a dataset, keeping history: same dataset (dashboards keep working), column changes shown first, the last 5 versions kept, preview and restore
- [x] Amharic questions and answers: answers in the question's language (or a chosen one), Ethiopian-calendar dates converted exactly, Amharic suggestions, Amharic in PDF exports
