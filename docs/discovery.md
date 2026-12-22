# Discovery note: NDR rescue pilot

**For:** Ritu Malhotra (Last-Mile Ops), Fatima (NDR desk), Karan (TMS). **From:** the FDE, end of week 1.

## 1. The problem in one paragraph

About 18% of COD shipments fail on the first attempt. A 40-person desk calls customers from a
spreadsheet, reaches about 35%, and usually after the courier has marked the parcel for return. Each
return (RTO) costs the brand ₹150–200, and brands are leaving over it. The pilot replaces "call later
from a sheet" with "chat within 30 minutes, in the customer's language, and write the fix into the
TMS before the next run".

What the sandbox data says (2,000 NDR events, 10 brands, 10 cities):

| Failure reason | Share | What usually fixes it |
|---|---|---|
| Customer not reachable | 38% | A new day and slot |
| Address issue | 23% | House number, landmark, a valid pincode |
| Asked for later delivery | 14% | A day within the next 3 |
| Refused | 13% | Often a mistake or a family member's order; otherwise confirm the RTO |
| Cash not ready | 12% | Switch to prepaid (the TMS sends the link) |

All 2,000 are COD (median ₹899). **51% are already on their second attempt**, so for half the
queue this chat is the last chance before the return. Preferred language: Hindi 34%, English 23%,
Tamil 13%, unknown 31%. Customers reply in English, Hinglish (Roman script), Hindi and Tamil.

## 2. Users

| User | Needs |
|---|---|
| **Customer** | One clear message in their language, a quick fix, no spam, no false promises, STOP works |
| **Desk agent** (Fatima's team) | Every conversation on one screen, which ones need a person, and a way to jump in |
| **Ops head** (Ritu) | Rescued count, RTO trend, time to resolve, ₹ per rescued shipment |
| **TMS team** (Karan) | 30 req/min respected, 500s survived, no courier double-booked |
| **Brands, legal** | No refunds or discounts offered; no phones or addresses in third-party AI logs |

## 3. Today's process vs. the pilot

**Today:** TMS → spreadsheet → an agent phones (35% reached, often too late) → the result is typed
into the TMS by hand.
**Pilot:** NDR feed polled every minute (the webhook drops events) → chat within minutes, opening
with the reason-specific question → structured outcome, **read back and written only after "yes"**
→ idempotent TMS write → the console shows everything; unclear, abusive, silent or failed cases go
to a person.

## 4. Success metrics

| Metric | Baseline | 4-week target | How we measure it |
|---|---|---|---|
| RTO rate, pilot brands | 31% | **below 24%** | TMS final status, pilot brands vs. a holdout group |
| Re-attempt success | unknown | **above 70%** | Delivered on the re-attempt we booked (needs the TMS delivery result) |
| Median time to resolve | hours to days | **under 2 hours** | Failed attempt → TMS write, shown live in the console |
| First contact | after the courier's RTO mark | **within 30 min** | Failed attempt → our first message |
| Cost per rescued shipment | n/a | **under ₹10** | (LLM + messaging) / rescued, shown live |
| Safety | n/a | **0** double bookings, 0 messages after STOP, 0 promises | TMS timeline audit, opt-out log, template review |

Getting from 31% to 24% means saving about **1 in 4 shipments that would otherwise return**
(7 of 31). That is the bar the chat must clear in the holdout comparison.

**Week 1 of a real rollout:** first-contact time; reply rate by language and reason; outcome mix;
hand-off rate and why; a daily desk audit of 50 conversations ("did the bot write what the customer
meant?"); duplicate writes in the TMS timeline (must be 0); opt-out rate; and the delivery result of
every re-attempt we booked. A reply rate under ~40% in any language means the opening message needs
rework first.

## 5. Scope

**In (built):** all 5 reasons in 4 languages, replies in the customer's language and script; new slot
(today to 3 days, no Sundays), corrected address with landmark and pincode serviceability check,
prepaid switch, RTO when the customer insists, opt-out; one reminder, then the desk; polite close on
abuse; TMS client (rate limit, backoff, pagination, idempotent writes); web chat; ops console with
takeover, timeline and metrics; eval harness on the 300 samples.

**Out:** real WhatsApp sending (needs a business account and approved templates; the agent logic does
not change with the channel); refunds, discounts or free delivery (never); voice calls; courier
routing; geocoding beyond the pincode check; per-brand configuration.

## 6. Risks and how they are handled

| Risk | Mitigation |
|---|---|
| **Double-booked re-attempt** | Idempotency key derived from shipment + NDR + outcome, never random: retries, lost responses and restarts resend the same key (tested live: same key = 1 booking, new key = 2). One lock per conversation. |
| **Wrong reschedule** | Rules first; the LLM only labels what rules can't read. Every outcome is read back and written only on "yes". Daily desk audit. |
| **TMS slow or down** | Shared 30/min limiter, 6 attempts with backoff, then the desk gets the saved outcome and a one-click retry (same key). |
| **Privacy** | Address-like messages never reach the LLM; the rest is masked. No message text or phones in logs. Console behind sign-in, phones masked. |
| **False promises** | The LLM never writes customer text. Replies are fixed templates, checked by a test. |
| **Messaging after STOP** | TMS opt-out plus our own list, by **phone number** in production. Via the graders' test hooks, by **shipment**, because all sandbox test NDRs share one phone number. |
| **Translation quality** | Hindi and Tamil templates were written by the FDE and **need a native-speaker review** before launch. |

**Assumptions:** a slot today is offered only before 10:00 / 14:00 / 18:00 IST; messaging costs
₹0.35 per conversation; "rescued" = re-attempt, address or prepaid written (RTO is resolved, not rescued).

## 7. Open questions for Dellivery

1. The courier's real cut-off for a same-day re-attempt?
2. Can the TMS report each re-attempt's delivery result? "Re-attempt success" depends on it.
3. Which WhatsApp provider, at what rate?
4. Who owns hand-offs on the desk, and how fast must they respond?
