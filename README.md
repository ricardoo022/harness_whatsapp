# WhatsApp LangChain

Educational and production-ready template for building AI agent systems on WhatsApp with LangGraph.

## What is it?

A complete, production-ready system that connects AI agents to WhatsApp. You define the agent's behavior with LangChain/LangGraph, and the project's infrastructure takes care of the rest: receiving messages, asynchronous processing, memory, and operations.

The goal of this repository is to teach systems architecture around the agent:
- reliable message ingestion
- asynchronous processing
- context and memory persistence
- observability, retries, and limits

## Current Phase

**Phase 4 in the code.**

Already implemented in the code:
- FastAPI API with an asynchronous Twilio webhook (`/webhook/twilio`)
- PostgreSQL queue with debounce and retry
- asynchronous worker for LangGraph processing
- LangGraph schema bootstrap at startup (no lazy creation on the first request)
- explicit lifecycle in the worker for `checkpointer`/`store` (opened at boot and reused)
- PostgreSQL checkpointer (`thread_id`) for per-conversation context
- semantic memory with `AsyncPostgresStore` + embeddings (`user_id`)
- context middleware (`trim`, `summarize`, `none`)
- semantic memory tools (`save_memory` and `read_memory`)
- media processing (image and audio) via multimodal OpenRouter
- per-phone rate limit (in-memory)
- administrative routes (`/api/agents`, `/api/chats`, `/api/metrics`)
- educational synchronous endpoint (`/webhook/sync`)
- cryptographic validation of `X-Twilio-Signature`
- real response sending via the Twilio Messages API
- typing indicator via Twilio before processing
- sandbox/webhook/cloudflared tunnel documentation

Added in Phase 4:
- frontend/admin panel integrated into this repository
- authentication via Better Auth on the same PostgreSQL database
- admin routes protected with `INTERNAL_SERVICE_TOKEN`
- documented Railway deploy
- stress-testing documentation and artifacts

## Architecture

![Architecture](docs/architecture.png)

Main flow:

```text
WhatsApp/Twilio -> API (/webhook/twilio) -> PostgreSQL (message_queue)
                                              -> Worker -> LangGraph Agent
                                              -> PostgreSQL (response, conversation)
```

Separating the API and the Worker avoids blocking at the HTTP edge and improves reliability under load.

## Quick Start

### 1. Setup

```bash
git clone <repo-url>
cd whatsapp-langchain
make setup
cp .env.example .env
```

Edit `.env` and configure at least:

```bash
OPENROUTER_API_KEY=sk-or-v1-...
INTERNAL_SERVICE_TOKEN=your-local-token
BETTER_AUTH_SECRET=your-local-secret
TWILIO_OUTBOUND_MODE=mock
```

`INTERNAL_SERVICE_TOKEN` and `BETTER_AUTH_SECRET` must be set even in
local development for the admin panel to work.

### 2. Bring up the local stack

```bash
make up
# brings up: db + api + worker + frontend
```

To validate real sending via Twilio, switch to `TWILIO_OUTBOUND_MODE=real`
and configure `TWILIO_ACCOUNT_SID`, `TWILIO_API_KEY_SID`,
`TWILIO_API_KEY_SECRET`, and `TWILIO_FROM_NUMBER`. In that mode the worker
fails fast if any outbound credential is missing. For public webhook
signature validation, see [Twilio Integration](docs/TWILIO.md).

### Database access (DBeaver)

Use these PostgreSQL connection details:

- Host: `localhost`
- Port: `5432`
- Database: `whatsapp_langchain`
- User: `postgres`
- Password: `postgres`

Check the API's health:

```bash
curl http://localhost:8000/health
```

### 3. Quick test (synchronous endpoint)

```bash
curl -X POST "http://localhost:8000/webhook/sync?agent=waitlist_negotiator" \
  -H "Content-Type: application/json" \
  -d '{"phone":"+5511999999999","message":"Olá!"}'
```

### 4. Asynchronous test (simulating Twilio)

```bash
curl -X POST "http://localhost:8000/webhook/twilio?agent=waitlist_negotiator" \
  -d "MessageSid=SM123" \
  -d "From=whatsapp:+5511999999999" \
  -d "To=whatsapp:+14155238886" \
  -d "Body=Quero aprender sistemas de agentes" \
  -d "NumMedia=0"
```

Track metrics:

```bash
curl http://localhost:8000/api/metrics
curl http://localhost:8000/api/chats
```

## Project Structure

```text
whatsapp-langchain/
├── src/whatsapp_langchain/
│   ├── agents/        # Agent catalog, middleware, and tools
│   ├── server/        # FastAPI API (webhooks + admin APIs)
│   ├── worker/        # Queue-consuming loop and agent execution
│   └── shared/        # Config, DB, queue, models, logging, LLM factory
├── db/migrations/     # SQL schema (queue + conversations + vector)
├── docs/              # Technical and onboarding documentation
└── tests/             # Unit and integration tests
```

## Learning (systems focus)

This project is meant for learning real engineering decisions:
- boundaries between services (`server`, `worker`, `shared`)
- data contracts (`MessageQueue`, `Conversation`, webhook payload)
- states and transitions (`queued -> processing -> done/failed`)
- operational consistency (retry with backoff, debounce, lease)
- limits and cost (HTTP rate limit and LLM rate limit)

For technical details:
- [Architecture](docs/ARCHITECTURE.md)
- [Getting Started](docs/GETTING_STARTED.md)
- [Creating Agents](docs/ADDING_AGENTS.md)
- [Database](docs/DATABASE.md)
- [Twilio Integration](docs/TWILIO.md)
- [Deploy](docs/DEPLOY.md)
- [Deploying to Railway](docs/RAILWAY.md)
- [Stress Testing](docs/STRESS_TESTING.md)

## Useful Commands

```bash
make help
make api
make worker
make migrate
make test
make test-live
make check
make logs
make reset
make test-demo
```

## Roadmap

- **Phase 1** complete: agent foundation + context middleware
- **Phase 2** complete: API + Worker + PostgreSQL + operational observability
- **Phase 3** complete: Twilio integration + real signature + typing + strengthened debounce tests
- **Phase 4** complete: frontend/admin panel + Railway deploy + stress testing

## License

No license file yet — add one before treating this as open for reuse.
