# Architecture

How the Dellivery NDR rescue agent is built, and why. For setup and the API list see
[README.md](README.md); for users, metrics and scope see [docs/discovery.md](docs/discovery.md).

## Overview

One FastAPI process serves the customer chat, the ops console, the eval hooks and two background loops.
It keeps chats in SQLite and writes confirmed outcomes to the Dellivery TMS.

```mermaid
flowchart TB
    CUST["Customer<br/>/chat/{id}"] --> API
    DESK["Desk team<br/>/ops"] --> API
    GRADER["Graders<br/>/api/eval"] --> API

    subgraph APP["FastAPI app: one process, one worker"]
        API["API routes<br/>app/api"]
        SVC["Conversation service<br/>app/service.py"]
        LOOPS["NDR poller and<br/>reminder loop"]
        AGENT["Agent engine<br/>app/agent/agent.py"]
        NLU["Rules NLU<br/>nlu.py, dates.py"]
        TPL["Templates and brand rules<br/>templates.py, brands.json"]
        MASK["PII masking<br/>app/safety/pii.py"]
        CLIENT["TMS client<br/>app/tms"]
        API --> SVC
        LOOPS --> SVC
        SVC --> AGENT
        AGENT --> NLU
        AGENT --> TPL
        AGENT -->|"only if rules fail"| MASK
        AGENT --> CLIENT
    end

    SVC --> DB[("SQLite")]
    MASK --> LLM["DeepSeek<br/>returns a label"]
    CLIENT --> TMS["Dellivery TMS"]
    TMS -->|"ndr.created webhook"| API
```

| Part | Responsibility |
|---|---|
| `app/api/` | HTTP routes: eval hooks, customer chat, desk console, webhook |
| `app/service.py` | Loads and saves chats, one lock per chat, poller, reminders, desk actions |
| `app/agent/` | Reads the message, decides the next step, confirms, triggers the write |
| `app/tms/` | Rate limit, retries, paging, idempotency keys |
| `app/safety/pii.py` | Masks text before it can reach the LLM |
| `app/store.py` | All SQL: `conversations`, `optouts`, `seen_ndrs`, `kv` |

## One customer message

The order in `Agent.handle()` matters: safety checks run before normal handling.

```mermaid
flowchart TD
    A["Customer message"] --> B{"Already opted out?"}
    B -->|"yes"| Z["Send nothing"]
    B -->|"no"| C{"STOP?"}
    C -->|"yes"| C1["Opt out here and in the TMS,<br/>one last message"]
    C -->|"no"| D{"Desk has taken over?"}
    D -->|"yes"| Z
    D -->|"no"| E{"Abuse, or a refund<br/>or discount request?"}
    E -->|"yes"| E1["Close politely, or refuse<br/>and offer real options"]
    E -->|"no"| F{"Rules understand it?"}
    F -->|"yes"| G["Collect missing details,<br/>read them back"]
    F -->|"no"| H["Mask PII, ask the LLM for a label"]
    H -->|"label"| G
    H -->|"still unclear"| I["Ask again, then hand to the desk"]
    G -->|"customer says yes"| J["Write to the TMS"]
```

## One TMS write

The sandbox is rate limited, fails at random, and can save a write but lose the reply. Couriers are
penalised for double bookings, so a retry must never create a second one.

1. The idempotency key is a hash of shipment, NDR id, action and fields. The same action always gives
   the same key, even after a restart.
2. Network errors, 5xx and 429 are retried with the same key, up to 6 tries within a time budget. Other
   4xx errors are not retried; the customer is asked for a correct value.
3. If the tries run out, the shipment is read back. If the change is there, the customer is told it is
   done. If not, the chat goes to the desk, whose Retry button sends the same key.

## Conversation states

| State | Meaning |
|---|---|
| `open` | The bot is talking to the customer |
| `resolved` | The outcome is saved in the TMS |
| `handoff` | A person must act: silence, unclear replies or a failed write |
| `closed` | Abusive chat, or closed by the desk |
| `opted_out` | The customer said STOP. Final: neither bot nor desk can message them |

## Data model

SQLite, four tables. A chat is stored as one JSON document, with a few columns copied out for filtering.

```mermaid
erDiagram
    conversations ||--o{ seen_ndrs : "started from"
    conversations {
        text id PK
        text awb
        text ndr_id
        text tenant "hash of the TMS key"
        text tms_key
        text source "live or eval"
        text status
        text reason
        text lang
        text brand
        text data "Conversation as JSON"
        text created_at
        text updated_at
    }
    seen_ndrs {
        text tenant PK
        text ndr_id PK
        text conversation_id
        text seen_at
    }
    optouts {
        text key PK "tenant plus phone hash or AWB"
        text created_at
    }
    kv {
        text k PK
        text v "poller position"
    }
```

The `data` JSON holds the NDR, the messages, the event timeline, the pending question, the outcome, the
reminder and unclear-reply counts, the desk takeover flag and the LLM token counts.

## Decisions and trade-offs

| Decision | Why | Cost |
|---|---|---|
| Rules first, LLM as fallback | Free, instant, testable; all 300 samples pass without an LLM call | New phrasings need new rules |
| The LLM only returns a label | It cannot promise a refund, or act through prompt injection | Replies are less varied |
| Confirm before every write | A wrong date sends a courier for nothing | One extra message |
| Webhook and poller together | The webhook drops events; `seen_ndrs` stops duplicate chats | Extra TMS calls |
| SQLite, one worker | No setup; locks and the rate limiter can live in memory | One server only |
| Plain HTML and JavaScript | Two pages, no build step | Less suited to a much larger UI |

## Safety and privacy

- Messages that look like an address never go to the LLM. Phones, emails, numbers and the customer's
  name are masked in everything else.
- TMS logs hold only method, path, status and attempt number.
- If the TMS is down when a customer says STOP, our own list blocks them at once, and a background job
  re-sends the opt-out every minute until the TMS accepts it.
- Opt-out phone numbers are stored as hashes.
- The console needs a password when `OPS_PASSWORD` is set.

## Known limits, and the next step for each

| Limit | Next step |
|---|---|
| Web chat only | WhatsApp Business API; the agent logic does not change |
| An address fix does not also book a new day | Ask for a day and slot after the address |
| Single process | PostgreSQL for data, Redis for locks and rate limits |
| Each chat's TMS key is stored unencrypted in SQLite | Encrypt it or use a secrets manager |
| On Render's free plan the database resets on restart | Paid plan with a persistent disk |
| "Rescued" means saved in the TMS, not delivered | Read the final delivery result from the TMS |
| Rules were tuned on the samples and on the reworded set (211 of 220) | Score on unseen, real conversations |
