# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this project is

`harness_whatsapp` is the dedicated, permanent home for the product: a WhatsApp agent that negotiates filling cancelled appointment slots for solo service providers (personal trainers, therapists, tutors, freelance stylists) by messaging their waitlist and haggling over alternative times via Cal.com. Product rationale, market research and the phased plan live in `docs/PROBLEM.md`; the specific agent design (tools, Cal.com endpoints, prompt) lives in `docs/AGENT_DESIGN.md`. Read both before making product/architecture decisions — `PROBLEM.md` explains the WhatsApp 24-hour messaging-window constraint that shapes the whole outreach/negotiation split.

**Lineage (history, not a live dependency):** this repo's initial commit is a snapshot of `whatsapp-waitlist-agent`, a fork of the `TOP-HAWKS/whatsapp-langchain` course template, at the point its API/Worker/Postgres/Docker infra was working. That fork's own agent (`rhawk_assistant`) was kept as a live reference example rather than deleted (see below), but the fork itself — and the earlier, infra-less `waitlist-negotiator` prototype repo the agent code was originally ported from — are both superseded by this repo. Neither is a submodule or a live dependency; this repo has its own fresh git history and no upstream remote. Don't go looking for those repos to understand current state — this one is authoritative now.

The Python package is still named `whatsapp_langchain` (leftover from the template lineage above) — not yet renamed to match the product. `waitlist_negotiator` (`src/whatsapp_langchain/agents/catalog/waitlist_negotiator/`) is the real product agent and the default used throughout the docs/tests/curl examples. `rhawk_assistant` (the template's original example agent) is kept alongside it deliberately — not as a second production agent, but as a live, working reference for the agent-per-directory contract (it demonstrates `save_memory`/`read_memory` usage in `tools=[]` construction slightly differently from `waitlist_negotiator`, worth diffing the two `agent.py` files when in doubt about the contract).

## Commands

Package manager is `uv`. Makefile wraps everything (`make help` lists all targets):

```bash
make setup          # uv venv && uv pip install -e ".[dev]"
make dev            # uv run langgraph dev — LangGraph Studio, primary way to develop/test agents
make lint            # uv run ruff check .
make format          # uv run ruff format .        (writes)
make format-check    # uv run ruff format --check . (CI, no write)
make fix              # uv run ruff check --fix .
make typecheck        # uv run pyright src/
make check             # lint + format-check + typecheck, no writes
make ci                 # check + test — what CI runs
make test               # uv run pytest -m "not docker_demo"
make test-x              # pytest -x
make test-v               # pytest -v
make test-demo             # uv run pytest -m docker_demo -v — requires the Docker stack up
make test-demo-up           # docker compose up -d --build, then runs docker_demo tests
make test-flows               # tests/integration/test_realistic_flows.py -v -s — requires Docker stack
```

Run a single test: `uv run pytest tests/integration/test_waitlist_negotiator.py::TestWaitlistNegotiatorTools::test_book_tool_cancels_old_and_creates_new -v`

Tests requiring `OPENROUTER_API_KEY` skip themselves (per-test, via `os.getenv(...)` + `pytest.skip`) when it's not set — no autouse fixture for this. Tests hitting the real Cal.com API request the `check_calcom_credentials` fixture (`tests/conftest.py`), which skips when `CALCOM_API_KEY`/`CALCOM_EVENT_TYPE_ID` are missing. Tests marked `docker_demo` require the full Docker stack (`make up` / `make test-demo-up`) and are excluded from `make test` by default.

```bash
make db              # docker compose up -d db — Postgres only
make migrate          # applies db/migrations/*.sql
make api               # uvicorn ... --reload — API outside Docker
make worker              # python -m whatsapp_langchain.worker.main — Worker outside Docker
make up / down / reset / logs   # full Docker stack (db + api + worker)
```

## Architecture

Four logical components, three currently implemented (`docs/ARCHITECTURE.md` has the full breakdown):

```text
WhatsApp/Twilio -> API (/webhook/twilio) -> PostgreSQL (message_queue)
                                              -> Worker -> LangGraph Agent
                                              -> PostgreSQL (response, conversation)
```

- **API** (`server/`) accepts the Twilio webhook, rate-limits per phone, debounces rapid-fire messages, and enqueues — never invokes the agent inline. `POST /webhook/sync?agent=<id>` is a synchronous educational shortcut that bypasses the queue.
- **Worker** (`worker/`) polls `message_queue` (`FOR UPDATE SKIP LOCKED` via `claim_next_message`, with a lease), preprocesses media if present, loads the agent via the dynamic loader, invokes it, and persists the result. Checkpointer and store are opened once at worker boot and reused across messages (not per-request).
- **Shared** (`shared/`): `config.py` exposes a `Settings` singleton (`settings`) loaded from `.env` via pydantic-settings — always go through this rather than reading env vars directly in new code. `llm.py`'s `create_chat_model()` is the only sanctioned way to construct a chat model: it wraps `ChatOpenAI` against OpenRouter with a shared, config-keyed `InMemoryRateLimiter`, and wraps the API key in `SecretStr` so it can't leak into logs/stack traces — follow this pattern for any new model instantiation. `db.py` owns the connection pool, migrations (`db/migrations/*.sql`), and checkpointer/store lifecycle helpers.
- Message lifecycle: `queued -> processing -> done`, or back to `queued` (retry with `backoff_seconds = attempts * 5`) or `failed` once `max_attempts` is hit. `thread_id = "{phone}:{agent_id}"` (conversation memory); `user_id` is the phone number (cross-thread semantic memory).

### Agent-per-directory convention

Each agent lives under `src/whatsapp_langchain/agents/catalog/<agent_id>/` with a fixed contract (full walkthrough: `docs/ADDING_AGENTS.md`):

- `agent.py` exports `build_graph(checkpointer=None, store=None)`. Use `shared.llm.create_chat_model()` and `agents.middleware.get_context_middleware()`; pass `[save_memory, read_memory]` (from `agents.tools`) into the tool list only when `store` is provided.
- `graph.py` exports a `graph` callable taking a `ServerRuntime` (`def graph(runtime): return build_graph(store=runtime.store)`) — `langgraph dev`/deploy inject store/checkpointer this way rather than a pre-compiled `Pregel`.
- `prompts.py` holds `SYSTEM_PROMPT`, kept separate from wiring.
- Agents must not import from `server/` or `worker/` — the agent package stays dependency-free of the infra layers.
- `agents/loader.py` discovers agents dynamically by scanning `catalog/` for directories with an `agent.py` exposing `build_graph` — no registry to update by hand beyond `langgraph.json`'s `graphs` map (needed for `langgraph dev`/Studio only).
- `agents/tools/` holds tools generic enough for *any* agent to opt into (currently just `save_memory`/`read_memory`, keyed on `store`/`user_id`). Tools specific to one agent's domain (e.g. `waitlist_negotiator`'s Cal.com tools) live inside that agent's own directory, not here — see `docs/AGENT_DESIGN.md` for why (keeps the calendar-backend integration swappable without touching shared code).

### Context management middleware (`agents/middleware/`)

Selected via `get_context_middleware()` in `context.py` (reads `CONTEXT_STRATEGY` from settings, default `summarize`):

- `trim.py` — `@before_model` middleware removing whole old turns (a turn = one `HumanMessage` + everything up to the next). Zero cost, loses old context. Keeps `TRIM_KEEP_TURNS` recent turns. Uses `RemoveMessage`; `add_messages` merges rather than replaces, so removal is by explicit id.
- `summarize.py` — wraps `SummarizationMiddleware`; summarizes once token count exceeds `SUMMARIZE_TRIGGER_TOKENS`, keeping `SUMMARIZE_KEEP_MESSAGES` verbatim. Portuguese default prompt requiring `{messages}`.

### Cal.com integration (`waitlist_negotiator`)

`calcom_client.py` is the only module that knows Cal.com's HTTP shape (each endpoint pins its own `cal-api-version` header deliberately, to avoid silently drifting to an older contract). The client is identified by **email, not phone** — Cal.com's booking form doesn't collect phone by default, and `GET /v2/bookings` filters server-side on `attendeeEmail`. Config: `settings.calcom_*` (`CALCOM_API_KEY`, `CALCOM_BASE_URL`, `CALCOM_EVENT_TYPE_ID`, `CALCOM_TIMEZONE` — Phase 1 is one provider, one event type, hardcoded).

## Conventions worth knowing

- LLM access is exclusively through OpenRouter's OpenAI-compatible endpoint, never direct provider SDKs.
- Repo language is English: docstrings, comments, docs, and dev-facing strings (log messages, `pytest.skip` reasons, assertion messages, FastAPI `Field(description=...)` text) should be written in English. The exception is anything that's actually bot-output or bot-input in the live product — each agent's `SYSTEM_PROMPT`, tool return strings the agent relays to the client (e.g. `waitlist_negotiator`'s Cal.com tool responses, `agents/tools/memory.py`'s `save_memory`/`read_memory` return strings), the multimodal prompts in `worker/media.py` whose output feeds back into that Portuguese conversation, and the `AUTO_RESPONSE_*` constants sent straight to WhatsApp users — these stay in Portuguese by deliberate product decision, since end users are Portuguese speakers (see `docs/PROBLEM.md`). Simulated end-user messages in integration tests that exercise the real agent (e.g. `test_waitlist_negotiator.py`, `test_realistic_flows.py`) are kept in Portuguese for the same reason; test message/prompt content that's arbitrary fixture data for a middleware/token-counting test (e.g. `test_context_middleware.py`, `conftest.py`'s `sample_messages`) is also left as-is, since translating it risks silently changing token counts some tests assert on.
- Ruff: line length 88, double quotes, target py311, lint rules `E, F, I, UP`. Pyright: standard mode over `src/`.
