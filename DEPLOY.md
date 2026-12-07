# Deploying the InsightBI demo (free tiers)

| Part | Service | Notes |
|---|---|---|
| Database | [Neon](https://neon.tech) | Postgres + pgvector, 0.5 GB free |
| Backend (FastAPI) | [Render](https://render.com) | Docker, free web service; sleeps after 15 min idle (~50 s wake-up, the login page explains it) |
| Frontend (Next.js) | [Vercel](https://vercel.com) | Root directory `frontend` |
| LLM | [Groq](https://console.groq.com) | `openai/gpt-oss-20b`, free tier |

Order matters: database → backend → frontend → back to the backend for CORS.

## 0. Push the code
Commit and push `main` to GitHub. Render and Vercel deploy from the repository.

## 1. Database: Neon
1. Sign up → **Create project**. Region: **AWS Europe Central 1 (Frankfurt)**, the same region as the Render service.
2. **Connect** → choose the **direct** connection (turn *Connection pooling* **off**) and copy the string:
   `postgresql://neondb_owner:…@ep-…eu-central-1.aws.neon.tech/neondb?sslmode=require`
   The app converts `postgresql://` to its driver format automatically.
   The business glossary uses the `vector` extension (pgvector); Neon includes it and the migrations enable it.

## 2. Backend: Render
1. Sign up with GitHub → **New → Blueprint** → select the `insight-bi` repository. Render reads [`render.yaml`](render.yaml).
2. Fill in the secrets it asks for:
   | Variable | Value |
   |---|---|
   | `DATABASE_URL` | the Neon string from step 1 |
   | `CORS_ORIGINS` | `https://example.com` for now (fixed in step 4) |
   | `LLM_API_KEY` | a **new** Groq key (create a separate key for production) |
   | `GOOGLE_CLIENT_ID` | your Google client ID, or empty to hide the Google button |
   | `DEMO_PASSWORD` | optional: set it to create a sample-data account (`demo@insightbi.app`); leave empty to skip |
3. **Apply**. The first deploy builds the image (~5 min) and runs the migrations (plus the sample-data account if `DEMO_PASSWORD` is set).
4. Check `https://<your-service>.onrender.com/api/health`, which should return `{"status":"ok","database":"ok"}`.

## 3. Frontend: Vercel
1. Sign up with GitHub → **Add New → Project** → import `insight-bi`.
2. **Root Directory:** `frontend` (the Next.js preset is detected).
3. **Environment variables:**
   | Variable | Value |
   |---|---|
   | `NEXT_PUBLIC_API_URL` | `https://<your-service>.onrender.com` |
4. **Deploy** and copy the site URL, e.g. `https://insight-bi.vercel.app`.

## 4. Allow the site to call the API
Render → service → **Environment** → set `CORS_ORIGINS` to the exact Vercel URL (no trailing slash) → **Save** (it redeploys).

## 5. Google sign-in (optional)
Google Cloud Console → Credentials → your OAuth client → **Authorized JavaScript origins** → add the Vercel URL.
While the OAuth consent screen is in *Testing* mode, only listed test users can sign in. Publish the app to let anyone sign in;
the basic email and profile scopes don't need Google verification.

## 6. Email verification (Brevo, free)
New email/password accounts must confirm their address before they can log in. Google accounts don't need this.
Render's free tier may block SMTP ports, so emails go out through Brevo's HTTPS API (free: 300 emails/day).

1. Sign up at [brevo.com](https://www.brevo.com) → **Senders, Domains & Dedicated IPs → Senders → Add a sender**
   (e.g. your Gmail address) and click the confirmation link Brevo emails you.
2. **SMTP & API → API keys → Generate a new API key**.
3. Render → service → **Environment** → set:
   | Variable | Value |
   |---|---|
   | `EMAIL_BACKEND` | `brevo` (already set by `render.yaml`) |
   | `BREVO_API_KEY` | the key from step 2 |
   | `EMAIL_FROM` | `InsightBI <the-sender-you-verified@gmail.com>` |
   | `FRONTEND_URL` | your Vercel URL, e.g. `https://insight-bi.vercel.app` (links in emails point here) |
4. Register a test account on the live site; the email should arrive within a minute (check spam the first time).

If `EMAIL_BACKEND` is left as `console` in production, the backend logs a warning at startup: verification emails would only be
printed to the Render log.

## 7. Scheduled email reports and alerts
Reports and alerts use the same Brevo setup as step 6, and the same scheduler below (one call sends due reports and checks due alerts). The free Render instance sleeps when idle, so it can't wake itself
up at 08:00: a GitHub Actions workflow (`.github/workflows/scheduled-reports.yml`) calls it every 15 minutes.

1. Make a long random secret, e.g. in PowerShell: `[Convert]::ToBase64String((1..32 | % { Get-Random -Max 256 }))`
2. Render → service → **Environment** → add `CRON_SECRET` = that secret (`REPORT_CHECK_INTERVAL_SECONDS=300` is in `render.yaml`).
3. GitHub repo → **Settings → Secrets and variables → Actions → New repository secret**:
   - `REPORTS_API_URL` = your Render URL, e.g. `https://insightbi-api-xxxx.onrender.com` (no trailing slash)
   - `CRON_SECRET` = the same secret
4. GitHub → **Actions → Scheduled reports → Run workflow** once: the log should end with `{"sent":0}` (or a number).

Notes: GitHub may start scheduled runs a few minutes late, so a report set for 08:00 arrives around 08:00–08:20.
GitHub pauses scheduled workflows after 60 days without commits; re-enable it in the Actions tab.
Brevo's free plan allows 300 emails per day in total (verification emails plus reports).

## 8. Business glossary search by meaning (optional)
Without settings, glossary terms are found when a question uses the term or a synonym.
To also find them by meaning ("income after discounts" → *Net revenue*), add to the Render service:
`EMBEDDING_BASE_URL=https://generativelanguage.googleapis.com/v1beta/openai`, `EMBEDDING_MODEL=text-embedding-004`
and `EMBEDDING_API_KEY` (a free Gemini API key). Existing terms get their embeddings at the next question.

## Checklist after deploying
- [ ] The login page shows "Waking up the server…" on first load, then the form
- [ ] Registering with email sends a confirmation link; logging in before clicking it is refused
- [ ] Ask: "Which branch had the highest revenue in October 2026?" returns Bole in about 1 s
- [ ] Insights and Forecast pages load

## Demo protection (set in `render.yaml`)
- `AI_REQUESTS_PER_MINUTE=8`, `AI_REQUESTS_PER_DAY=100` per user, so one visitor can't use up the Groq quota
- `MAX_DATASETS_PER_ORG=5`, `MAX_UPLOAD_MB=5` to stay within Neon's 0.5 GB
- `SECRET_KEY` is generated by Render; the app refuses to start in production with a weak key
