# CareFlow AI

**An AI-assisted clinic management platform:** scheduling, visits and clinical notes, an AI scribe that drafts notes and prescriptions from the consultation, a patient voice assistant that books appointments by voice, emergency message alerts, owner reports, billing, and a multi-clinic SaaS admin.

**Live demo:** https://careflow-ai-clinic.vercel.app

> Portfolio project. All clinics, patients and data are fictional. The demo runs on free hosting tiers, so the first request or voice session after a quiet period can take a few extra seconds.

<!-- Add a demo video link and demo logins (e.g. a demo patient and doctor) here -->
**Demo video:** _coming soon_

<!-- ![CareFlow AI doctor workspace](docs/screenshots/doctor-visit.png) -->

---

## Highlights

- **AI visit scribe:** with the patient's recorded consent, the doctor's microphone is transcribed live during the visit. When the recording stops, an LLM drafts a SOAP note, prescriptions and lab orders. Duplicate medicines (including brand and generic names, e.g. Panadol and paracetamol) are merged. Nothing is saved without the doctor's review and signature.
- **Patient voice assistant:** patients talk to the clinic by voice or text. They can find free slots, book, reschedule and cancel (always with an explicit confirmation step), ask about past and upcoming appointments, and get clinic hours and contact details. A fixed emergency check runs before every AI reply.
- **Emergency message alerts:** a patient message that mentions emergency symptoms (chest pain, can't breathe, seizure…) instantly alerts the on-call doctors with a banner and sound, wherever they are in the app. An alerted doctor can read the message, see the patient's phone and emergency contact, reply to the patient directly and mark "I'm handling it", which tells the other doctors.
- **Owner reports:** waiting times (from appointment time to consultation start), no-show and cancellation rates, doctor utilization (booked vs available hours, by weekday and doctor), and revenue (billed, collected, outstanding, rejected claims), filterable by period and doctor.
- **Six role-based portals:** clinic admin, doctor, nurse, receptionist, billing staff and patient, each limited to their own clinic. Doctors and nurses only see patients on their care team.
- **Multi-tenant SaaS:** Stripe subscriptions per clinic; a platform-owner console with clinic and AI usage, per-clinic feature switches and free trials; account recovery; suspending a clinic together with all its accounts; a platform audit log, system health page and announcements.
- **Healthcare-grade basics:** two-step verification (TOTP), staff sign-out after 15 minutes idle, audit logging of every patient-record access, rate limiting, strict security headers, and request logs with error reference IDs that never contain patient data.

## Features by role

| Role | What they can do |
|---|---|
| **Clinic admin** | Register the clinic, set up hours and rooms, invite staff and patients, put doctors on call, import patients from CSV (template and column check included), view operations and revenue reports, manage the subscription, read the clinic audit log |
| **Receptionist** | Book, reschedule and cancel appointments, check patients in (including late arrivals), manage the live waiting room, assign care teams, answer patient messages |
| **Doctor** | Set availability, see the day's schedule and pre-visit summaries, run visits with the AI scribe, write, sign and amend notes, create and sign prescriptions and lab orders (with allergy and medication record checks), receive and answer emergency patient messages |
| **Nurse** | Record vitals for active visits, see assigned patients |
| **Billing staff** | Bill visits as **self-pay** (straight to payment) or **insurance** (submit, then record the payer's decision), record patient payments (cash, card, bank transfer, mobile wallet) |
| **Patient** | Book with any doctor, view appointments and health records (allergies, medicines, signed notes and orders), message the care team, use the voice assistant |
| **Platform owner** | Manage all clinics, users (grouped by clinic) and subscriptions; reset two-step verification; disable accounts or suspend clinics; grant trials; turn AI features on or off per clinic; view usage, the audit log and system health; publish announcements |

## Architecture

```mermaid
flowchart LR
    subgraph Vercel
        FE["Next.js web app<br/>(6 role portals)"]
    end
    subgraph Railway
        API["FastAPI API<br/>auth · scheduling · visits · messages · billing · reports"]
    end
    subgraph Supabase
        DB[("PostgreSQL")]
        AUTH["Auth (login, MFA)"]
        S3[("Storage<br/>CSV imports")]
    end
    subgraph LiveKit Cloud
        VA["Patient voice agent<br/>STT · LLM · TTS"]
        SC["Doctor scribe agent<br/>STT · LLM drafts"]
    end
    STRIPE["Stripe"]

    FE -- "/backend/* (same-site, HttpOnly cookie)" --> API
    FE -. "live feeds: WebSocket + one-time ticket" .-> API
    FE -- "WebRTC audio" --> VA
    FE -- "WebRTC audio" --> SC
    API --> DB
    API --> AUTH
    API --> S3
    API <-- "webhooks" --> STRIPE
    VA -- "patient-scoped API calls" --> API
    SC -- "transcripts and drafts (service token)" --> API
```

The browser only talks to the Vercel address: Vercel forwards `/backend/*` to the API, so the login cookie stays first-party without a custom domain. Live feeds (messages, emergency alerts, waiting room) connect straight to the API with a one-time, 60-second ticket.

**Main flow:** booking → check-in → waiting room → visit (vitals, AI scribe, notes, orders) → signed note → bill (self-pay or insurance) → payment.

## Tech stack

| Part | Technology |
|---|---|
| Frontend | Next.js 16, React 19, LiveKit client |
| Backend | Python 3.12, FastAPI, SQLAlchemy 2, Alembic, Pydantic |
| Database and auth | PostgreSQL on Supabase, Supabase Auth (JWT, TOTP MFA) |
| Payments | Stripe Checkout, Customer Portal and webhooks |
| Voice and AI | LiveKit Agents: AssemblyAI speech-to-text, Gemma LLM (via LiveKit Inference), Fish Audio text-to-speech, ai-coustics noise cancellation |
| Storage | Supabase Storage (CSV imports) |
| Hosting | Vercel (web app), Railway (API), LiveKit Cloud (agents), Docker images for every service |
| Quality | pytest, GitHub Actions CI, Ruff, uv, npm |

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
│   ├── tests/             pytest suite (runs in CI)
│   └── scripts/           Operator scripts
├── frontend/              Next.js app (src/app, src/components, src/lib)
├── voice-agent/           Patient voice assistant (LiveKit agent)
├── doctor-prescription/   Doctor visit scribe (LiveKit agent)
├── deploy/                Deployment guides (Vercel + Railway, EC2), Nginx and systemd files
├── docs/                  Database schema, local HTTPS guide, sample patients CSV
├── docker-compose.yml     Runs the frontend, API and both agents with one command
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

### Tests

```powershell
cd backend
uv run pytest -q
```

The suite needs no database or external services. It covers tenant and role checks, booking rules, the revenue and operations reports, AI draft clean-up, subscription access, live-feed tickets and protected endpoints. GitHub Actions runs it, plus a frontend build, on every push.

### Docker

```powershell
docker compose up --build
```

Runs the web app (http://localhost:3000), the API (http://localhost:8000) and both agents, using the same `.env` files as above.

## Security and privacy

- **Tenant isolation:** every query is scoped to the clinic, role checks run on every endpoint, and doctors and nurses are limited to their care team.
- **Sessions:** HttpOnly, Secure, SameSite cookies; JWTs verified against Supabase's signing keys; staff are signed out after 15 minutes without activity (across all tabs).
- **Two-step verification (TOTP):** enforced on every request and live connection for enrolled users.
- **Live feeds:** WebSockets check the origin, two-step verification and access on connect and every 30 seconds; cross-site connections use single-use 60-second tickets.
- **Abuse protection:** rate limiting on login, signup, password reset and authenticator codes.
- **Audit trails:** a clinic audit log of patient-record access (exportable as CSV or PDF), including emergency-message views and replies, and a separate platform audit log of everything platform owners do.
- **Database lockdown:** row-level security with no policies on every table, so the Supabase Data API exposes nothing; only the backend reads the data.
- **AI safety:** recording needs the patient's consent; AI drafts are always reviewed and signed by a clinician; a fixed emergency and self-harm check runs before the voice assistant's AI replies.
- **Production hardening:** API docs are hidden outside development; logs contain IDs, status codes and timings only, never bodies, tokens or patient data.

## Deployment

The live demo runs on **Vercel** (web app), **Railway** (API, from `backend/Dockerfile`) and **LiveKit Cloud** (both agents), with Supabase and Stripe test mode. Step by step, including every environment variable: [`deploy/RAILWAY.md`](deploy/RAILWAY.md).

Alternatives in [`deploy/README.md`](deploy/README.md): one EC2 server with a free DuckDNS name (Docker or systemd, Nginx, Let's Encrypt), or Vercel + EC2 with your own domain.

Things to know:

- Run **one** API instance: rate limits, live connections and the no-show sweeper live in its memory.
- Migrations run automatically when the API starts.
- After a deploy: `/health` returns `{"status":"ok"}`; `/docs` returns 404 in production.
- Never commit `.env` files; keep real values in each host's variables or secrets.

## What remains before a production launch

- **Wider test coverage:** add database-backed tests for billing webhooks, imports, appointment idempotency, messaging and the scribe flow.
- **Shared state for scaling:** rate limits, live feeds and tickets are in process memory; move them to Redis before running more than one API instance.
- **Operations:** error monitoring, alerting, backup restore drills, retention and deletion policy, and data-residency review for patient data.
- **Clinical validation:** review AI notes and medication suggestions with clinicians, expand medication safety rules (interactions, dose ranges) and emergency keywords.
- **Integrations:** claims are tracked in the app but not sent to a clearinghouse; FHIR lab and pharmacy connections, SMS and email reminders are not built.
- **Security review:** a penetration test and a production configuration review; rotate any credentials ever stored in local files or shared.

Do not put real patient data into the service until the deployment, security, privacy, backup, clinical and regulatory requirements of the operating jurisdiction have been reviewed and approved.

## Author

Built by **[Your Name]** as a portfolio project during an internship at Meissasoft.

<!-- Add your LinkedIn / email here -->
