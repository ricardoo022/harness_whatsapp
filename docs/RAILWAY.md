# Deploying to Railway

Full guide for deploying whatsapp-langchain to Railway, covering service topology, internal networking, watch paths, and every required environment variable.

## Service Topology

The project uses 4 services on Railway:

| Service  | Dockerfile            | Port | Visibility | Replicas | Domain                       |
|----------|-----------------------|-------|--------------|----------|-------------------------------|
| API      | `Dockerfile.api`      | 8000  | Public      | 2        | `api-*.up.railway.app`        |
| Worker   | `Dockerfile.worker`   | ---   | Private      | 1        | ---                           |
| Frontend | `Dockerfile.frontend` | 3000  | Public      | 1        | `frontend-*.up.railway.app`   |
| DB       | `Dockerfile.db`       | 5432  | Private      | 1        | ---                           |

### API

Public service that receives Twilio webhooks and exposes the health check.

- **Public routes:** `/webhook/twilio` and `/health`
- **Protected routes:** `/api/*` require the `INTERNAL_SERVICE_TOKEN` header
- The Frontend talks to the API via Railway's internal network (`http://api.railway.internal:8000`), never through the public domain
- **2 replicas** to reduce downtime during redeploys

> **Note:** the current rate limit is in-memory. With 2 replicas, the effective limit is per instance, not global.

### Worker

Private service that consumes the PostgreSQL message queue.

- No exposed port --- doesn't receive HTTP requests
- Polls the database's queue table to process pending messages
- Runs the LangGraph agents and sends replies via Twilio

### Frontend

Next.js admin panel, public for administrator access.

- Consumes the API internally via `http://api.railway.internal:8000`
- `INTERNAL_SERVICE_TOKEN` ensures only the Frontend can call the `/api/*` routes
- Connects directly to the database for Better Auth (sessions, users, tokens)

### DB (PostgreSQL + pgvector)

Custom container using the `pgvector/pgvector:pg16` image.

- Only reachable via the internal network (private)
- Persistent volume mounted at `/var/lib/postgresql/data`
- pgvector enabled for semantic memory (extension created via SQL migration)
- **Not a native Railway plugin** --- uses `Dockerfile.db` with the pgvector image

---

## Internal Networking (Reference Variables)

Services talk to each other over Railway's private network. So the dashboard can visualize the connections between services, we use **reference variables** (`${{service.VARIABLE}}`) instead of hardcoded strings.

### Connections

```
                    +----------+
                    |    db    | (private)
                    | pgvector |
                    +----+-----+
              +----------+----------+
              |          |          |
         +----v---+ +----v----+ +--v-------+
         |  api   | | worker  | | frontend |
         | :8000  | | (priv.) | | Next.js  |
         +----+---+ +---------+ +--+-------+
              |                    |
              |<-------------------+
              |   INTERNAL_API_URL
              |   (internal network)
```

### DATABASE_URL (api, worker, frontend)

```
postgresql://${{db.POSTGRES_USER}}:${{db.POSTGRES_PASSWORD}}@${{db.RAILWAY_PRIVATE_DOMAIN}}:5432/${{db.POSTGRES_DB}}
```

This references the `db` service's variables and resolves to something like:

```
postgresql://postgres:PASSWORD@db.railway.internal:5432/whatsapp_langchain
```

### INTERNAL_API_URL (frontend)

```
http://${{api.RAILWAY_PRIVATE_DOMAIN}}:8000
```

Resolves to `http://api.railway.internal:8000`.

### Setting these via CLI

The Railway CLI (`railway variables`) shows the **resolved** values, but internally Railway stores the references. To set them via CLI, use single quotes so the shell doesn't interpret `${{}}` as bash substitution:

```bash
# DATABASE_URL referencing the db service
railway variables --service api --set 'DATABASE_URL=postgresql://${{db.POSTGRES_USER}}:${{db.POSTGRES_PASSWORD}}@${{db.RAILWAY_PRIVATE_DOMAIN}}:5432/${{db.POSTGRES_DB}}'

# INTERNAL_API_URL referencing the api service
railway variables --service frontend --set 'INTERNAL_API_URL=http://${{api.RAILWAY_PRIVATE_DOMAIN}}:8000'
```

> **Why not hardcode it?** Besides the dashboard visualization, if Railway changes internal hostnames or database credentials, the references update automatically.

---

## Watch Paths

Watch paths control which files trigger a redeploy for each service. Without them, any push to the branch redeploys every service --- even when the change doesn't affect that service.

Configured via the dashboard under **Service Settings > Source > Watch Paths**.

| Service      | Watch Paths                                                                                      | Reason                               |
|--------------|--------------------------------------------------------------------------------------------------|--------------------------------------|
| **API**      | `src/whatsapp_langchain/server/**`, `src/whatsapp_langchain/shared/**`, `pyproject.toml`, `uv.lock`, `Dockerfile.api` | API code + shared dependencies |
| **Worker**   | `src/whatsapp_langchain/worker/**`, `src/whatsapp_langchain/agents/**`, `src/whatsapp_langchain/shared/**`, `pyproject.toml`, `uv.lock`, `Dockerfile.worker` | Worker + agents + shared dependencies |
| **Frontend** | `frontend/**`                                                                                    | Isolated from the backend                   |
| **DB**       | `db/**`, `Dockerfile.db`                                                                         | Migrations and the Postgres image       |

### Why not just watch `src/**` for everything?

The `src/whatsapp_langchain/` directory holds code for both services:

```
src/whatsapp_langchain/
├── server/    # used only by the API
├── worker/    # used only by the Worker
├── agents/    # used only by the Worker
└── shared/    # used by both API and Worker
```

If both watched `src/**`, a change in `server/` would trigger a Worker redeploy (unnecessary), and vice versa. Granular watch paths avoid pointless redeploys.

### Why isn't `db/**` in the API/Worker watch paths?

SQL migrations run manually (`python db/migrate.py`), not during the services' build. A new migration shouldn't trigger an automatic redeploy --- you run the migration separately and only redeploy if the code changed.

> **Note:** Railway doesn't support watch paths via `railway.toml` for multiple services in the same repo. Configuration is done per-service through the dashboard.

---

## RAILWAY_DOCKERFILE_PATH

Every service using a custom Dockerfile **needs** the `RAILWAY_DOCKERFILE_PATH` variable pointing at the right file.

```bash
railway variables --service api --set 'RAILWAY_DOCKERFILE_PATH=Dockerfile.api'
railway variables --service worker --set 'RAILWAY_DOCKERFILE_PATH=Dockerfile.worker'
railway variables --service frontend --set 'RAILWAY_DOCKERFILE_PATH=Dockerfile.frontend'
railway variables --service db --set 'RAILWAY_DOCKERFILE_PATH=Dockerfile.db'
```

Without this variable, Railway uses its automatic builder (Railpack), which tries to detect the framework. For the `db` service, Railpack detected Python and failed with "No start command was found" --- because there's no Python app to run, just PostgreSQL.

---

## Migrations

The project has two migration mechanisms that coexist:

### 1. Automatic (API startup)

When the API starts, `lifespan` runs `run_migrations()` before accepting requests. This mechanism:

1. Creates the `_migrations` table if it doesn't exist (state tracking)
2. Reads every `.sql` file in `db/migrations/` in alphabetical order
3. Compares against the names already recorded in the `_migrations` table
4. Applies the pending ones and records each one

```python
# src/whatsapp_langchain/server/main.py (lifespan)
pool = await get_pool()
await run_migrations(pool)          # SQL migrations
await bootstrap_langgraph_schema()  # checkpointer + store tables
```

This means **you don't need to run migrations manually** after a deploy --- the API handles it automatically.

### 2. Manual (standalone script)

The `db/migrate.py` script does the same thing, but synchronously and independently. Useful for:

- Running migrations without starting the API
- Local debugging
- Applying migrations in environments where the API isn't running

```bash
# Local
python db/migrate.py

# On Railway (using the api service's variables)
railway run --service api python db/migrate.py
```

### Migration files

```
db/migrations/
├── 001_initial.sql                 # Message queue schema
├── 002_media_processing_audit.sql  # Media processing audit
├── 003_auth_schema.sql             # Auth schema
└── 004_better_auth_tables.sql      # Better Auth tables
```

To add a new migration, create a SQL file with the next sequential number (e.g. `005_new_feature.sql`). The alphabetical order of the file names determines the application order.

### Idempotency and replicas

Both mechanisms use the `_migrations` table with a `UNIQUE` constraint on the file name. If a migration was already applied, it's silently skipped.

With 2 API replicas, both try to run migrations on startup. `CREATE TABLE IF NOT EXISTS` and the `UNIQUE` constraint protect against duplicates in most cases. Under high concurrency, one of the replicas may hit a constraint error and fail to start --- but Railway's retry resolves this automatically.

### LangGraph bootstrap

Besides the SQL migrations, the API's startup also runs `bootstrap_langgraph_schema()`, which initializes:

- **Checkpointer** (`AsyncPostgresSaver`) --- tables for conversation persistence
- **Vector store** (`AsyncPostgresStore`) --- tables for semantic memory (when `MEMORY_ENABLED=true`)

These tables belong to LangGraph and don't appear in `db/migrations/`. LangGraph manages their schema internally via `.setup()`.

---

## Environment Variables

Below are all the required variables, organized by service.

### DB

| Variable | Value / Example | Description |
|----------|----------------|-----------|
| `POSTGRES_USER` | `postgres` | PostgreSQL user |
| `POSTGRES_PASSWORD` | --- | PostgreSQL password (generate with `openssl rand -base64 32`) |
| `POSTGRES_DB` | `whatsapp_langchain` | Database name |
| `PGDATA` | `/var/lib/postgresql/data/pgdata` | Data directory (inside the volume) |
| `RAILWAY_DOCKERFILE_PATH` | `Dockerfile.db` | Points at the Postgres container's Dockerfile |

### API

| Variable | Value / Example | Description |
|----------|----------------|-----------|
| `DATABASE_URL` | `${{db.*}}` (reference) | PostgreSQL connection string over the internal network |
| `ENVIRONMENT` | `production` | Runtime environment --- disables `/webhook/sync` in production |
| `LOG_LEVEL` | `info` | Log level (debug, info, warning, error) |
| `LOG_JSON` | `true` | Structured JSON logs (better for production) |
| `PORT` | `8000` | FastAPI port |
| `VALIDATE_TWILIO_SIGNATURE` | `true` | Validate Twilio webhook signatures |
| `TWILIO_AUTH_TOKEN` | --- | Twilio auth token (needed for signature validation) |
| `TWILIO_WEBHOOK_URL` | `https://api-*.up.railway.app` | Public base URL of the API (no path) |
| `RATE_LIMIT_PER_HOUR` | `30` | Max messages per phone number per hour |
| `MESSAGE_BUFFER_SECONDS` | `2.0` | Wait time to group consecutive messages |
| `INTERNAL_SERVICE_TOKEN` | --- | Token protecting the `/api/*` routes **(shared with the Frontend)** |
| `OPENROUTER_API_KEY` | --- | OpenRouter API key (needed for the LangGraph store bootstrap — embeddings) |
| `OPENROUTER_BASE_URL` | `https://openrouter.ai/api/v1` | OpenRouter base URL (same as above) |
| `MEMORY_ENABLED` | `true` | Enables semantic memory — controls whether the vector store is created on startup |
| `EMBEDDING_MODEL` | `openai/text-embedding-3-small` | Embedding model used in the store bootstrap |
| `EMBEDDING_DIMS` | `1536` | Embedding vector dimensions |
| `RAILWAY_DOCKERFILE_PATH` | `Dockerfile.api` | Points at the API's Dockerfile |

> **Why does the API need embedding variables?** On startup, the API calls `bootstrap_langgraph_schema()`, which initializes the checkpointer and vector store tables. The store needs the embedding configuration to build its indexes. Without these variables, startup fails when `MEMORY_ENABLED=true`.

### Worker

| Variable | Value / Example | Description |
|----------|----------------|-----------|
| `DATABASE_URL` | `${{db.*}}` (reference) | PostgreSQL connection string over the internal network |
| `ENVIRONMENT` | `production` | Runtime environment |
| `LOG_LEVEL` | `info` | Log level |
| `LOG_JSON` | `true` | Structured JSON logs |
| `OPENROUTER_API_KEY` | --- | OpenRouter API key |
| `OPENROUTER_BASE_URL` | `https://openrouter.ai/api/v1` | OpenRouter base URL |
| `OPENROUTER_MODEL` | --- | Main model for the agent |
| `OPENROUTER_MIDIA_MODEL` | --- | Model for media processing |
| `TWILIO_ACCOUNT_SID` | --- | Twilio Account SID |
| `TWILIO_API_KEY_SID` | --- | API Key SID for sending messages and downloading media |
| `TWILIO_API_KEY_SECRET` | --- | API Key Secret for sending messages and downloading media |
| `TWILIO_FROM_NUMBER` | `whatsapp:+14155238886` | Sender WhatsApp number |
| `TWILIO_OUTBOUND_MODE` | `real` | In production, keep Twilio sending in real mode |
| `POLL_INTERVAL_SECONDS` | `1.0` | Queue polling interval |
| `LEASE_SECONDS` | `60` | Max processing time before retry |
| `MAX_ATTEMPTS` | `3` | Max attempts per message |
| `MEDIA_IMAGE_ENABLED` | `true` | Enables image processing |
| `MEDIA_AUDIO_ENABLED` | `true` | Enables audio processing |
| `LLM_RATE_LIMIT_REQUESTS_PER_SECOND` | `0.5` | LLM request rate limit |
| `LLM_RATE_LIMIT_MAX_BURST` | `10` | Max burst requests to the LLM |
| `CONTEXT_STRATEGY` | `summarize` | Middleware context strategy |
| `TRIM_KEEP_TURNS` | `2` | Turns to keep when using trim |
| `SUMMARIZE_TRIGGER_TOKENS` | `4000` | Tokens that trigger summarization |
| `SUMMARIZE_KEEP_MESSAGES` | `10` | Messages to keep after summarizing |
| `SUMMARIZE_MODEL` | --- | Model used for summarization |
| `MEMORY_ENABLED` | `true` | Enables semantic memory |
| `MEMORY_SEARCH_LIMIT` | `5` | Max memories returned per search |
| `EMBEDDING_MODEL` | `openai/text-embedding-3-small` | Embedding model |
| `EMBEDDING_DIMS` | `1536` | Embedding vector dimensions |
| `RAILWAY_DOCKERFILE_PATH` | `Dockerfile.worker` | Points at the Worker's Dockerfile |

> `TWILIO_AUTH_TOKEN` only lives on the `api` service, where the
> inbound webhook signature is validated. The worker uses `TWILIO_ACCOUNT_SID`,
> `TWILIO_API_KEY_SID`, `TWILIO_API_KEY_SECRET`, and `TWILIO_FROM_NUMBER`.

### Frontend

| Variable | Value / Example | Description |
|----------|----------------|-----------|
| `DATABASE_URL` | `${{db.*}}` (reference) | PostgreSQL connection string (for Better Auth) |
| `ENVIRONMENT` | `production` | Enables production guard rails on the frontend |
| `INTERNAL_API_URL` | `http://${{api.RAILWAY_PRIVATE_DOMAIN}}:8000` | Internal API URL (Railway private network) |
| `INTERNAL_SERVICE_TOKEN` | --- | Token to authenticate against the `/api/*` routes **(shared with the API)** |
| `BETTER_AUTH_SECRET` | --- | Secret for Better Auth sessions (generate with `openssl rand -base64 32`) |
| `BETTER_AUTH_URL` | `https://frontend-*.up.railway.app` | Public Frontend URL (used by Better Auth for callbacks) |
| `RAILWAY_DOCKERFILE_PATH` | `Dockerfile.frontend` | Points at the Frontend's Dockerfile |

---

## Bootstrapping the first admin

In production, the frontend **no longer** creates a default admin automatically.
The first user must be created manually, with explicit credentials.

Example:

```bash
cd frontend
ENVIRONMENT=production \
ADMIN_EMAIL=admin@yourcompany.com \
ADMIN_PASSWORD='a-strong-password-here' \
npx tsx scripts/seed-admin.ts
```

After seeding:
- sign in via `/login`
- confirm access to the panel
- change the password if needed in `/settings`

> The script rejects the default credentials when `ENVIRONMENT=production`.
> The frontend also fails fast in production if `INTERNAL_SERVICE_TOKEN` or
> `BETTER_AUTH_SECRET` are weak.

---

## Deploy Checklist

1. Create the project on Railway
2. Create the 4 services (db, api, worker, frontend) pointing at the same repo
3. Set `RAILWAY_DOCKERFILE_PATH` on each service
4. Configure the DB variables (user, password, database, pgdata)
5. Configure `DATABASE_URL` with reference variables on the 3 services
6. Configure each service's specific variables (tables above)
7. Generate a public domain for API and Frontend
8. Update `TWILIO_WEBHOOK_URL` with the API's real domain
9. Update `BETTER_AUTH_URL` with the Frontend's real domain
10. Configure watch paths per service (see table above)
11. Configure 2 replicas on the API
12. Add a volume to the DB service (`/var/lib/postgresql/data`)
13. Verify migrations (they run automatically on API startup --- check logs for `migration_applying`)
14. Test the health check: `GET https://api-*.up.railway.app/health`
15. Run the manual first-admin seed with strong credentials
16. Test login on the panel and full navigation
17. Test the full flow: WhatsApp message -> queue -> worker -> reply
