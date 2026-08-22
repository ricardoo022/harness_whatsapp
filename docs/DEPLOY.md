# Deploy

This guide summarizes deployment for the project's current phase and
points to the detailed operational documents.

## Current state

In Phase 4, the project already covers:
- public FastAPI API for `POST /webhook/twilio`
- asynchronous worker with outbound sending via Twilio
- Next.js frontend/admin panel with Better Auth
- PostgreSQL with pgvector
- reference deploy on Railway
- stress testing and bottleneck analysis

## Target topology

```text
Internet -> Frontend (public)
Internet -> API (public for /health and /webhook/twilio)
Twilio -> API (inbound webhook)
Frontend -> API (server-side via INTERNAL_API_URL + INTERNAL_SERVICE_TOKEN)
API -> PostgreSQL
Worker -> PostgreSQL
Frontend -> PostgreSQL (auth schema)
Worker -> Twilio (outbound)
```

## Detailed guides

- [Railway](RAILWAY.md): service provisioning, internal networking, variables, and watch paths
- [Twilio](TWILIO.md): credentials, webhook, signature, sandbox, and cloudflared
- [Stress Testing](STRESS_TESTING.md): environment setup and reading throughput/latency

## Essential variables per service

### API

- `DATABASE_URL`
- `ENVIRONMENT=production`
- `LOG_JSON=true`
- `OPENROUTER_API_KEY`
- `OPENROUTER_BASE_URL`
- `VALIDATE_TWILIO_SIGNATURE=true`
- `TWILIO_AUTH_TOKEN`
- `TWILIO_WEBHOOK_URL`
- `INTERNAL_SERVICE_TOKEN`
- `MEMORY_ENABLED`, `EMBEDDING_MODEL`, `EMBEDDING_DIMS` when semantic memory is active

### Worker

- `DATABASE_URL`
- `ENVIRONMENT=production`
- `LOG_JSON=true`
- `OPENROUTER_API_KEY`
- `OPENROUTER_BASE_URL`
- `OPENROUTER_MODEL`
- `OPENROUTER_MIDIA_MODEL`
- `TWILIO_OUTBOUND_MODE=real`
- `TWILIO_ACCOUNT_SID`
- `TWILIO_API_KEY_SID`
- `TWILIO_API_KEY_SECRET`
- `TWILIO_FROM_NUMBER`

> In `TWILIO_OUTBOUND_MODE=real`, the worker exits on boot if any outbound
> Twilio credential is missing.

### Frontend

- `ENVIRONMENT=production`
- `DATABASE_URL`
- `INTERNAL_API_URL`
- `INTERNAL_SERVICE_TOKEN`
- `BETTER_AUTH_SECRET`
- `BETTER_AUTH_URL`

## Recommended rollout flow

1. Provision `db`, `api`, `worker`, and `frontend`.
2. Configure each service's environment variables.
3. Publish the API's and Frontend's domains.
4. Point Twilio's webhook at `https://<api>/webhook/twilio?agent=waitlist_negotiator`.
5. Create the first admin manually with strong credentials, confirm login on the panel, and rotate the password if needed.
6. Run smoke tests for the API, the panel, and a real WhatsApp message.

## Verification checklist

- `GET /health` responds `200`
- `/login` renders correctly on the Frontend
- a request with an invalid signature returns `403` when validation is enabled
- `message_queue` receives messages and the worker moves `queued -> processing -> done|failed`
- the reply reaches WhatsApp before `mark_done`
- the Frontend reaches `/api/*` only via `INTERNAL_SERVICE_TOKEN`
- there's no predictable automatic admin bootstrap in production

## Operational notes

- In `ENVIRONMENT=production`, the `/webhook/sync` endpoint is disabled.
- `TWILIO_OUTBOUND_MODE=mock` is useful for local development and stress testing without real cost.
- In any environment, the panel fails fast if `INTERNAL_SERVICE_TOKEN` or `BETTER_AUTH_SECRET` are missing; in production, it also requires strong values.
- The first admin must be created via `frontend/scripts/seed-admin.ts` with explicit `ADMIN_EMAIL` and `ADMIN_PASSWORD`.
- The detailed Railway guide lives in [RAILWAY.md](RAILWAY.md); this file is the overview.
