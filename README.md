# Dellivery NDR rescue agent

An AI agent that chats with customers after a failed cash-on-delivery attempt, fixes the problem
(new slot, corrected address, switch to prepaid) and writes the outcome back to the Dellivery TMS.

It handles all 5 failure reasons in English, Hinglish, Hindi and Tamil, with an ops console where the
desk can take over any chat.

**Live app:** https://dellivery-ndr-agent-d9y3.onrender.com (free plan: the first visit after a quiet spell takes about a minute)

- [ARCHITECTURE.md](ARCHITECTURE.md): how it is built, and why
- [docs/discovery.md](docs/discovery.md): users, metrics, scope and risks

## Screens

- **`/ops`: NDR desk console.** Live list (refreshes every 5 s) with search and filters (state, reason,
  language, live/test traffic). Rows that need a person have a yellow edge. Selecting one opens its
  waybill: shipment details, outcome, the conversation and the merged TMS timeline. The desk can
  **take over** (the bot goes silent), write to the customer, **hand back** to the bot, retry a failed
  TMS write, or close it. The top bar shows the pilot figures: contacted, replied, rescued, returned,
  needing the desk, median first contact and time to resolve against target, and cost per rescue.
  "New test NDR" creates a failed delivery in the sandbox and opens its customer chat.
- **`/chat/{conversation_id}`: the customer's WhatsApp-style chat**, phone-sized, in their language.
  It polls every 3 s, so reminders and desk replies appear without a refresh.

Set `OPS_PASSWORD` on any deployed instance: the console and its APIs then need sign-in (any
username; it is recorded as the desk agent's name). The customer chat and the eval hooks do not.

Metric definitions live in `app/metrics.py`. "Rescued" means re-attempt, address or prepaid written
to the TMS; an RTO is resolved but not rescued. Cost per rescue = (LLM cost + messaging cost) /
rescued, where messaging cost is an assumption (`MSG_COST_INR_PER_CONVERSATION`, default ₹0.35)
until a real WhatsApp rate is known.

## Test logins

| Screen | How to sign in |
|---|---|
| Ops console `/ops` on the [live app](https://dellivery-ndr-agent-d9y3.onrender.com/ops) | Username `demo` (any name works), password `alice123`. Demo only: the site holds sandbox test data, no real customers |
| Ops console `/ops` on your computer | The password you set in `OPS_PASSWORD`. Leave it empty for no sign-in |
| Customer chat `/chat/{id}` | No login; the conversation link is the access |
| Eval hooks `/api/eval/...` | No login; send your own TMS sandbox key as `tms_api_key` |

## Feature status

| Item | Status |
|---|---|
| M1 Discovery note | Done: [docs/discovery.md](docs/discovery.md) |
| M2 TMS client: retries, rate limit, paging, idempotency | Done |
| M3 Conversation agent, 4 languages, one reminder | Done |
| M4 Write-back and per-shipment timeline | Done. After an address fix the bot also offers to book a new day |
| M5 Ops console: filters, takeover, metrics | Done |
| M6 PII masking, no refund promises, STOP | Done |
| G1 Eval harness and cost per rescue | Done (messaging cost is an assumption) |
| G2 Per-brand rules | Done, with two example brands |
| Bonus: pincode serviceability, Hindi and Tamil script replies | Done; wording not yet checked by a native speaker |
| Bonus: outbound voice call | Not built |
| Real WhatsApp sending | Not built (web chat instead) |

## AI usage log

| Where | How AI was used |
|---|---|
| Building | Claude Code (Anthropic's coding assistant) wrote much of the code, tests and documents, directed by me. It also ran the tests and checked the console in a browser |
| In the product | DeepSeek labels a masked customer message only when the rules cannot read it. It never writes to the customer |

## API

| Endpoint | What it does |
|---|---|
| `POST /api/eval/conversations` `{"awb","tms_api_key"}` | Graders' hook: start the chat for that NDR (only with `ENABLE_EVAL_HOOKS=1`) |
| `POST /api/eval/conversations/{id}/messages` `{"text"}` | Graders' hook: one customer message in, the agent's replies out, after any TMS write |
| `GET /api/conversations` | All conversations (phone masked) |
| `GET /api/conversations/{id}` | One conversation with messages and events |
| `GET /api/shipments/{awb}/timeline` | Every event for a shipment: ours merged with the TMS timeline |
| `POST /api/conversations/{id}/retry-write` | Desk: retry a write that failed while the TMS was down (same key, so never doubled) |
| `POST /api/conversations/{id}/takeover` / `handback` / `desk-message` / `close` | Desk actions (a desk message also takes over; refused for opted-out customers) |
| `GET /api/metrics?source=live` | Pilot metrics |
| `POST /api/demo/ndr` | Create a sandbox NDR and start its chat (demos) |
| `GET/POST /api/chat/{id}` | The customer chat's API: messages only, no internal events |
| `POST /api/webhooks/tms` | TMS `ndr.created` webhook (the poller still runs, because the webhook drops events) |

## Settings (environment variables)

| Variable | Default | Meaning |
|---|---|---|
| `TMS_API_KEY`, `DEEPSEEK_API_KEY` | | Keys (in `.env`, never committed) |
| `ENABLE_EVAL_HOOKS` | `0` | Mount the graders' `/api/eval/...` routes |
| `DB_PATH` | `data/app.db` | SQLite file |
| `POLLER_ENABLED` | `0` | Poll the TMS NDR feed and start chats for new failures |
| `POLL_INTERVAL_SECONDS` | `60` | How often to poll |
| `POLL_MAX_AGE_MINUTES` | `120` | Only failures this recent get a chat |
| `POLL_MAX_NEW_PER_CYCLE` | `10` | Cap on new chats per poll |
| `REMINDER_AFTER_MINUTES` / `HANDOFF_AFTER_MINUTES` | `30` / `60` | No reply: one reminder, then the desk |
| `DATABASE_URL` | | Optional Postgres (Supabase Session pooler). Empty or unreachable at startup: SQLite |
| `OPS_PASSWORD` | | Password for the ops console (any username). Always set it on a deployed instance |
| `WEBHOOK_SECRET` | | If set, the TMS webhook must be called as `/api/webhooks/tms?token=<secret>` |
| `TMS_CALL_BUDGET_SECONDS` | `30` | Longest one TMS call may keep retrying before giving up |
| `BRANDS_CONFIG` | `config/brands.json` | Per-brand rules (see below) |

Opt-out scope: live chats block the phone number; chats started through the eval hooks block the
shipment, because every sandbox test NDR shares one phone number. The TMS opt-out is called either way.

## Per-brand rules (`config/brands.json`)

Each brand can change three things; a brand that isn't listed gets `default` (everything allowed).

| Key | Values | Effect |
|---|---|---|
| `allowed_actions` | `reattempt`, `address`, `prepaid`, `rto` | No `prepaid`: the COD opening offers only a new time, and a request to pay online is politely refused with a re-attempt offered. No `rto`: a return request goes to the desk instead of the TMS. |
| `languages` | `en`, `hinglish`, `hi`, `ta` | The bot replies only in these; the first one is the fallback |
| `tone` | `friendly`, `formal` | Formal uses a more respectful greeting ("Dear Asha", "Asha ji") |

The file ships with two example brands (`Demo Furniture`, `Demo Beauty`). Real pilot brands go in
once each brand has signed off its rules. A broken file falls back to the defaults, so the bot keeps running.

## Conversation agent (`app/agent/`)

| File | What it does |
|---|---|
| `nlu.py` | Rules that read English, Hinglish, Hindi and Tamil: intent, day, slot, address, pincode, yes/no, language |
| `agent.py` | The conversation engine: safety checks, collect details, confirm back, write to the TMS |
| `templates.py` | Every message the bot can send, hand-written in all 4 languages |
| `dates.py` | Re-attempt rules: today to 3 days ahead (IST), no Sundays, slots that have not passed |
| `llm.py` | DeepSeek fallback: only labels messages the rules could not read |
| `app/safety/pii.py` | Masks phone, email, pincode, numbers and names before anything reaches the LLM |

Design choices:
- **Rules first, LLM second.** Rules are free, instant and testable. The LLM only labels a message the
  rules could not read (0 of the 300 samples needed it).
- **The LLM never writes customer-facing text.** Every reply is a fixed template, so the bot cannot
  promise a refund, discount or free delivery.
- **Addresses never go to the LLM**, and everything that does is masked first.
- **Lost replies are checked, not guessed.** If a write runs out of retries, the agent reads the shipment
  back. If the change is there, the customer is told it is done; if not, the desk takes over.
- **Confirm before writing.** Every outcome is read back to the customer; only a "yes" writes to the TMS.

```bash
python -m scripts.eval_samples         # replay the 300 sample conversations, score vs gold
python -m scripts.eval_samples data/variants.jsonl   # 220 reworded variants (made by scripts/gen_variants.py)
python -m scripts.live_agent_check     # chat end to end against the TMS sandbox
ENABLE_EVAL_HOOKS=1 uvicorn app.main:app --port 8000   # then, in another terminal:
python -m scripts.e2e_http_check http://localhost:8000  # play customers through the eval hooks, check the TMS
```

## Run locally

```bash
pip install -r requirements.txt
cp .env.example .env        # then fill in the keys
uvicorn app.main:app --reload
```

- `GET /health`: app is up.
- `GET /health/tms`: the TMS key and network work.

## Deploy (Render)

`render.yaml` is a Render Blueprint: Dashboard → **New** → **Blueprint** → pick this repo, then type in
the three secrets it asks for (`TMS_API_KEY`, `DEEPSEEK_API_KEY`, `OPS_PASSWORD`). `WEBHOOK_SECRET` is generated for you. It runs one uvicorn
worker (conversation locks and the TMS rate limiter live in one process) with the eval hooks on.
On the free plan the SQLite file resets on every restart and the service sleeps after 15 idle minutes;
for the pilot, use a paid plan with a persistent disk mounted at `data/`.

## Tests

```bash
python -m pytest -q          # offline, against a fake TMS that fails on purpose
python -m ruff check .       # lint (rules in pyproject.toml)
python -m scripts.smoke_tms  # live, against the TMS sandbox (about 80 seconds)
```

## TMS client (`app/tms/`)

| Need | How it is handled |
|---|---|
| 30 requests/min per key | Sliding-window limiter shared by every client using the same key; a 429 pauses that key for `Retry-After` |
| Random 500s, timeouts | Up to 6 attempts with exponential backoff and jitter; 4xx errors are not retried |
| Pagination | `iter_ndrs()` follows `next_page` until it is null |
| No double reschedules | Every write sends an `Idempotency-Key` built from shipment + NDR id + action + fields, never random. A retry, a lost response or a server restart re-sends the same key, and the TMS drops the duplicate. A write without a key is refused by the client. |
| No PII in logs | Only method, path, status and attempt number are logged, never bodies |

Found while probing the sandbox: the same key twice gives one booking, but a *new* key with the
same body gives a second booking. That is why keys must be derived from the action, not random.
