# Stress Testing with Locust

Load-testing infrastructure for the WhatsApp LangChain API using [Locust](https://locust.io/).

## What is stress testing?

Stress testing simulates multiple users sending messages simultaneously to identify bottlenecks, capacity limits, and behavior under pressure. Unlike unit tests, which validate correctness, load tests validate **performance and resilience**.

## Prerequisites

- Python 3.12+
- [uv](https://docs.astral.sh/uv/) installed
- The API running locally (`make up`) or in a remote environment
- The same `TWILIO_AUTH_TOKEN` configured on the API

## Environment variables

| Variable | Required | Description |
|---|---|---|
| `TWILIO_AUTH_TOKEN` | Yes | Twilio token (same as the API) — used to sign requests |
| `TWILIO_WEBHOOK_URL` | Yes | Base webhook URL (e.g. `http://localhost:8000`) |

## Running locally

```bash
cd stress

# Creates a virtual environment and installs dependencies
uv venv
source .venv/bin/activate
uv pip install -r requirements.txt

# Configure the variables (use the same token as the API)
export TWILIO_AUTH_TOKEN=your_token_here
export TWILIO_WEBHOOK_URL=http://localhost:8000

# Starts Locust
locust
```

Open the Web UI at **http://localhost:8089** to set the number of users and start the test.

## Running via Docker

```bash
cd stress

# Build the image
docker build -t whatsapp-stress .

# Run the container
docker run -p 8089:8089 \
  -e TWILIO_AUTH_TOKEN=your_token_here \
  -e TWILIO_WEBHOOK_URL=http://host.docker.internal:8000 \
  whatsapp-stress
```

> **Note:** Use `host.docker.internal` instead of `localhost` when the API runs on the host machine outside Docker.

Open the Web UI at **http://localhost:8089**.

## Test scenarios

| Scenario | Weight | Description |
|---|---|---|
| Normal message | 10 | Short sentences (3-15 words) — simulates casual conversation |
| Long message | 1 | ~10-sentence paragraphs — tests text-size limits |

## Testing online (Railway)

To run against the API on Railway, prepare the environment first so you don't send real messages or get blocked by the rate limiter.

### 1. Adjust variables on Railway (before the test)

In the Railway dashboard, temporarily change:

| Service | Variable | Change to | Why |
|---------|----------|-------------|---------|
| **worker** | `TWILIO_OUTBOUND_MODE` | `mock` | Prevents real messages being sent via Twilio (cost + spam) |
| **worker** | `LLM_RATE_LIMIT_REQUESTS_PER_SECOND` | `5` | Increases LLM throughput to drain the queue |
| **worker** | `LLM_RATE_LIMIT_MAX_BURST` | `20` | Allows larger bursts to the LLM |
| **api** | `RATE_LIMIT_PER_HOUR` | `500` | The default (30/hour) blocks the virtual users quickly |

### 2. Run the test

```bash
cd stress
source .venv/bin/activate

# Use the API service's values on Railway
export TWILIO_AUTH_TOKEN=railway_token
export TWILIO_WEBHOOK_URL=https://api-production-xxxx.up.railway.app

locust -f locustfile.py --host https://api-production-xxxx.up.railway.app
```

Open http://localhost:8089 to configure users and start.

> **Note:** the **Host** field in the Web UI must include `https://`. Without the scheme, Locust fails with `MissingSchema`.

### 3. Revert the variables (after the test)

**Don't forget!** Revert on Railway:

| Service | Variable | Revert to |
|---------|----------|--------------|
| **worker** | `TWILIO_OUTBOUND_MODE` | `real` |
| **worker** | `LLM_RATE_LIMIT_REQUESTS_PER_SECOND` | `0.5` |
| **worker** | `LLM_RATE_LIMIT_MAX_BURST` | `10` |
| **api** | `RATE_LIMIT_PER_HOUR` | `30` |

> **If you forget to revert `TWILIO_OUTBOUND_MODE`**, the bot stops replying on WhatsApp.

For full documentation with real results and scalability analysis, see [docs/STRESS_TESTING.md](../docs/STRESS_TESTING.md).

## Headless mode (no Web UI)

To run without the graphical interface (useful in CI/CD):

```bash
locust --headless -u 10 -r 2 -t 60s \
  -f locustfile.py \
  --host http://localhost:8000
```

- `-u 10`: 10 concurrent users
- `-r 2`: 2 new users per second (ramp-up)
- `-t 60s`: run for 60 seconds
