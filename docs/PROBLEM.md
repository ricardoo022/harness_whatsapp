# Problem: filling cancelled appointment slots via WhatsApp negotiation

## The user

Solo service providers without a receptionist: personal trainers, therapists, tutors, freelance hairdressers/aestheticians. One person, one calendar, no front desk to absorb a cancellation.

## The pain, quantified

- Personal trainer no-show rates run **18–22%**; intro/free sessions as high as 25–35%.
- A typical solo practitioner loses an estimated **$80,000–$200,000/year** in uncaptured revenue to no-shows — roughly **$200–375 per no-show**.
- Reminders alone cut no-shows 38–50%; reminders + easy rebooking get to 60–70% — but that upside only shows up if the freed slot actually gets refilled.

Sources: [Etisia — No-Show Statistics 2026](https://www.etisia.com/no-show-statistics), [NoShowCalc](https://noshowcalc.com/), [Orva](https://www.getorva.com/blog/the-true-cost-of-patient-no-shows-how-much-revenue-is-your-pt-clinic-actually-losing), [Kemtai](https://kemtai.com/blog/how-much-revenue-are-you-losing-to-patient-no-shows/)

## What already exists, and where it stops

**WhatsApp booking/reminders (PT market)**: BUK, Avec, AgendaIA — automated confirmations and reminders, real product-market fit in Portugal. None of them do waitlist backfill.

**Waitlist backfill (global, not WhatsApp-native)**: Square, Acuity, FullyBooked, Appointify, NexHealth, Mindbody. All work the same way — cancellation happens, a text blasts out to the waitlist, first reply confirms the exact freed slot. No negotiation: if that slot doesn't work for anyone as-is, it stays empty.

**The gap**: nothing found combines WhatsApp-native + solo-practitioner-focused + actual negotiation (client can say "not 5pm, but 6pm works" and get a real answer, not silence).

Sources: [Square](https://squareup.com/au/en/appointments/features/waitlist-software), [FullyBooked](https://app.fullybookedcalendar.com/), [Acuity](https://acuityscheduling.com/learn/fill-slots-with-waitlist-software), [Appointify](https://www.appointify.com/blog/how-to-fill-last-minute-cancellations.html), [BUK](https://pmemagazine.sapo.pt/ferramenta-acessivel-pratica-e-util-para-quem-gere-um-salao-uma-barbearia-ou-qualquer-negocio-com-atendimento-buk/), [Avec](https://negocios.avec.app/), [AgendaIA](https://www.agendaiabr.com/)

## Technical constraint that shapes the whole design: WhatsApp's 24-hour rule

This is the part that isn't optional and directly determines the architecture:

- A business can send **free-form messages** to a customer only inside the **24-hour window** that opens when the customer messages first (or replies).
- To **start** a conversation — which is exactly what happens when the agent proactively tells a waitlisted client "a slot opened up" — WhatsApp requires a pre-approved **Message Template**, not free text. Templates are reviewed by Meta before use.
- Since July 2025, Meta bills **per delivered template message**, not per conversation window as before. Free-form replies inside an open service window are unlimited and free.

**Consequence for the agent design**: the negotiation agent cannot originate the first "a slot opened up" message as free-form LLM output — that has to be a pre-approved template with variable slots (provider name, time, service). Only once the client replies does the 24-hour window open, and *that's* when the LangGraph agent's free-form negotiation (check alternative times, confirm, etc.) actually runs. Practically: outreach is a templated trigger, negotiation is the agent. Also means the "propose alternative time to the client" message mid-negotiation is fine as free text (still inside the window they just opened), but if the client goes silent past 24h and we want to re-offer, that's a new template send.

Sources: [Enchant — 24 Hour Rule](https://www.enchant.com/whatsapp-business-platform-24-hour-rule), [Meta — WhatsApp Business Messaging Policy](https://business.whatsapp.com/policy), [Blueticks — Pricing 2026](https://blueticks.co/blog/whatsapp-business-api-pricing-2026)

## Data protection (RGPD) — not researched in depth, flagging what matters

Storing client phone numbers, appointment history and waitlist position is personal data under RGPD (Portugal is EU). The general small-business-compliant pattern: collect only what's needed for booking (phone, name, appointment time), tell the client at signup what it's used for, keep it only as long as the client relationship is active, and don't bolt on secondary uses (e.g. marketing) without separate consent. This needs a real legal read before handling real client data — the above is directional, not compliance advice.

Sources: [Sage — Guia prático RGPD](https://www.sage.com/pt-pt/-/media/files/sagedotcom/portugal/documents/pdf/guiapratico_gdpr.pdf), [Doutor Finanças — RGPD para empresas](https://www.doutorfinancas.pt/empresas/rgpd-que-cuidados-tem-as-empresas-de-ter-ao-tratar-dados-pessoais/)

## How this narrows the MVP

1. **Phase 1 (current)** — agent + tools + in-memory calendar, no real WhatsApp yet. Proves the negotiation logic works.
2. **Phase 2** — Postgres as the real calendar/waitlist/queue.
3. **Phase 3** — real WhatsApp integration, which now has a concrete extra requirement: get a Message Template approved for the "slot opened" outreach before anything else works end-to-end. This is worth doing early since template approval isn't instant.
4. **Phase 4** — minimal provider-facing view of the waitlist and negotiation outcomes.

## Open questions

- Multiple candidates in parallel vs. strictly sequential outreach — sequential avoids double-booking races but is slower to fill a slot; needs a real decision once Phase 2/3 are in scope.
- What happens if the client who accepted needs to cancel the *new* slot too — same negotiation loop again, or manual?
- Template copy needs to be written and submitted for Meta approval — not a code problem, but a real blocker for Phase 3.
