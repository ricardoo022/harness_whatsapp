# Deploy

This guide covers deploying the **Phase 2** foundation:
- FastAPI API
- asynchronous Worker
- PostgreSQL with pgvector

Goal: ship the asynchronous processing architecture with persistence and memory.

## Scope of this phase

Included:
- asynchronous Twilio webhook (`/webhook/twilio`)
- PostgreSQL queue
- agent execution in the worker
- context via checkpointer
- semantic memory via a store with tools (`save_memory` and `read_memory`)
- administrative routes and health check

Not yet included as a full production flow:
- sending the response back to WhatsApp via the Twilio API
- full Twilio signature validation

## Minimal production topology

- `db`: PostgreSQL (with the `vector` extension)
- `api`: HTTP process (`uvicorn ...server.main:app`)
- `worker`: consumer process (`python -m ...worker.main`)

The API and the worker must share:
- the same database
- the same set of environment variables
- the same code version

## Required variables

- `DATABASE_URL`
- `OPENROUTER_API_KEY`
- `OPENROUTER_BASE_URL`
- `OPENROUTER_MODEL`

Recommended for operations:
- `LOG_JSON=true`
- `CONTEXT_STRATEGY`
- `MESSAGE_BUFFER_SECONDS`
- `POLL_INTERVAL_SECONDS`
- `LEASE_SECONDS`
- `MAX_ATTEMPTS`
- `MEMORY_ENABLED`
- `EMBEDDING_MODEL`
- `EMBEDDING_DIMS`

## Startup order

1. Bring up PostgreSQL with pgvector.
2. Bring up the API (applies migrations at startup).
3. Bring up the Worker (also validates/applies migrations).
4. Check `GET /health`.
5. Send a test message to `/webhook/twilio`.
6. Watch `/api/metrics` and the logs.

## Deploying with Docker (reference)

This repository's Dockerfiles and `docker-compose.yml` already represent the Phase 2 foundation.

Local build:

```bash
docker compose build
```

Local startup (near-production mode):

```bash
docker compose up -d
```

Logs:

```bash
docker compose logs -f api worker db
```

## Operational checklist

- health check responds 200
- `message_queue` receives messages
- the worker transitions `queued -> processing -> done|failed`
- semantic memory persists in `store` with prefix `<phone_number>.memories`
- retries happen on transient errors
- administrative metrics return data
- structured logs enabled (`LOG_JSON=true` in production)

## Recommended hardening

- move the HTTP rate limit to a distributed backend (Redis or DB)
- configure process supervision (restart policy/health probes)
- add alerts for:
  - `queue_size` growth
  - increase in `failed`
  - average processing latency
- protect admin routes (authn/authz)

## Next evolution

When moving to the following phases:
- integrate outbound sending via Twilio in the worker
- validate the Twilio signature with the official SDK
- ship a decoupled frontend/admin panel
