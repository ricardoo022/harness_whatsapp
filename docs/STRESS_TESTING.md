# Stress Testing

## Why load test?

Unit tests validate that each function does what it should. Load tests validate that the **entire system** survives when many users show up at once.

Without load tests, you only discover bottlenecks in production — when it's already too late. With them, you can:

- Find the breaking point before your users do
- Validate that the asynchronous architecture (queue + worker) actually scales
- Measure real latencies under pressure (p50, p95, p99)
- Make sure rate limiting, debounce, and backpressure work as expected

**Key difference:**

| Aspect | Unit test | Load test |
|---------|---------------|----------------|
| Scope | One function/module | Whole system |
| Goal | Logical correctness | Performance and stability |
| Duration | Milliseconds | Minutes |
| Dependencies | Mocked | Real (DB, API, LLM) |

## Available scenarios

`locustfile.py` defines two virtual-user classes, each simulating a different usage pattern:

| Scenario | Class | Endpoint | Weight | Wait Time | Signature |
|---------|--------|----------|------|-----------|------------|
| Async webhook | `TwilioWebhookUser` | `/webhook/twilio` | 10 (normal) / 1 (long) | 1-3s | Yes (HMAC-SHA1) |
| Burst | `BurstUser` | `/webhook/twilio` | 1 | 5-15s (between bursts) | Yes |

### Async webhook (TwilioWebhookUser)

Main scenario. Simulates users sending messages through the Twilio webhook with a valid HMAC-SHA1 signature. The API enqueues the message and returns `200` immediately — the worker processes it afterward.

### Burst (BurstUser)

Simulates bursts of 5-20 messages with a 0.1-0.5s interval between them (like a user pasting several lines). Stresses rate limiting, queue growth, and database stability under many concurrent writes.

## How to run it

### Locally (no Docker)

```bash
cd /path/to/whatsapp-langchain/stress
uv venv
source .venv/bin/activate
uv pip install -r requirements.txt
export TWILIO_AUTH_TOKEN=your_token
export TWILIO_WEBHOOK_URL=http://localhost:8000
locust
```

Open http://localhost:8089 for Locust's web UI.

### Via Docker Compose (testing profile)

The `stress` service is configured with the `testing` profile, so it doesn't start alongside the main services. To start it:

```bash
docker compose --profile testing up stress
```

This starts Locust pointing at the `api` service over the Compose internal network. Open http://localhost:8089.

> **Note:** the `TWILIO_AUTH_TOKEN` and `TWILIO_WEBHOOK_URL` variables are already configured in `docker-compose.yml`. The token comes from `.env` (or falls back to `test-token`).

### Headless mode (CI/CD)

To run without the graphical interface (useful in CI pipelines):

```bash
locust --headless -u 50 -r 5 -t 120s -f locustfile.py --host http://localhost:8000
```

Parameters:
- `-u 50`: 50 concurrent users
- `-r 5`: ramp-up of 5 users per second
- `-t 120s`: total duration of 120 seconds
- `--host`: base API URL

### Against Railway (real stack)

To test against the real Railway environment, you need to prepare it **before** running Locust. Without this preparation, the stress test can send hundreds of real messages via Twilio (cost!) or get blocked by the rate limiter.

#### 1. Prepare variables on Railway

Open the Railway dashboard and adjust the variables below **before** starting the test:

| Service | Variable | Change to | Normal value | Why |
|---------|----------|-------------|--------------|---------|
| **worker** | `TWILIO_OUTBOUND_MODE` | `mock` | `real` | Prevents the Worker from sending real messages via Twilio during the test. Without this, every processed message triggers a real Twilio call (cost + spam). |
| **worker** | `LLM_RATE_LIMIT_REQUESTS_PER_SECOND` | `5` | `0.5` | Increases LLM throughput to drain the queue faster during the test. |
| **worker** | `LLM_RATE_LIMIT_MAX_BURST` | `20` | `10` | Allows larger bursts to the LLM, matching the BurstUser scenario. |
| **api** | `RATE_LIMIT_PER_HOUR` | `500` (or more) | `30` | The default rate limit (30/hour per phone) quickly blocks Locust's virtual users. Increase it so the test isn't interrupted by 429s. |

> **Important:** After the test, **revert every variable** to its normal value. In particular, `TWILIO_OUTBOUND_MODE` must go back to `real` for the bot to work normally.

#### 2. Get the credentials

You need two values from Railway (available in the **API** service's variables):

- `TWILIO_AUTH_TOKEN` — the same token configured on the API (needed to generate valid HMAC-SHA1 signatures)
- `TWILIO_WEBHOOK_URL` — the API's public URL (e.g. `https://api-production-xxxx.up.railway.app`)

#### 3. Run the test

```bash
cd stress
source .venv/bin/activate

# Configure with Railway's values
export TWILIO_AUTH_TOKEN=railway_token
export TWILIO_WEBHOOK_URL=https://api-production-xxxx.up.railway.app

# With Web UI (recommended for the first run)
# IMPORTANT: the host MUST include https:// — without it Locust fails with MissingSchema
locust -f locustfile.py --host https://api-production-xxxx.up.railway.app

# Or headless
locust -f locustfile.py \
  --host https://api-production-xxxx.up.railway.app \
  -u 5 -r 1 --run-time 3m --headless --only-summary \
  TwilioWebhookUser BurstUser
```

#### 4. After the test — revert the variables

Revert checklist on Railway:

| Service | Variable | Revert to |
|---------|----------|--------------|
| **worker** | `TWILIO_OUTBOUND_MODE` | `real` |
| **worker** | `LLM_RATE_LIMIT_REQUESTS_PER_SECOND` | `0.5` |
| **worker** | `LLM_RATE_LIMIT_MAX_BURST` | `10` |
| **api** | `RATE_LIMIT_PER_HOUR` | `30` |

> **Careful:** If you forget to revert `TWILIO_OUTBOUND_MODE` to `real`, the bot stops replying on WhatsApp (messages get processed but the replies are discarded).

## Recommended scenarios

| Scenario | Users | Ramp-up | Duration | Goal |
|---------|----------|---------|---------|----------|
| Baseline | 10 | 2/s | 60s | Validate basic functionality |
| Normal | 50 | 5/s | 120s | Typical operating load |
| Peak | 200 | 10/s | 300s | Simulate peak hours |
| Stress | 500 | 20/s | 300s | Find the breaking point |

Start with **Baseline** to make sure everything works, then scale up gradually. If Baseline already shows errors, fix those before moving to bigger scenarios.

## Interpreting results

### Key metrics

- **RPS (Requests per Second)**: the API's throughput — how many requests it can process per second
- **p50/p95/p99 latency**: response time percentiles. p50 = median, p95 = "almost everyone", p99 = worst cases
- **Error rate**: percentage of 4xx/5xx responses. Under normal operation, this should be close to 0%
- **Queue drain rate**: how fast the worker processes the queue. If the queue only grows, the worker is slower than the inflow

## Identifying bottlenecks

When results aren't good, use this table to diagnose:

| Symptom | Likely cause | What to check |
|---------|---------------|-----------------|
| High latency on enqueue | Slow API | Database connection, pool size |
| Queue grows without draining | Slow worker | LLM rate limit, number of workers |
| Connection errors | Saturated DB | PostgreSQL `pool_size`, open connections |
| 429 errors from OpenRouter | LLM throttled | Adjust `LLM_RATE_LIMIT_*` in `.env` |
| 403 errors on the webhook | Invalid signature | `TWILIO_AUTH_TOKEN` correct and consistent |

## Usage contexts

1. **Local exploration**: run the Baseline scenario with the full Docker stack and observe how the asynchronous queue behaves — how quickly the API enqueues versus the pace at which the Worker drains it, gated by the LLM. This is the best exercise for understanding *why* asynchronous queues exist.

2. **Operational validation**: run the async scenario with a valid signature against the real Railway environment before going to production. Confirm the system can handle the expected load without a growing queue backlog.

---

## Real results — Railway staging (2026-03-08)

Test run against the staging environment on Railway to validate hardware capacity before promoting to production.

### Test configuration

| Parameter | Value |
|-----------|-------|
| **Host** | `https://api-production-5b93.up.railway.app` |
| **Scenarios** | `TwilioWebhookUser` + `BurstUser` |
| **Users** | 5 concurrent |
| **Spawn rate** | 1 user/s |
| **Duration** | 3 minutes |
| **Signature** | Valid HMAC-SHA1 (same token as the API) |

### Environment configuration

| Service | Config |
|---------|--------|
| **API** | 2 replicas, `RATE_LIMIT_PER_HOUR=200` |
| **Worker** | 1 replica, `TWILIO_OUTBOUND_MODE=mock`, `LLM_RATE_LIMIT_REQUESTS_PER_SECOND=5`, `LLM_RATE_LIMIT_MAX_BURST=20` |
| **DB** | pgvector/pg16, persistent volume |
| **LLM** | `x-ai/grok-4.1-fast` via OpenRouter |

### API results (Locust)

![Final Locust statistics](images/stress-final-statistics.png)

| Metric | Value |
|---------|-------|
| Total requests | **564** |
| Failures | **0 (0%)** |
| Average throughput | **3.1-3.5 req/s** |
| p50 latency | **140ms** |
| p95 latency | **150ms** |
| p99 latency | **400ms** |
| Min latency | **129ms** |
| Max latency | **482ms** |

### Performance charts

![Locust charts — RPS, Response Time and Users](images/stress-final-charts.png)

**Total Requests per Second**: RPS varied between 2-5 req/s, averaging a stable ~3.5 req/s. This variation is normal — BurstUser sends bursts (peaks) followed by pauses (valleys). Zero failures throughout the test (red line at 0).

**Response Times**: p50 (yellow) stable at ~140ms throughout the test. p95 (purple) mostly around ~150ms with occasional spikes up to ~480ms. The spikes are likely caused by GC or cold starts on the API replicas.

**Number of Users**: 5 constant users throughout the test, with a gradual ramp-up at the start.

### Worker behavior

The Worker processed messages sequentially, one at a time:

- **Processing rate**: ~10-12 messages/min (~1 msg every 4-6s)
- **Bottleneck**: LLM latency (grok-4.1-fast takes 3-8s per response)
- **Inflow rate**: ~200 msgs/min (3.5 req/s, with debounce grouping some)
- **Result**: the queue grew ~190 msgs/min during the test

The Worker can't drain the queue as fast as 5 users send messages. This is expected with 1 sequential Worker — the bottleneck isn't the hardware (CPU/memory/DB), it's the **external LLM's latency**.

### Conclusions

1. **API**: excellent hardware. 140ms median with zero errors under 3.5 req/s. The 2 replicas handle the load with no issues.

2. **DB**: no connection errors or timeouts. PostgreSQL handled the concurrent queue writes without saturating.

3. **Worker**: the bottleneck is the LLM, not the hardware. To increase queue-draining capacity, the options are:
   - Scale to more Worker replicas (processing parallelism)
   - Use a faster model (lower latency per message)
   - Accept the buildup, knowing the queue drains once load decreases

4. **Rate limit**: 200/hour per phone was enough for the test. In production, the right value depends on expected usage — start conservative (30-50) and adjust based on real metrics.

### Worker scalability (learning notes + production-ready guidance)

When the queue grows continuously, the main point isn't "make the worker async" (it already uses async I/O), it's increasing effective processing capacity.

#### Recommended staged strategy

| Stage | Action | Complexity | Risk | When to use |
|-------|------|--------------|-------|-------------|
| 1 | Increase Worker replicas (horizontal scaling) | Low | Low | First response to a backlog |
| 2 | Use a faster LLM (lower latency per response) | Low | Medium (quality/cost) | When inference time is the bottleneck |
| 3 | Add internal per-process concurrency (N inflight with a limit) | Medium | Medium/High | When replicas alone aren't enough |
| 4 | Introduce serialization by `thread_id` | Medium | Low | Mandatory once you raise concurrency, to preserve per-conversation order |

#### Rule of thumb

1. Start with **replicas** (2, 3, 4...) and measure `queue_drain_rate` vs. `queue_ingress_rate`.
2. If the queue still builds up at the expected peak, reduce average LLM latency (model/parameters).
3. Only then implement internal worker concurrency, with an explicit limit to avoid overloading external dependencies.
4. When raising concurrency, guarantee ordered processing per conversation (`thread_id`) so context coherence isn't broken.

#### Operational target

To declare capacity adequate, the queue drain rate must be greater than or equal to the ingress rate during the target peak for at least 15 minutes, with no sustained backlog growth.

### How to reproduce this test

```bash
# 1. Install dependencies (isolated virtual environment)
cd stress
uv venv
source .venv/bin/activate
uv pip install -r requirements.txt

# 2. Configure variables (use the same tokens as Railway)
export TWILIO_AUTH_TOKEN=<your Twilio account token>
export TWILIO_WEBHOOK_URL=https://your-api.up.railway.app

# 3. Run with the web dashboard (recommended for the first run)
locust -f locustfile.py \
  --host https://your-api.up.railway.app \
  -u 5 -r 1 --run-time 3m --autostart \
  TwilioWebhookUser BurstUser
# Open http://localhost:8089 to see the dashboard

# 4. Run headless (for CI or automation)
locust -f locustfile.py \
  --host https://your-api.up.railway.app \
  -u 5 -r 1 --run-time 3m --headless --only-summary \
  TwilioWebhookUser BurstUser
```

---

## Comparison: 1 Worker vs 4 Workers (2026-03-08)

Second test, run right after the first, with the only change being the number of Worker replicas (1 → 4). Goal: validate that horizontal scaling solves the queue-draining bottleneck.

### Test configuration (identical to the previous one)

| Parameter | Value |
|-----------|-------|
| **Host** | `https://api-production-5b93.up.railway.app` |
| **Scenarios** | `TwilioWebhookUser` + `BurstUser` |
| **Users** | 5 concurrent |
| **Spawn rate** | 1 user/s |
| **Duration** | 3 minutes |

### Environment change

| Service | Before | After |
|---------|-------|--------|
| **Worker** | 1 replica | **4 replicas** |
| Other services | Unchanged | Unchanged |

### API results (Locust) — 4 Workers

![Final Locust statistics — 4 Workers](images/stress-4w-final-statistics.png)

| Metric | 1 Worker | 4 Workers | Change |
|---------|----------|-----------|----------|
| Total requests | 564 | **570** | +1% |
| Failures | 0 (0%) | **0 (0%)** | — |
| Average throughput | 3.1-3.5 req/s | **3.3 req/s** | Stable |
| p50 latency | 140ms | **140ms** | Same |
| p95 latency | 150ms | **150ms** | Same |
| p99 latency | 400ms | **400ms** | Same |
| Min latency | 129ms | **129ms** | Same |
| Max latency | 482ms | **482ms** | Same |

**API conclusion**: identical metrics. This confirms the API was never the bottleneck — its 2 replicas handle the load regardless of how many Workers exist.

### Performance charts — 4 Workers

![Locust charts — RPS, Response Time and Users — 4 Workers](images/stress-4w-final-charts.png)

**Total Requests per Second**: RPS stabilized at ~3.3 req/s after the initial ramp-up. Less variation than the 1-Worker test, indicating more predictable behavior. Zero failures throughout the test.

**Response Times**: p50 stable at ~140ms. p95 showed spikes early on (up to ~480ms during ramp-up) but stabilized around ~150ms. Consistent with the previous test — the initial spikes are caused by cold starts or GC on the API replicas.

**Number of Users**: 5 constant users, with a gradual ramp-down at the end of the test.

### Worker behavior — 4 Workers

With 4 replicas, the Workers processed messages **in parallel**:

| Metric | 1 Worker | 4 Workers | Improvement |
|---------|----------|-----------|----------|
| Processing rate | ~10-12 msgs/min | **~40-48 msgs/min** | **~4x** |
| Messages processed in 3 min | ~28 | **~352** | **~12x** (includes backlog from the previous test) |
| Workers active simultaneously | 1 | **4** (confirmed in the logs) | — |
| Queue growth | ~190 msgs/min | **~160 msgs/min** | Reduced, but still positive |

Railway's logs confirmed real parallelism: messages being claimed and processed simultaneously by different replicas (IDs 373, 375, 376, 377, 378, 379, 380 processed at the same time).

### Comparative analysis

1. **API (client side)**: no measurable difference. The API enqueues and returns in ~140ms regardless of the backend. This validates the async architecture — the user-facing response time is decoupled from processing time.

2. **Worker (processing side)**: throughput ~4x higher, proportional to the number of replicas. Each Worker processes ~10-12 msgs/min (limited by LLM latency), so 4 Workers = ~40-48 msgs/min.

3. **Queue**: still grows during the peak (inflow ~200 msgs/min > drain ~45 msgs/min), but drains ~4x faster once load decreases. To zero out growth under this load, you'd need ~16-20 Workers — but that implies ~16-20 concurrent LLM calls, which could hit the provider's rate limits.

4. **Cost-benefit**: scaling from 1 → 4 Workers gave a linear, predictable improvement. No DB connection errors, no queue-claim conflicts (`pg_advisory_xact_lock` works correctly), no API latency degradation.

### Next steps to scale beyond 4 Workers

If queue growth during the peak is still unacceptable:

1. **More replicas** (8, 12...): linear improvement until you hit the LLM's rate limit or saturate DB connections
2. **Faster model**: swapping `grok-4.1-fast` for a lower-latency model (e.g. `grok-4.1-mini`) reduces time per message, increasing throughput per Worker
3. **Internal concurrency**: have each Worker process N messages in parallel (with a limit) — multiplies throughput without needing more replicas
4. **Per-conversation serialization**: when raising concurrency, ensure messages from the same conversation (`thread_id`) are processed in order

> **Rule of thumb**: start with replicas (simple, low risk). Only implement internal concurrency once replicas alone aren't enough, or when the cost per replica becomes prohibitive.
