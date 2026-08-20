# Agent design: waitlist_negotiator

Companion to `PROBLEM.md` (the why) and `ADDING_AGENTS.md` (the how-to-scaffold-any-agent).
This doc is the design for the specific agent this product needs. Built at
`src/whatsapp_langchain/agents/catalog/waitlist_negotiator/`.

> Ported into this repo from the standalone `waitlist-negotiator` project, to reuse the
> API/Worker/Postgres/Docker infra already built here instead of rebuilding it from scratch.
> Unlike the "Scope of this pass" note below (written in the original repo, where
> `rhawk_assistant` was the template's example agent), `rhawk_assistant` was removed here and
> `waitlist_negotiator` is now the only catalog agent — everything else in this doc still applies.

## Scope of this pass

Build `src/whatsapp_langchain/agents/catalog/waitlist_negotiator/`, following the standard
agent-per-directory shape (`agent.py`, `graph.py`, `prompts.py`), plus one new piece: a calendar
backend the tools call into. `rhawk_assistant` stays as-is alongside it.

Out of scope for this pass (later phases per `PROBLEM.md`): the outreach template send, the
Worker/queue, Postgres, multi-candidate waitlist orchestration. This agent handles one thing: a
single client, in a single conversation, negotiating a new hour for their appointment. No fanning
out to other waitlisted candidates, no picking who gets contacted next — that's later-phase
orchestration sitting on top of this agent, not something this agent does itself.

## Tools

Three tools, confirmed:

1. **`get_current_booking`** — looks up *this* client's active upcoming booking in Cal.com (by
   their email) and returns service and date/time. Gives the model its anchor for the
   conversation ("you're booked for X at [time], let's find a new one since you can't make it").
2. **`check_availability(date=None)`** — queries Cal.com for open slots, optionally filtered to a
   date the client proposes. This is the actual negotiation lever ("not 5pm, what about 6?").
3. **`book(date, time, email)`** — cancels the client's current booking in Cal.com and creates the
   new one, as a single action. There's no separate cancel tool — cancelling only makes sense in
   service of booking the replacement, so `book` does both.

Client identifier is **email, not phone**: Cal.com's booking form only collects name, email, and
notes (no phone field by default), confirmed by checking the real booking page. Email is also the
one Cal.com's `GET /v2/bookings` can filter on server-side (`attendeeEmail`), so this ended up
simpler than the original phone-based design, not just a workaround.

No fourth "decline" tool — confirmed out of scope. If no slot works, the agent just says so in
free text; there's no orchestration downstream yet to hand off to.

## Calendar backend: Cal.com

Decision: back `check_availability` and `book` with the real Cal.com API, not an in-memory fixture.
Reasoning discussed: Cal.com is purpose-built for "check availability, then book" (unlike Google
Calendar, which is a general-purpose calendar you'd have to layer scheduling semantics on top of),
and auth is a single API key — no OAuth consent screen, no Google Cloud project. Open-source /
self-hostable if we ever want to drop the third-party dependency.

Shape:

- `calcom_client.py` in the agent directory wraps the Cal.com API calls. Tools call this module;
  it's the only thing that knows about Cal.com's HTTP shape. This isolates the integration so
  swapping backends later doesn't touch the tools/agent.
- `httpx` added to `pyproject.toml` as a direct dependency.
- Env vars (added to `.env.example`): `CALCOM_API_KEY`, `CALCOM_BASE_URL` (default
  `https://api.cal.com/v2`), `CALCOM_EVENT_TYPE_ID`, `CALCOM_TIMEZONE` (default `Europe/Lisbon`).
  Phase 1 = one provider, one event type, hardcoded.

Endpoints used (verified against Cal.com's live v2 docs):

- `GET /v2/bookings?status=upcoming&eventTypeId=...&attendeeEmail=...` — finds the client's active
  booking, filtered server-side by email. `cal-api-version: 2026-05-01`.
- `GET /v2/slots?eventTypeId=...&start=...&end=...&timeZone=...` — open slots.
  `cal-api-version: 2024-09-04`.
- `POST /v2/bookings/{uid}/cancel` — cancels the current booking. `cal-api-version: 2026-02-25`.
- `POST /v2/bookings` — creates the new booking, reusing the attendee's name from the booking just
  cancelled. `cal-api-version: 2026-02-25`.

## How "which client" is resolved

No fixtures, no scenarios — Cal.com is the single source of truth. `get_current_booking` and
`book` both take the client's email (asked for in-conversation if not already known) and look up
their booking directly in Cal.com. Nothing per-thread needs to be hardcoded or seeded; the real
calendar already has the answer.

## Prompt

`prompts.py` — Portuguese system prompt (product's target users), per `CLAUDE.md` convention.
Covers: negotiation tone (helpful but not pushy), always calling `get_current_booking` first to
anchor the conversation, using `check_availability` before proposing any alternative rather than
guessing, only calling `book` after explicit client confirmation (since it cancels the existing
booking as part of the same action), and ending clearly once booked or once no slot works.

## Registration

Add `waitlist_negotiator` entry to `langgraph.json` pointing at
`./src/whatsapp_langchain/agents/catalog/waitlist_negotiator/graph.py:graph`, following the exact
pattern `rhawk_assistant` already uses.

## Future: will the agent ever stop asking for the identifier?

Originally this section assumed the client identifier would be phone, and that Phase 3's real
WhatsApp integration would make asking for it unnecessary — every inbound WhatsApp message already
carries the sender's phone number (`ARCHITECTURE.md` plans the thread id as `{phone}:{agent_id}`),
so the Worker could inject it as context instead of the model asking.

That argument doesn't carry over cleanly now that the identifier is **email**, not phone — WhatsApp
gives the Worker a phone number automatically, but Cal.com bookings are keyed by email, and there's
no built-in mapping from one to the other. So even with full WhatsApp integration, "ask the client
for their e-mail" doesn't automatically disappear the way "ask for phone" would have. A few real
options, not decided yet:

- **Add a phone field to the Cal.com event type's booking form** (Advanced → Booking questions).
  If real clients' bookings end up with phone captured too, `find_current_booking` could go back to
  looking up by phone, and phone *would* arrive for free via the WhatsApp thread as originally
  planned. Simplest fix, but depends on the provider actually adding that field.
- **Remember the mapping after first use** — first time a client gives their email in a thread,
  persist phone→email (Phase 2's Postgres, once it exists) so future threads skip asking.
  Only closes the gap for repeat conversations, not first contact.
- **If outreach is provider-initiated** (the original waitlist-backfill trigger — "your slot with X
  was cancelled, want a new time?" — not yet built, see `PROBLEM.md`'s Phase 3), the system already
  knows exactly which Cal.com booking triggered the message before the thread starts, so it can
  inject the email directly. This only covers that specific flow, not a client messaging in cold.

Not implementing any of these now — flagging it so "the agent asks for email" isn't mistaken for a
permanent design decision, and so whoever revisits this doesn't have to re-derive why it's not as
simple as the phone-number version of this argument was.
