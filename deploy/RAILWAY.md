# Deploying CareFlow: Vercel (web app) + Railway (API) + LiveKit Cloud (agents)

No domain needed. The browser only ever talks to your Vercel address:

```
Browser --> https://careflow-ai-clinic.vercel.app            web app (Vercel)
        --> https://careflow-ai-clinic.vercel.app/backend/*  forwarded by Vercel to Railway
        --> wss://<api>.up.railway.app/...?ticket=...        live feeds, straight to Railway
LiveKit Cloud agents --> https://<api>.up.railway.app        voice assistant and scribe
```

Why: the login cookie is `SameSite=Lax`, and `vercel.app` and `up.railway.app`
are different sites, so the browser would not send it to Railway directly.
Forwarding `/backend/*` through Vercel keeps the cookie on your Vercel site. Live
feeds (messages, emergency alerts, waiting room) can't go through that
forwarding, so the app gets a one-time 60-second ticket and connects to Railway
with it.

## 1. API on Railway

1. Push the latest code to GitHub (`git status` must show no `.env` files).
2. railway.com -> **New Project -> Deploy from GitHub repo** -> pick the repo.
3. Service **Settings**:
   - **Root Directory**: `backend` (Railway finds `backend/Dockerfile`).
   - **Healthcheck Path**: `/health`.
   - **Replicas**: 1 (rate limits, live feeds and the no-show sweeper live in one process).
4. **Variables** -> *Raw Editor*: paste the contents of your `backend/.env`, then set:
   ```
   ENVIRONMENT=production
   FRONTEND_URL=https://careflow-ai-clinic.vercel.app
   CORS_ORIGINS=https://careflow-ai-clinic.vercel.app
   SCRIBE_INGEST_TOKEN=<new long random value>
   SUPER_ADMIN_BOOTSTRAP_KEY=
   ```
   Don't set `PORT`; Railway provides it and the container uses it.
5. **Networking -> Generate Domain**. You get e.g. `https://careflow-api.up.railway.app`.
6. Deploy. Migrations run on every start. Check `https://careflow-api.up.railway.app/health`
   shows `{"status":"ok"}`.

## 2. Web app on Vercel

Project -> **Settings -> Environment Variables** (Production):

| Name | Value |
|---|---|
| `NEXT_PUBLIC_API_URL` | `https://careflow-ai-clinic.vercel.app/backend` |
| `BACKEND_ORIGIN` | `https://careflow-api.up.railway.app` |
| `NEXT_PUBLIC_WS_URL` | `wss://careflow-api.up.railway.app` |
| `VERCEL_SUPPORT_LARGE_REQUEST_BODY` | `1` (patient CSV imports over 4.5 MB) |

Then **Deployments -> Redeploy** (the `NEXT_PUBLIC_*` values are built into the app).

## 3. Agents on LiveKit Cloud

Railway's smaller plans give each service little memory; the agents load
speech models, so run them on LiveKit Cloud (your project already uses it).

```bash
# once
lk cloud auth

# patient voice agent
cd voice-agent
lk agent create --ignore-empty-secrets \
  --secrets CAREFLOW_API_BASE_URL=https://careflow-api.up.railway.app \
  --secrets-file .env.local

# doctor scribe agent (use the scribe's LiveKit project if it is a separate one)
cd ../doctor-prescription
lk agent create --ignore-empty-secrets \
  --secrets CAREFLOW_API_URL=https://careflow-api.up.railway.app \
  --secrets SCRIBE_INGEST_TOKEN=<same value as on Railway> \
  --secrets-file .env.local
```

Later code changes: `lk agent deploy` in each folder. Leave `CAREFLOW_API_CA_BUNDLE` empty.

Things that will stop the agents:

- **Railway `LIVEKIT_AGENT_DEPLOYMENT` / `SCRIBE_LIVEKIT_AGENT_DEPLOYMENT`**: delete them (or set
  `production`). Local values like `careflow-dev` make the backend ask for an agent that doesn't exist.
- **EU region + inference region restriction**: agents in `eu-central` turn on LiveKit's
  *Inference region restriction* by default, and the Fish Audio voice and Gemma LLM aren't served
  from the EU (`REGION_RESTRICTED` in `lk agent logs`). In each LiveKit project: Project ->
  Settings -> Data and privacy -> Inference region restriction: **Disabled**.
- **Railway `LIVEKIT_URL` / keys** must belong to the same project the agent is deployed in.

## 4. Outside services

- **Supabase** -> Authentication -> URL Configuration: Site URL and Redirect URL
  `https://careflow-ai-clinic.vercel.app`.
- **Stripe** -> Webhooks: `https://careflow-api.up.railway.app/api/v1/subscriptions/webhook`
  (straight to Railway); put the signing secret in Railway's `STRIPE_WEBHOOK_SECRET`.

## 5. Check

Sign in, open Messages in two browsers (live updates), send an emergency
message (doctor banner), use the voice assistant, record a scribe visit, make
a Stripe test payment, open Reports. Logs: Railway service -> **Deployments -> View logs**.
