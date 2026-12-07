# CareFlow AI

**An AI-assisted clinic management platform:** scheduling, visits and clinical notes, an AI scribe that drafts notes and prescriptions from the consultation, a patient voice assistant that books appointments by voice, billing, and a multi-clinic SaaS admin.

> Portfolio project. All clinics, patients and data shown in screenshots and demos are fictional.

<!-- Replace with your demo video link -->
**Demo video:** _coming soon_

![CareFlow AI doctor workspace](docs/screenshots/doctor-visit.png)

---

## Highlights

- **AI visit scribe:** with the patient's recorded consent, the doctor's microphone is transcribed live during the visit. When the recording stops, an LLM drafts a SOAP note, prescriptions and lab orders. Nothing is saved without the doctor's review and signature, and missing prescription details (dose, route, frequency) are flagged instead of guessed.
- **Patient voice assistant:** patients talk to the clinic by voice or text. They can find free slots, book, reschedule and cancel (always with an explicit confirmation step), ask about past and upcoming appointments, hear their recorded allergies and medicines, and get clinic hours and contact details. A fixed emergency check runs before every AI reply.
- **Six role-based portals:** clinic admin, doctor, nurse, receptionist, billing staff and patient, each limited to their own clinic. Doctors and nurses only see patients on their care team.
- **Multi-tenant SaaS:**
  - Stripe subscriptions per clinic.
  - A platform-owner console with clinic usage and AI usage, per-clinic feature switches and free trials.
  - Account recovery, and suspending a clinic together with all its accounts.
  - A platform audit log, a system health page and announcements.
- **Healthcare-grade basics:**
  - Two-step verification (TOTP).
  - Audit logging of every patient-record access.
  - Rate limiting and strict security headers.
  - Request logging with error reference IDs that never contains patient data.

## Features by role

| Role | What they can do |
|---|---|
| **Clinic admin** | Register the clinic, set up hours and rooms, invite staff and patients, import patients from CSV, manage the subscription, read the clinic audit log |
| **Receptionist** | Book, reschedule and cancel appointments, check patients in (including late arrivals), manage the live waiting room, assign care teams |
| **Doctor** | Set availability, see the day's schedule and pre-visit summaries, run visits with the AI scribe, write, sign and amend notes, create and sign prescriptions and lab orders (with allergy and medication record checks) |
| **Nurse** | Record vitals for active visits, see assigned patients |
| **Billing staff** | Bill visits as **self-pay** (straight to payment) or **insurance** (submit, then record the payer's decision), record patient payments (cash, card, bank transfer, mobile wallet) |
| **Patient** | Book with any doctor, view appointments and health records (allergies, medicines, signed notes and orders), message the care team, use the voice assistant |
| **Platform owner** | Manage all clinics, users and subscriptions; reset two-step verification; disable accounts or suspend clinics; grant trials; turn AI features on or off per clinic; view usage, the audit log and system health; publish announcements |

## Architecture

```mermaid
flowchart LR
    subgraph Browser
        FE["Next.js frontend<br/>(6 role portals)"]
    end
    subgraph Backend
        API["FastAPI API<br/>auth · scheduling · visits · billing · platform admin"]
        DB[("PostgreSQL<br/>(Supabase)")]
        S3[("S3-compatible storage<br/>patient CSV imports")]
    end
    subgraph LiveKit Cloud
        VA["Patient voice agent<br/>STT · LLM · TTS"]
        SC["Doctor scribe agent<br/>STT · LLM drafts"]
    end
    AUTH["Supabase Auth<br/>(login, MFA)"]
    STRIPE["Stripe<br/>(subscriptions)"]

    FE -- "HTTPS + HttpOnly cookies" --> API
    FE -- "WebRTC audio" --> VA
    FE -- "WebRTC audio" --> SC
    API --> DB
    API --> S3
    API --> AUTH
    API <-- "webhooks" --> STRIPE
    VA -- "patient-scoped API calls" --> API
    SC -- "transcripts and drafts<br/>(service token)" --> API
```

**Main flow:** booking → check-in → waiting room → visit (vitals, AI scribe, notes, orders) → signed note → bill (self-pay or insurance) → payment.

## Tech stack

| Part | Technology |
|---|---|
| Frontend | Next.js 16, React 19, LiveKit client |
| Backend | Python 3.12, FastAPI, SQLAlchemy 2, Alembic, Pydantic |
| Database and auth | PostgreSQL on Supabase, Supabase Auth (JWT, TOTP MFA) |
| Payments | Stripe Checkout, Customer Portal and webhooks |
| Voice and AI | LiveKit Agents: AssemblyAI speech-to-text, Gemma LLM (via LiveKit Inference), Fish Audio text-to-speech, ai-coustics noise cancellation |
| Storage | S3-compatible bucket for CSV imports |
| Tooling | uv, npm, Ruff, mkcert (local HTTPS) |

## Project structure

```
Careflow AI/
├── backend/               FastAPI API
│   ├── app/
│   │   ├── api/           Endpoints per portal (auth, doctor, reception, billing, platform…)
│   │   ├── core/          Settings and logging
│   │   ├── dependencies/  Authentication and role checks
│   │   ├── middleware/    Request logging and security headers
│   │   ├── models/        SQLAlchemy models
│   │   ├── repositories/  Database queries (always scoped to a clinic)
│   │   ├── schemas/       Request and response models
│   │   └── services/      Business logic (scheduling, rate limits, AI draft clean-up…)
│   ├── migrations/        Alembic migrations
│   └── scripts/           Operator scripts
├── frontend/              Next.js app (src/app, src/components, src/lib)
├── voice-agent/           Patient voice assistant (LiveKit agent)
├── doctor-prescription/   Doctor visit scribe (LiveKit agent)
├── docs/                  Database schema, local HTTPS guide
└── scripts/               Local HTTPS certificate setup
```

## Running it locally

### Prerequisites

- Python 3.12 and [uv](https://docs.astral.sh/uv/)
- Node.js 20+ and npm
- A [Supabase](https://supabase.com) project (database and auth)
- Optional:
  - [Stripe](https://stripe.com) test keys
  - [LiveKit Cloud](https://livekit.io) projects and the `lk` CLI, for the AI features
- [mkcert](https://github.com/FiloSottile/mkcert) for local HTTPS (`winget install FiloSottile.mkcert`)

### 1. Local HTTPS certificates

```powershell
.\scripts\setup-local-https.ps1
```

### 2. Backend

```powershell
cd backend
Copy-Item .env.example .env     # fill in database, Supabase, Stripe and LiveKit values
uv sync
uv run alembic upgrade head
uv run uvicorn app.main:app --reload --host 127.0.0.1 --port 8000 `
  --ssl-keyfile ../certs/localhost-key.pem --ssl-certfile ../certs/localhost.pem
```

API docs: https://localhost:8000/docs

### 3. Frontend

```powershell
cd frontend
Copy-Item .env.example .env.local   # NEXT_PUBLIC_API_URL=https://localhost:8000
npm install
npm run dev:https
```

App: https://localhost:3000

### 4. AI agents (optional)

```powershell
# Patient voice assistant
cd voice-agent
Copy-Item .env.example .env.local   # LiveKit keys and CAREFLOW_API_BASE_URL
uv sync
uv run python src/agent.py dev

# Doctor visit scribe (separate LiveKit project)
cd doctor-prescription
Copy-Item .env.example .env.local   # SCRIBE_LIVEKIT_* keys, CAREFLOW_API_URL, SCRIBE_INGEST_TOKEN
uv sync
.\scripts\dev.ps1
```

Use the same random `SCRIBE_INGEST_TOKEN` in `backend/.env` and `doctor-prescription/.env.local`. Generate one with:

```powershell
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

### 5. First platform owner

With a long random `SUPER_ADMIN_BOOTSTRAP_KEY` in `backend/.env`, call `POST /auth/bootstrap-super-admin` once from the API docs. Send the key in the `X-Bootstrap-Key` header and `email`, `password` and `full_name` in the body. This only works while no platform owner exists. Remove the key from `.env` afterwards.

### Supabase settings

In **Authentication → URL Configuration**:

- Set **Site URL** to `https://localhost:3000`.
- Add these redirect URLs:
  - `https://localhost:3000/auth/accept-invite`
  - `https://localhost:3000/auth/reset-password`

For more than a few test emails per hour, configure your own SMTP provider under **Authentication → Emails**.

## Security and privacy

- **Tenant isolation:** every query is scoped to the clinic, role checks run on every endpoint, and doctors and nurses are limited to their care team.
- **Sessions:** HttpOnly, Secure, SameSite cookies, and JWTs verified against Supabase's signing keys.
- **Two-step verification (TOTP):** enforced on every request and live connection for enrolled users.
- **Abuse protection:** rate limiting on login, signup, password reset and authenticator codes.
- **Audit trails:**
  - A clinic audit log of patient-record access, exportable as CSV or PDF.
  - A separate platform audit log of everything platform owners do.
- **Database lockdown:** row-level security with no policies on every table, so the Supabase Data API exposes nothing; only the backend reads the data.
- **AI safety:**
  - Recording needs the patient's consent.
  - AI drafts are always reviewed and signed by a clinician.
  - A fixed emergency and self-harm check runs before the voice assistant's AI replies.
- **Logs** contain IDs, status codes and timings only: no bodies, query strings, tokens or patient data.

## Production deployment

Ready-made setup for **Vercel (frontend) + one EC2 instance (API and both agents)**, with Nginx, HTTPS and systemd files: see [`deploy/README.md`](deploy/README.md). The general steps follow.

Every service has a Dockerfile (`backend/`, `frontend/`, `voice-agent/`,
`doctor-prescription/`), and `docker compose up --build` runs the frontend, API
and both agents together. PostgreSQL, Auth and Storage stay on Supabase, and
audio on LiveKit Cloud. Deploy each service
to a host that supports its runtime, HTTPS, persistent secrets, and background
processes. Keep the API and agent workers private from direct public access where
possible; only the frontend, API HTTPS endpoint, and LiveKit media endpoints
need to be reachable by users.

### Deployment sequence

1. **Prepare Supabase.** Use a production project and database. Create the
   private Storage bucket named by `SUPABASE_IMPORT_BUCKET`. Configure Auth site
   URL and invite/password-reset redirect URLs for the production frontend.
   Ensure database backups and point-in-time recovery meet your recovery needs.
2. **Configure Stripe test or live mode.** Create monthly and yearly prices,
   set the matching price IDs in the backend, and configure a webhook endpoint
   at `https://<api-host>/api/v1/subscriptions/webhook`. Use the matching
   webhook secret from that Stripe mode. Do not mix test and live credentials.
3. **Deploy the backend.** Use Python 3.12 and install with `uv sync --frozen`.
   Set the environment variables from `backend/.env.example` in the host's
   secret manager. Set `ENVIRONMENT=production`, `FRONTEND_URL` and
   `CORS_ORIGINS` to the exact HTTPS frontend origin, `DATABASE_URL` to the
   production Supabase Postgres connection string, and configure Supabase,
   Stripe, both LiveKit projects, and the shared `SCRIBE_INGEST_TOKEN`.
   Run `uv run alembic upgrade head` as a release step, then start the API with
   `uv run uvicorn app.main:app --host 0.0.0.0 --port $PORT` (adapt `$PORT` to
   the host's required port variable). Terminate TLS at the hosting platform's
   HTTPS proxy; do not use the local mkcert certificates in production.
4. **Deploy the frontend.** Set `NEXT_PUBLIC_API_URL` to the public HTTPS API
   origin before building. Run `npm ci`, `npm run build`, and `npm start` (or
   use the hosting platform's Next.js runtime). Set the API CORS origin to the
   frontend's exact production origin. Verify cookies are Secure and HttpOnly
   in the production browser.
5. **Deploy the patient voice agent.** In `voice-agent/.env.local` (or the
   worker's secret manager), configure the patient LiveKit project and the
   production CareFlow API URL. Deploy with the LiveKit CLI or run the worker
   under a supervised process; do not use `lk agent dev` as a production
   process.
6. **Deploy the doctor scribe agent separately.** Configure its own
   `SCRIBE_LIVEKIT_*` values, production `CAREFLOW_API_URL`, trusted CA setup if
   needed, and the exact same `SCRIBE_INGEST_TOKEN` as the backend. Keep its
   LiveKit project separate from the patient voice assistant project.
7. **Provision the platform owner once.** Set a long random
   `SUPER_ADMIN_BOOTSTRAP_KEY`, create the initial platform owner using the
   bootstrap endpoint, then remove the bootstrap key from the running service.
8. **Run release checks.** Verify `/docs` is not publicly exposed unless
   intentionally protected, check the platform health page, confirm webhook
   delivery, exercise signup/login/refresh/logout/MFA, invite acceptance,
   patient CSV upload and batch import, booking/check-in/visit completion,
   messaging WebSocket, scribe consent/transcript/drafts, and subscription
   cancellation. Review logs and backups before enabling real clinics.

### Required configuration

Copy the example files as a reference, but store real values in the hosting
provider's secret manager; never commit `.env`, `.env.local`, private keys, or
service credentials. Required service configuration is split across:

- `backend/.env.example`: Supabase database/Auth/Storage, production URLs,
  Stripe keys and price IDs, patient LiveKit credentials, scribe LiveKit
  credentials and `SCRIBE_INGEST_TOKEN`.
- `frontend/.env.example`: `NEXT_PUBLIC_API_URL` pointing to the HTTPS API.
- `voice-agent/.env.example`: patient-agent LiveKit and CareFlow API settings.
- `doctor-prescription/.env.example`: scribe-agent LiveKit, CareFlow API,
  model, and shared ingest-token settings.

For each LiveKit worker, deploy to the intended LiveKit project and confirm its
agent name/deployment matches the backend configuration. Monitor LiveKit
inference usage and limits. If the web frontend and API use different
registrable domains, review cookie `SameSite` and CORS behavior before launch;
the browser must be able to send the HttpOnly session cookies to the API.

## What remains before a production launch

- **Automated release coverage:** add and run tests for tenant isolation,
  permissions, signup/session rotation/MFA, billing webhooks, migration
  upgrades, imports, appointment idempotency, and scribe consent/draft flows;
  then add CI to run them on every change.
- **Release process:** Dockerfiles, a health check (`/health`) and automatic
  migrations exist; add image publishing from CI and documented rollback.
- **Shared rate limits:** current in-process rate limiting does not coordinate
  across multiple API replicas; move it to Redis or another shared store before
  horizontal scaling.
- **Operations:** configure error monitoring, alerting, backup restore drills,
  retention/deletion policy, and verify the host's encryption, access controls,
  and data residency requirements for patient data.
- **Clinical validation:** review AI-generated notes and medication suggestions
  with clinicians, validate safety workflows and clinic-specific note templates,
  and ensure no suggestion is treated as a prescription before clinician
  signature.
- **Billing scope:** claim submission is currently a demo/outbox workflow and
  does not transmit claims to a clearinghouse. Define and implement actual
  payment collection, receipts, payer integrations, and reconciliation if
  those are launch requirements.
- **Temporary testing path:** remove or gate the doctor's AI Scribe sidebar test
  visit entry before general release; it creates an in-progress visit record
  directly for testing.
- **Security review:** conduct a production configuration review and
  penetration test, rotate any credentials previously shared in chat or stored
  in local development files, and confirm all production secrets exist only in
  the secret manager.

Do not put real patient data into the service until the deployment, security,
privacy, backup, clinical, and regulatory requirements for the operating
jurisdictions have been reviewed and approved by the responsible organization.

## Author

Built by **[Your Name]** as a portfolio project during an internship at Meissasoft.

<!-- Add your LinkedIn / email here -->
