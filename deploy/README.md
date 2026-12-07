# Deploying CareFlow: Vercel + EC2

| Part | Where |
|---|---|
| Frontend (Next.js) | Vercel, at `https://app.example.com` |
| API (FastAPI), voice agent, scribe agent | One EC2 instance, API at `https://api.example.com` |
| Database, Auth, file storage | Supabase (unchanged) |
| Real-time audio | LiveKit Cloud (unchanged) |

## Why you need a domain

The login cookie is `SameSite=Lax`, so the browser only sends it when the
frontend and API are on the same site. `something.vercel.app` and an EC2
address are different sites, so logins would fail. Use one domain with two
subdomains: `app.` on Vercel and `api.` on EC2. A cheap domain is enough.

## 1. EC2 instance

1. Launch **Ubuntu 24.04**, type **t3.small** (2 GB). The two agents load
   speech models; 1 GB (t3.micro) runs out of memory. Storage: 20 GB gp3.
2. Security group, inbound: 22 (your IP only), 80 and 443 (anywhere).
3. Allocate an **Elastic IP** and attach it, so the address survives restarts.
4. DNS at your domain registrar: `A` record `api` -> the Elastic IP.

## 2. Code and settings on the instance

```bash
ssh -i key.pem ubuntu@api.example.com
git clone https://github.com/<you>/<repo>.git ~/careflow
```

Create the three `.env` files (copy from each `.env.example`; never commit them):

- `~/careflow/backend/.env`
  - `ENVIRONMENT=production` (turns on secure cookies)
  - `FRONTEND_URL=https://app.example.com`
  - `CORS_ORIGINS=https://app.example.com`
  - Supabase, Stripe, LiveKit and scribe settings as in development
  - a new long `SCRIBE_INGEST_TOKEN`; leave `SUPER_ADMIN_BOOTSTRAP_KEY` empty
- `~/careflow/voice-agent/.env`: LiveKit keys, model keys, `CAREFLOW_API_BASE_URL=https://api.example.com`
- `~/careflow/doctor-prescription/.env`: scribe LiveKit keys, `CAREFLOW_API_URL=https://api.example.com`,
  the same `SCRIBE_INGEST_TOKEN` as the backend

Then:

```bash
bash ~/careflow/deploy/setup-ec2.sh api.example.com you@example.com
```

It installs Nginx, uv and Certbot, installs dependencies, gets an HTTPS
certificate, and starts three services that restart on failure and on reboot.
Migrations run automatically each time the API starts.

## 3. Frontend on Vercel

1. Import the repository; **Root Directory** `frontend`.
2. Environment variable: `NEXT_PUBLIC_API_URL=https://api.example.com`.
3. Domains: add `app.example.com` and create the `CNAME` record Vercel shows.

## 4. Outside services

- **Supabase** -> Authentication -> URL Configuration: Site URL
  `https://app.example.com`; add it to Redirect URLs (email links stop going to localhost).
- **Stripe** -> Webhooks: endpoint `https://api.example.com/api/v1/subscriptions/webhook`;
  put its signing secret in `STRIPE_WEBHOOK_SECRET`. Keep test keys for a demo.
- **LiveKit**: nothing to change; the agents connect out to LiveKit Cloud.

## 5. Check it works

```bash
sudo systemctl status careflow-api careflow-voice-agent careflow-scribe-agent
journalctl -u careflow-api -f        # live API log
curl -I https://api.example.com/docs
```

Then in the browser: sign in, book an appointment, send a patient message
(including an emergency one), use the voice assistant, record a scribe visit,
make a Stripe test payment and open Reports.

## Option B: Docker instead of systemd

The repository also runs as containers (`docker-compose.yml`, a Dockerfile per
service). On the instance, after the DNS and `.env` steps above:

```bash
sudo apt-get install -y docker.io docker-compose-v2 nginx certbot python3-certbot-nginx
sudo usermod -aG docker ubuntu && newgrp docker
cd ~/careflow
cp voice-agent/.env voice-agent/.env.local; cp doctor-prescription/.env doctor-prescription/.env.local
docker compose up -d --build backend voice-agent scribe-agent
```

Then install the Nginx file and certificate exactly as `setup-ec2.sh` does (the
container listens on 127.0.0.1:8000, like the systemd service). Leave out the
`frontend` service when the web app is on Vercel. Update with
`git pull && docker compose up -d --build`.

## Updating

```bash
bash ~/careflow/deploy/update.sh
```

Vercel redeploys the frontend on every push by itself.

## Limits

- Run a **single** API worker on a single instance: rate limits, live
  connections and the no-show sweeper are kept in that process.
- Free AWS credits run out; stop or terminate the instance when you no longer need it.
