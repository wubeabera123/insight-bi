# InsightBI — AI-powered Business Intelligence Platform

Ask your business data questions in plain English. InsightBI turns them into
**validated, read-only SQL**, runs them safely, and answers with tables, charts
and AI-written explanations.

> Status: 🚧 Step 2 — authentication & organizations.

## Stack
| Layer | Tech |
|---|---|
| Frontend | Next.js + TypeScript + Tailwind (coming next) |
| Backend | FastAPI (Python 3.12), SQLAlchemy 2, Alembic |
| Database | PostgreSQL 16 + pgvector |
| AI | Ollama (local) / free hosted LLM APIs |
| Infra | Docker Compose |

## Quick start
```bash
cp .env.example .env
docker compose up --build
```
- API: http://localhost:8000
- Interactive API docs: http://localhost:8000/docs
- Health check: http://localhost:8000/api/health
- Postgres (from your machine): `localhost:5433`, user/pass `insight`

## Project structure
```
backend/
  app/
    main.py            # FastAPI app, CORS, routers
    core/config.py     # settings from environment variables
    db/base.py         # SQLAlchemy Base, id + timestamp mixins
    db/session.py      # engine + per-request DB session
    models/            # Organization, User, Membership (multi-tenant core)
    api/routes/        # HTTP endpoints
  alembic/             # database migrations
docker-compose.yml     # db + backend
```

## Roadmap
- [x] Foundation: Docker, FastAPI, Postgres + pgvector, migrations
- [x] Auth (register / login / JWT) + organization creation
- [ ] CSV / Excel upload → Postgres tables (Pandas)
- [ ] Natural-language → SQL with validation (sqlglot) & read-only execution
- [ ] Charts + Next.js frontend
- [ ] Evaluation suite (accuracy of generated SQL)
- [ ] Forecasting, "why did X change?" analysis
- [ ] Export to PDF / Excel, RAG over business docs
