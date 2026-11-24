# Paaludar

Bulk orders for SHG federations: split fairly, tracked by phone, paid openly.
Tech4Bharat GAVS Hackathon, problem 8.1, Agentic AI track. Prototype due 13 Dec 2026.

## Run

```
docker compose up -d                      # Postgres on 127.0.0.1:5442
cp .env.example .env
uv sync
uv run python -m paaludar.seed            # SIMULATED: 1 federation, 4 SHGs, 40 members
uv run uvicorn paaludar.api.main:app --reload
uv run pytest                             # needs database paaludar_test (see below)
```

Create the test database once: `docker compose exec db psql -U paaludar -c "CREATE DATABASE paaludar_test"`.
API docs at http://127.0.0.1:8000/docs.

## Layout

```
src/paaludar/
  core/        pure functions, no I/O, no models. All numbers come from here.
    money.py       integer paise, basis points, exact splits, Indian number format
    costing.py     cost per piece, floor price, below-cost warning
    capacity.py    measured capacity, rate and reliability updates
    allocation.py  order -> groups -> members, reserve, new-group floor, rebalance
    payout.py      payout plan, group vote
    ledger.py      hash-chained event entries
    guard.py       rejects model-written text whose numbers differ from the source
  models.py    tables (paise and bp as integers)
  services.py  workflow: each change writes an event; approvals carry the actor
  api/main.py  FastAPI routes
  seed.py      simulated demo data
```

## Rules the code enforces

- No number from a language model. Agents call `core/` and every outgoing message passes `guard.check`.
- Group split needs federation approval; member split only by the group's leader; each member accepts her own number. Offers to cover someone's shortfall stay `proposed` until the receiver accepts.
- `events` is append-only through a Postgres trigger, and `GET /ledger/verify` re-checks the hash chain.

## Status

Done (week 1 core): order intake (JSON), costing, group split, approval, member split, accept/ask-for-fewer with rebalancing, event log.

Next:
- Intake agent (Lyzr): purchase order photo or voice note to `OrderIn`, leader confirms each field
- IVR: telephony provider, Kannada/Hindi ASR+TTS (Bhashini vs Sarvam), acceptance call
- Week 2: 7 pm check-ins, reallocation from reserve, photo quality check against the sample
- Week 3: payout statement call with PIN, phone vote, UPI test payout, delivery record
- Leader/federation dashboard
