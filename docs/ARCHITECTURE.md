# Architecture

This project teaches agents from a **systems** perspective.
The agent is just one part of the solution. The real value is in the full flow:
reliable ingestion, asynchronous processing, persistence, failure recovery, and operational inspection.

## Current State (Phase 4)

Implemented:
- FastAPI API with an asynchronous Twilio webhook (`POST /webhook/twilio`)
- PostgreSQL queue (`message_queue`) with debounce and lease
- asynchronous worker consuming the queue with `FOR UPDATE SKIP LOCKED`
- agent execution via a dynamic loader
- PostgreSQL checkpointer (context per `thread_id`)
- PostgreSQL semantic store (memory per `user_id`)
- context middleware (`trim`, `summarize`, `none`)
- tool-driven semantic memory (`save_memory` and `read_memory`)
- media processing (image and audio) via OpenRouter
- retry with progressive backoff and failure status
- administrative APIs for inspection
- response sending via the Twilio Messages API from the worker
- full cryptographic validation of the Twilio signature (`X-Twilio-Signature`, HMAC-SHA1)
- typing indicator sent via Twilio before agent processing
- Next.js frontend/admin panel
- admin authentication with Better Auth on the `auth` schema
- `/api/*` routes protected with `INTERNAL_SERVICE_TOKEN`
- documented Railway deploy
- documented stress testing

Known limitations:
- `NumMedia > 1` on the same webhook is still out of scope

## Component Overview

![Architecture](architecture.png)

```text
[Twilio/WhatsApp]
      |
      v
[Next.js Frontend]
  - Better Auth
  - server-side fetch to /api/*
      |
      v
[FastAPI API]
  - validates input
  - rate limit
  - enqueue/debounce
      |
      v
[PostgreSQL]
  - message_queue
  - conversations
  - checkpoints (langgraph)
  - semantic store (langgraph)
      |
      v
[Worker]
  - claim with lease
  - processes media
  - invokes the agent
  - sends the response via Twilio
  - marks done/failed

[PostgreSQL auth]
  - auth schema
  - user/session/account
```

## Boundaries and Contracts

### API (`src/whatsapp_langchain/server/`)

Responsibilities:
- accept the Twilio webhook
- respond quickly with empty TwiML
- never run the agent inline
- enqueue the normalized payload
- protect `/api/*` with a shared internal token from the frontend

Relevant contracts:
- `agent` via query string
- Twilio form-encoded payload (`From`, `To`, `Body`, `NumMedia`, etc)
- `thread_id = "{phone}:{agent}"`

### Worker (`src/whatsapp_langchain/worker/`)

Responsibilities:
- poll the queue
- process media if present
- load the agent with a shared checkpointer/store (opened at boot)
- invoke the graph with `thread_id` and `user_id`
- persist success/failure

Agent execution contract:
- `thread_id`: conversation memory (checkpointer)
- `user_id`: cross-thread memory (semantic store), derived from the Twilio webhook's phone number

### Frontend (`frontend/`)

Responsibilities:
- authenticate admins with Better Auth
- consume the admin routes only server-side
- use `INTERNAL_API_URL` + `INTERNAL_SERVICE_TOKEN` to talk to the API
- keep auth tables separate, in the `auth` schema

### Shared (`src/whatsapp_langchain/shared/`)

Responsibilities:
- typed settings (`Settings`)
- pool/migrations
- queue operations
- Pydantic models
- structured logging
- LLM factory with rate limiter

## Data Model

### `message_queue`

Message state and operational lifecycle.

Status flow:

```text
queued -> processing -> done
                    -> queued (retry)
                    -> failed
```

Important fields:
- `process_after`: debounce and retry delay
- `lease_until`: temporal lock for the worker
- `attempts` / `max_attempts`: retry governance
- `response` / `error`: result audit trail

### `conversations`

Aggregated table for administrative queries.
- logical key: `(phone_number, agent_id)`
- updated via `upsert` on every completed message

## End-to-End Flow

1. User sends a message on WhatsApp.
2. Twilio makes a `POST /webhook/twilio?agent=<agent_id>` call.
3. The API validates the agent, applies rate limiting, and calls `enqueue_or_buffer`.
4. Debounce concatenates fast messages from the same user/agent.
5. The Worker runs `claim_next` with a lease.
6. The Worker builds a `HumanMessage` (text, image, or audio transcription).
7. The Worker loads the agent with:
   - `AsyncPostgresSaver` (checkpointer) opened at worker startup
   - `AsyncPostgresStore` + embeddings (when memory is enabled), also opened at startup
8. The agent runs and returns a response.
9. The Worker persists the result (`mark_done`) and updates `conversations`.
10. On error, `mark_failed` decides between a backoff retry or a final failure.

## Context and Memory

### Per-thread context (checkpointer)

Persists the messages of a specific conversation (`thread_id`).

### Per-user semantic memory (store)

- namespace: `(user_id, "memories")`
- `save_memory` writes relevant facts
- `read_memory` retrieves memories by similarity when the agent needs them
- `user_id` in the runtime comes from `phone_number` (Twilio payload)
- we don't use the `tenant_user`/`tenant_shared` scope in this project

This separates two different needs:
- continuity of the current conversation
- durable knowledge about the user

## Operational Controls

### Debounce

Groups messages sent in quick succession (`MESSAGE_BUFFER_SECONDS`) to reduce cost and noise.

### Retry with backoff

`mark_failed` applies `backoff_seconds = attempts * 5` while attempts remain.

### Rate limits

- API: limit per phone/hour (in-memory)
- LLM: token bucket per process (`InMemoryRateLimiter`)

### Observability

Structured logs with `structlog` across all components.

## Available Endpoints

- `GET /health`
- `POST /webhook/twilio?agent=<id>`
- `POST /webhook/sync?agent=<id>` (educational)
- `GET /api/agents`
- `GET /api/chats`
- `GET /api/chats/{phone_number}`
- `GET /api/metrics`
- `GET /api/queue`

## Architectural Decisions (didactic)

- PostgreSQL as the queue: reduces moving parts early on.
- API and Worker separated: isolates AI latency from the HTTP edge.
- Dynamic agent loader: makes the catalog extensible and easy to browse.
- Centralized config: avoids behavior drift across modules.
- Explicit middleware: makes context policy auditable.
- Memory via explicit tools: separates transient context (middleware) from durable memory (store).

## Next architectural steps

- close out real end-to-end validation with a final Twilio number
- hardening for multi-instance (distributed rate limit)
- review admin/CORS protections for production
- explicit support for out-of-scope scenarios like `NumMedia > 1`
