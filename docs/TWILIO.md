# Twilio Integration — Setup, Webhook, and Cloudflared

Guide for setting up sending and receiving WhatsApp messages via Twilio.

## Overview

```
WhatsApp user
       │
       ▼
Twilio (cloud)
       │  POST /webhook/twilio?agent=waitlist_negotiator
       │  X-Twilio-Signature: <HMAC-SHA1>
       ▼
cloudflared tunnel ──► API (localhost:8000)
                              │
                              ▼
                       PostgreSQL (queue)
                              │
                              ▼
                       Worker ──► TwilioClient.send_typing()
                              │
                              ▼
                       graph.ainvoke()
                              │
                              ▼
                       TwilioClient.send_message() ──► WhatsApp
```

## 1. Prerequisites

- Twilio account with an active WhatsApp sandbox
- `cloudflared` installed ([download](https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/downloads/))
- Local stack running (`make up` or `make db` + `make api` + `make worker`)

### 1.1 Create a Twilio account (from scratch)

1. Go to the [Twilio Console](https://console.twilio.com/) and click **Sign up**.
2. Confirm your email and phone number.
3. Follow the standard onboarding flow until you reach the dashboard.
4. If your account is on trial, keep the trial active (it's enough for the sandbox).

> Tip: if SMS confirmation fails, try voice-call validation.

### 1.2 Get credentials from the Console (SID, Token, and API Key)

1. In the Dashboard, copy:
   - `Account SID` (starts with `AC`)
   - `Auth Token` (click **Show** to reveal it)
2. Go to **Account → API keys & tokens** and click **Create API Key**.
3. Fill in:
   - **Friendly name**: e.g. `whatsapp-langchain-worker`
   - **Region**: `United States - Default`
   - **Key type**: prefer `Standard`/`Main` when available.
4. If only `Restricted` is available, select the minimal send permissions:
   - Product `Messaging`
   - Resource `Messages` with `Create` permission (optionally `Read` for debugging)
5. Create the key and copy:
   - `API Key SID` (starts with `SK`)
   - `API Key Secret`

> The `API Key Secret` is shown only once. Save it immediately.

## 2. Environment variables

Twilio authentication is split into two contexts:

- **Outbound** (Worker → Twilio): uses an API Key (`TWILIO_API_KEY_SID` + `TWILIO_API_KEY_SECRET`)
- **Inbound** (signature validation): uses `TWILIO_AUTH_TOKEN`

All Twilio variables in `.env`:

```bash
# === Twilio ===
# Account SID (Console → Account Info)
TWILIO_ACCOUNT_SID=ACxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx

# --- Outbound (Worker → Twilio Messages API) ---
# mock in local dev / real for actual sending
TWILIO_OUTBOUND_MODE=mock

# API Key: Console → Account → API keys & tokens → Create API Key
TWILIO_API_KEY_SID=SKxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx
TWILIO_API_KEY_SECRET=xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx

# Sandbox WhatsApp number (Console → Messaging → Try it out → WhatsApp)
TWILIO_FROM_NUMBER=whatsapp:+14155238886

# --- Inbound (webhook signature validation) ---
# Auth Token: Console → Account Info (for HMAC-SHA1)
TWILIO_AUTH_TOKEN=xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx

# Enable signature validation in production
VALIDATE_TWILIO_SIGNATURE=false

# Public base URL of the tunnel — domain only, no path
# (e.g. https://abc.trycloudflare.com, do NOT include /webhook/twilio)
TWILIO_WEBHOOK_URL=
```

In local development, `TWILIO_OUTBOUND_MODE=mock` lets you validate the
queue, worker, admin panel, and E2E flow without consuming sandbox quota.
For real WhatsApp tests, switch to `TWILIO_OUTBOUND_MODE=real`.

**Where to find them:**
- `TWILIO_ACCOUNT_SID` and `TWILIO_AUTH_TOKEN`: [Twilio Console](https://console.twilio.com/) → Account Info
- `TWILIO_API_KEY_SID` and `TWILIO_API_KEY_SECRET`: Console → Account → API keys & tokens → Create API Key
- `TWILIO_FROM_NUMBER`: Console → Messaging → Try it out → Send a WhatsApp message

## 3. Activate the WhatsApp sandbox

1. Go to [Twilio Console → WhatsApp Sandbox](https://console.twilio.com/us1/develop/sms/try-it-out/whatsapp-learn)
2. Send the activation message (e.g. "join <code>") from your phone to the sandbox number
3. Confirm the sandbox is active (status "Connected")
4. Copy the sandbox number shown on screen (e.g. `+1 415 523 8886`) and set:
   - `TWILIO_FROM_NUMBER=whatsapp:+14155238886`

> The sandbox expires after 72h. If it stops working, resend the activation message.

## 4. Local tunnel with cloudflared

Cloudflared creates a public tunnel → localhost with no Cloudflare account required.

```bash
# Start the tunnel (API port)
cloudflared tunnel --url http://localhost:8000
```

Expected output:
```
INF +----------------------------+
INF |  Your quick Tunnel has been created! Visit it at:
INF |  https://random-name.trycloudflare.com
INF +----------------------------+
```

Copy the generated URL (e.g. `https://random-name.trycloudflare.com`) and set it in `.env`:

```bash
TWILIO_WEBHOOK_URL=https://random-name.trycloudflare.com
```

> The URL changes every time cloudflared restarts. If it restarts, update `.env` and the webhook in the Twilio Console.

### Why cloudflared instead of ngrok?

- Zero config: no account, token, or login required
- No rate limits on the free tier
- Same protocol (HTTPS with a valid cert)
- Native HTTP/2 support

## 5. Configure the webhook in Twilio

1. Go to [Twilio Console → WhatsApp Sandbox Settings](https://console.twilio.com/us1/develop/sms/settings/whatsapp-sandbox)
2. Under "When a message comes in", set:
   ```
   https://random-name.trycloudflare.com/webhook/twilio?agent=waitlist_negotiator
   ```
   Method: **HTTP POST**
3. Save

### Verify the tunnel is working

```bash
curl https://random-name.trycloudflare.com/health
# {"status":"ok","database":"connected","version":"0.1.0"}
```

## 6. End-to-end test

### 6.1 Simulated flow (no real Twilio)

```bash
# Simulates what Twilio would send
curl -X POST "http://localhost:8000/webhook/twilio?agent=waitlist_negotiator" \
  -d "MessageSid=SMTEST001" \
  -d "From=whatsapp:+5511999999999" \
  -d "To=whatsapp:+14155238886" \
  -d "Body=Hi, local test" \
  -d "NumMedia=0"
```

Check it:
```bash
curl http://localhost:8000/api/chats/+5511999999999
```

> In this mode, VALIDATE_TWILIO_SIGNATURE should be `false` (default).

### 6.2 Real flow (Twilio + WhatsApp)

1. Confirm all services are running:
   ```bash
   make logs
   # api, worker, and db should be healthy
   ```

2. Confirm the tunnel:
   ```bash
   curl https://random-name.trycloudflare.com/health
   ```

3. Send a WhatsApp message to the sandbox number

4. Check the logs:
   ```bash
   make logs
   # Look for: webhook_twilio_received, message_claimed, twilio_typing_sent, message_processed
   ```

5. The agent's reply should arrive on WhatsApp (if `TWILIO_ACCOUNT_SID`, `TWILIO_API_KEY_SID`, `TWILIO_API_KEY_SECRET`, and `TWILIO_FROM_NUMBER` are configured)

### 6.3 Enable signature validation

To test with real validation:

```bash
VALIDATE_TWILIO_SIGNATURE=true
TWILIO_AUTH_TOKEN=<your-auth-token>
TWILIO_WEBHOOK_URL=https://random-name.trycloudflare.com
```

Restart the API (`make api` or `docker compose restart api`).

Test that an invalid signature is rejected:
```bash
curl -X POST "https://random-name.trycloudflare.com/webhook/twilio?agent=waitlist_negotiator" \
  -d "MessageSid=SMFAKE" \
  -d "From=whatsapp:+5511999999999" \
  -d "Body=Test without signature" \
  -d "NumMedia=0"
# Should return 403 (Missing Twilio signature)
```

### How signature validation works

`TWILIO_AUTH_TOKEN` **is not something you generate** --- it's created by Twilio
and shown on the [Console → Account Info](https://console.twilio.com/) page.
It's a secret only you and Twilio know.

On every webhook POST, Twilio computes an HMAC-SHA1 using:

1. The `Auth Token` (shared secret)
2. The full webhook URL (including query params like `?agent=waitlist_negotiator`)
3. The POST parameters sorted alphabetically (`Body`, `From`, `MessageSid`, etc.)

The result goes in the request's `X-Twilio-Signature` header.

```
Twilio                                      Your API
  │                                            │
  │  POST /webhook/twilio?agent=waitlist_negotiator │
  │  X-Twilio-Signature: "abc123..."           │
  │  Body=Hi&From=whatsapp:+5511...            │
  │────────────────────────────────────────────>│
  │                                            │
  │                         1. Extracts X-Twilio-Signature from the header
  │                         2. Rebuilds the public URL via TWILIO_WEBHOOK_URL
  │                            (needed because behind a proxy the internal
  │                             URL is http://0.0.0.0:8000, not the public one)
  │                         3. Recomputes the HMAC-SHA1 with:
  │                            - TWILIO_AUTH_TOKEN (same secret)
  │                            - rebuilt URL
  │                            - POST parameters
  │                         4. Compares the two hashes:
  │                            match → 200 (accepted)
  │                            no match → 403 (rejected)
```

**Why is this secure?** Without the `Auth Token`, nobody can forge the signature.
If someone POSTs directly to your webhook (e.g. a malicious bot), the HMAC
won't match and the API returns 403. The token itself never travels over the
network --- only the hash derived from it.

**Why is `TWILIO_WEBHOOK_URL` required in production?** Behind a proxy (Railway,
cloudflared), the internal `request.url` shows `http://0.0.0.0:8000/...`, but
Twilio signed using the public URL `https://api-*.up.railway.app/...`. If the
URL doesn't match on reconstruction, the HMAC diverges and validation fails
with 403 --- even for a legitimate Twilio request.

## 7. Variables per service

| Variable | API | Worker | Required |
|---|---|---|---|
| `DATABASE_URL` | yes | yes | yes |
| `OPENROUTER_API_KEY` | no | yes | yes (for the agent) |
| `TWILIO_OUTBOUND_MODE` | no | yes | no (default: mock outside production) |
| `TWILIO_ACCOUNT_SID` | no | yes | **yes, if `TWILIO_OUTBOUND_MODE=real`** |
| `TWILIO_API_KEY_SID` | no | yes | **yes, if `TWILIO_OUTBOUND_MODE=real`** |
| `TWILIO_API_KEY_SECRET` | no | yes | **yes, if `TWILIO_OUTBOUND_MODE=real`** |
| `TWILIO_FROM_NUMBER` | no | yes | **yes, if `TWILIO_OUTBOUND_MODE=real`** |
| `TWILIO_AUTH_TOKEN` | yes* | no | if validation is enabled |
| `TWILIO_WEBHOOK_URL` | yes* | no | if validation is enabled |
| `VALIDATE_TWILIO_SIGNATURE` | yes | no | no (default: false) |

\* Used by the webhook's signature-validation dependency.

> In `TWILIO_OUTBOUND_MODE=real`, the Worker fails fast if `TWILIO_ACCOUNT_SID`,
> `TWILIO_API_KEY_SID`, `TWILIO_API_KEY_SECRET`, or `TWILIO_FROM_NUMBER` are
> empty. In `mock`, the asynchronous flow keeps working, but outbound sending
> is only simulated.

## 8. Debounce and media

Phase 3 debounce rules:

- **Text**: fast messages from the same phone+agent are grouped (concatenated) within the `MESSAGE_BUFFER_SECONDS` window (default: 2s)
- **Media**: enters immediately (no debounce). Before inserting media, pending text from the same phone+agent is "flushed" (processed immediately)
- **Ordering**: the worker processes by `created_at ASC`, so flushed text goes out before the media
- **Concurrency**: `pg_advisory_xact_lock(hash(phone+agent))` serializes operations for the same sender/agent, preventing race conditions between concurrent webhooks

Example flow:
```
T=0.0s  Text "Hi"            → enqueued, process_after=T+2s
T=0.5s  Text "Check this out" → debounce: "Hi\nCheck this out", process_after=T+2.5s
T=1.0s  Image (photo.jpg)    → flushes text (process_after=NOW), inserts media (NOW)
T=1.1s  Worker picks up text  → processes "Hi\nCheck this out"
T=1.2s  Worker picks up image → processes photo.jpg
```

### Media download

The worker authenticates Twilio media downloads with the API Key (`TWILIO_API_KEY_SID` + `TWILIO_API_KEY_SECRET`). Without authentication, the download returns 401 Unauthorized.

## 9. Known limitations

### NumMedia > 1

If Twilio sends a webhook with `NumMedia > 1` (multiple media files in the same webhook), only the first one (`MediaUrl0`, `MediaContentType0`) is processed. The rest are ignored.

This is a deliberate tradeoff for this phase — the focus is on clarity of the single-media flow. Multi-media support can be added in a future phase.

### Typing indicator

`TwilioClient.send_typing()` uses Twilio's **Public Beta** endpoint (released Oct/2025):

```
POST https://messaging.twilio.com/v2/Indicators/Typing.json
```

Parameters: `messageId` (inbound message SID) + `channel=whatsapp`.

Effects on the user's WhatsApp:
- Message marked as read (blue checkmarks)
- "typing..." indicator shown for up to 25 seconds

Typing is **best-effort**: called before `graph.ainvoke()`, a failure doesn't interrupt processing. Auth uses the same API Key credentials as sending messages.

> Public Beta: the endpoint may change before GA. Not covered by Twilio's SLA.

### WhatsApp sandbox

- Expires after 72h (requires periodic reactivation)
- Only previously registered numbers receive messages
- Stricter rate limits than production

## 10. Troubleshooting

### Message doesn't arrive on WhatsApp

1. Check Twilio credentials in `.env`
2. Confirm the sandbox is active (resend "join <code>")
3. Check the worker logs: `make logs | grep twilio`
4. Confirm `TWILIO_ACCOUNT_SID`, `TWILIO_API_KEY_SID`, `TWILIO_API_KEY_SECRET`, and `TWILIO_FROM_NUMBER` are filled in

### 403 on the webhook

- `VALIDATE_TWILIO_SIGNATURE=true` but `TWILIO_AUTH_TOKEN` empty → configure the token
- `TWILIO_WEBHOOK_URL` doesn't match cloudflared's actual URL → update it after restarting the tunnel

### cloudflared disconnects

Cloudflared's ephemeral tunnel can drop. Restart and update:
1. `cloudflared tunnel --url http://localhost:8000`
2. Copy the new URL into `TWILIO_WEBHOOK_URL` in `.env`
3. Update the webhook in the Twilio Console
4. Restart the API

### Worker doesn't start (fail-fast)

The worker fails fast if outbound credentials are missing. Check:
```bash
grep -E '^TWILIO_(ACCOUNT_SID|API_KEY_SID|API_KEY_SECRET|FROM_NUMBER)' .env
```

### Inbound identity

The webhook uses `From` (format `whatsapp:+55...`) as the primary identity, falling back to `WaId` (normalized to `+E.164`). If phone_number arrives incorrect, check the Twilio payload in the logs.
