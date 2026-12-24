# Paaludar

Bulk orders for SHG federations: split fairly, tracked by phone, paid openly.
Tech4Bharat GAVS Hackathon, problem 8.1, Agentic AI track. Prototype round closes 16 Dec 2026.

## Run

```
docker compose up -d                      # Postgres on 127.0.0.1:5442
cp .env.example .env                      # PAALUDAR_DEMO=1 for the demo
uv sync
uv run python scripts/demo_setup.py       # SIMULATED: 1 federation, 5 SHGs (4 tailoring, 1 food), 48 members, an order, demo accounts
uv run uvicorn paaludar.api.main:app --port 8102
```

Build the dashboard once (`cd frontend && npm ci && npm run build`), then open http://127.0.0.1:8102/dashboard/ and sign in. `demo_setup.py --stage deciding` starts at the payout vote
instead (see "Paying members"). API docs at http://127.0.0.1:8102/docs while `API_DOCS` is on.

Tests: create the test database once, `docker compose exec db psql -U paaludar -c "CREATE DATABASE paaludar_test"`,
then `uv run pytest`.

## Sign-in and roles

Everyone on the dashboard signs in with a phone number and password. Members never do: they take part
through calls on their own phone, and anything that touches their money needs their PIN.

| Role | Sees | Does |
|---|---|---|
| Platform admin | everything | adds federations' first accounts; resets passwords |
| Office bearer | her federation | orders, the split across groups, quality sample, delivery, buyer payments, deductions, advances, release; adds and manages her federation's accounts |
| Group leader | the groups she leads | her group's split, counts, absences, handovers, photos, the payout and vote, her members' PINs and accounts |
| Viewer | her federation, read only | an auditor or a bank; checks the event log |

How it is enforced (`src/paaludar/api/access.py`):
- **One guard on every route.** Each route has a rule (its roles; public, or demo only). A route without a
  rule is refused, and a test fails if any route lacks one.
- **Scope.** An office bearer or viewer reaches only her own federation's orders, groups and members, and a
  leader only her own group. This is checked from the ids in the path, query and body.
- **Who acted comes from the session.** The event log names the signed-in person (an office bearer as
  `<federation>:office-bearer:u<id>`, a leader by her member id). A request cannot claim to be someone else.
- **Sessions.** A random token in an HttpOnly, SameSite=Strict cookie; only its hash is stored. Every change
  also needs the session's CSRF token in a header. Sessions end after `SESSION_HOURS` (12).
- **Passwords.** Salted PBKDF2-SHA256, 8 characters or more. After five wrong tries the account locks for
  15 minutes. A password set by someone else must be changed at the next sign-in.

**Demo mode (`PAALUDAR_DEMO=1`).** Adds one-click sign-in as each seeded account, the day picker, and the
on-screen call player. Whoever presses its keys answers as the member, so it is off by default and must stay
off for real members. Without it those routes do not exist.

Seeded accounts (simulated data only; password `paaludar-demo` for all):

| Phone | Account |
|---|---|
| 99000 00001 | Platform admin |
| 99000 00002 | Office bearer, Mandya CLF |
| 99000 00003 | Viewer (auditor), Mandya CLF |
| 90000 00001 | Leader of Sri Lakshmi SHG (SIM-SHG-01) |
| 90000 00011 | Leader of Chamundeshwari SHG (SIM-SHG-02) |
| 90000 00021 | Leader of Durga Mahila SHG (SIM-SHG-03, Hindi) |
| 90000 00031 | Leader of Navachethana SHG (SIM-SHG-04) |

**A real deployment.**
1. Create the schema with `uv run alembic upgrade head`. `init_db` is only for tests and the demo seed.
2. Create the first admin with `uv run python scripts/create_admin.py "Name" 98450 12345`.
3. Leave `PAALUDAR_DEMO` unset, set `COOKIE_SECURE=1` and `API_DOCS=0`, and serve it behind HTTPS.
4. Only `api/public.py` faces the internet; the dashboard and API do not.
   - It serves just Exotel's call stream and status callback.
   - The stream needs `EXOTEL_STREAM_TOKEN`; set it, because without it the stream is accepted unchecked.
   - The status callback acts only on a CallSid Exotel gave us. It is not signed yet: before a pilot,
     add a token to the callback URL or check Exotel's signature.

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
    progress.py    projected shortfall per member, proposed moves to members with room
    delivery.py    paid pieces per member from the buyer's receipt; rate and reliability updates
    schedule.py    when to call: the 8:30 am leader calls, the 7 pm round, retry spacing, the 9 pm cutoff (India time)
  ivr/
    dialog.py      call flows (check-in, accept, offer, statement, account, leader) as pure state machines
    numbers.py     numbers <-> spoken words in kn/hi/en; TTS gets words, ASR words are parsed back
    scripts.py     en/kn/hi prompts (kn and hi need native-speaker review)
    simulate.py    play a call in the terminal against the real database
  speech/      TTS/STT on Sarvam behind one interface, fixed prompt sentences cached (docs/speech-sarvam.md)
  models.py    tables (paise and bp as integers)
  services.py  week 1 workflow: each change writes an event; approvals carry the actor
  fulfilment.py receipt totals, reserve offers and member acceptance
  production.py week 2: check-ins, absences, moves, quality checks
  delivery.py  week 3: handover to the leader, buyer's receipt, closing a group's delivery
  payouts.py   week 3: group payout and each member's statement, from closed delivery numbers
  disbursements.py  week 3: releasing an approved payout to each member's UPI or bank account
  requests.py  a buyer's request from the public form: finding a federation, the call, terms, deposit, order
  briefing.py  the approved sample, each group's copy, and the leader's word that she has understood
  workload.py  what groups and members already owe on other orders
  intake.py    a purchase order (text, voice note or photo) read into draft order fields, each checked against the source
  quality.py   the photo check: a Lyzr vision agent lists how a piece differs from the sample; the leader decides
  buyer_update.py progress updates for the buyer: facts from the log, wording from a model, numbers by code
  alerts.py    what a leader hasn't been told yet about her members: absences, behind, not reached
  advances.py  an advance for material before the buyer pays, repaid from the payout's material line (D4, provisional)
  lyzr.py      Lyzr Agent Studio client (agents, chat, image upload); scripts/lyzr_agents.py creates the agents
  payers.py    who moves the money: the Payer interface and SimulatedPayer (no real money)
  calls.py     dialog <-> database; a telephony adapter only plays text and posts input
  scheduler.py the leaders' morning calls, the evening round and retries: queues, re-checks and places calls, settles outcomes
  dashboard.py what the leader and federation screens show, one read per screen (accounts masked)
  web/app/     the leader and federation screens, built from frontend/ (React; docs/frontend.md), not committed
  telephony/   Exotel dialling, AgentStream websocket bridge, audio endpointer (docs/telephony-exotel.md)
  api/public.py the only app exposed to the internet: Exotel stream and status callback
  api/main.py  FastAPI routes
  api/requests.py the public form, the buyer's private page and the federation's side of both
  api/intake.py order intake routes (local API only)
  seed.py      simulated demo data
```

## Business model

SHGs pay nothing; buyers pay a fee per fulfilled order. Unit economics, the money flow, a 3-year P&L
and the risks are in docs/business-model.md, with the sourced research in docs/business-model-research.md.

Startup plans:
- docs/go-to-market.md: buyers and federations, the pilot plan and what we measure
- docs/deployment.md: hosting in India, releases, monitoring, backups, the pre-pilot checklist
- docs/security.md: threats, what is built, known gaps, what to do in an incident
- docs/compliance.md: DPDP (with a consent call draft), RBI and GST money flow, company items
- docs/roadmap.md: 2027 by quarter

## Rules the code enforces

- No number from a language model. Agents call `core/` and every outgoing message passes `guard.check`.
- Group split needs federation approval; member split only by the group's leader; each member accepts her own number. Offers to cover someone's shortfall stay `proposed` until the receiver accepts.
- `events` is append-only through a Postgres trigger, and `GET /ledger/verify` re-checks the hash chain.

## Buyers' requests

The platform admin adds federations, lists the ones that agreed, and opens the public form (`/request`), all under
**Federations**. It is closed until then. A buyer has no account: their browser makes a private link, and only its
hash is stored. The office bearer phones the buyer, sends terms, and records the deposit once it is in the
federation's own account; that makes the order. Paaludar never holds the money. The buyer then approves a sample,
each group gets a copy, and a leader can split the work only after she confirms she has understood it.

Limits: 2 open requests a phone number, 20 unanswered a federation, 10 sent a day from one connection, 30 days' block
after a spam mark. Contact details and photos go 90 days after a request ends without an order.

## Try a call

```
uv run python -m paaludar.ivr.simulate checkin SIM-SHG-01-M02 <order id> --day 2026-11-26
```

Type `18#`, `1`, `2`, `*`, or `:<speech>` for an ASR transcript.
Add `--voice` to hear it: prompts are saved as WAV under `data/calls/`, and replies can be
`@reply.wav` (a recording) or `~ಹದಿನೆಂಟು ಮಾಡಿದೆ` (synthesised, then transcribed).

Real phone calls go through Exotel: setup and a test-call recipe are in docs/telephony-exotel.md.

Speech needs `SARVAM_API_KEY` in `.env` (setup in docs/speech-sarvam.md). Accuracy checks spend credits:
`uv run python scripts/speech_check.py kn` and `PAALUDAR_LIVE_SPEECH=1 uv run pytest tests/test_speech_live.py`.

## Status

Week 1: order intake (JSON), costing, group split, approval, member split, accept/ask-for-fewer with rebalancing, event log.

Week 2: 7 pm check-in calls with read-back, absence reporting (excused, not counted against reliability),
progress report, moves from members projected short to those with the most room (each move needs the
receiver's yes, by call or API), photo upload against the buyer's sample with the leader's pass/rework.

Telephony: real check-in calls on Exotel, speech-first with keypad fallback. A spoken Hindi check-in
was saved on the first try (docs/telephony-exotel.md).

Week 3 so far: delivery record. The leader records each member's handover (handed in, passed her
check). The federation records the buyer's receipt per group: rejects traced to a member by tag count
against her, untagged rejects and pieces the buyer did not need are shared by passed pieces. Closing a
group locks the paid pieces and updates each member's rate (the first real order replaces the
declared rate) and reliability (reported absence excused), and the group's pass rate. The order is
marked `delivered` only when every group has closed and the buyer has accepted the full order.
Otherwise, closing the final group leaves the order `partial`. The outstanding quantity is the
original quantity minus buyer acceptances. Closing a group still unlocks its payout. A short order
stays visible for follow-up with the buyer. There is no automatic replacement shipment.

### Reserve allocation

Existing databases need `uv run alembic upgrade head`. The migration corrects previously delivered
orders with a shortfall and preserves their receipts, payout lines and original events.

1. The initial split keeps 10% of the order in reserve, rounded down to whole pieces. Unplaced
   demand beyond this reserve and buyer rejects are separate from the reserve.
2. During production, record check-ins. The federation dashboard shows **Review reserve offers**
   when eligible members are ahead of schedule. The plan uses remaining days, measured pace,
   reliability, current commitments, expected rejects and checking capacity. Members with upcoming
   absences, handovers or outstanding work offers are excluded. Groups need a covered initial
   share and must still be working on this order.
3. The office bearer reviews the proposed delivery targets and extra pieces to make. Approval
   holds the quantities pending a reply. The evening scheduler queues offer calls. A leader can
   also open a member with an offer and record her answer in person.
4. A yes increases the group target, reduces the reserve by the same number and adds the promised
   work to the member's commitment. For example, to deliver 40 more pieces at a 96% pass rate,
   a member is asked to make 42. A no leaves her work unchanged and prevents another reserve
   offer to her on this order. The federation can withdraw unanswered offers before replanning.
5. The dashboard and buyer draft both count buyer acceptances. For 10,000 ordered, 9,000 sent and
   8,960 accepted, 1,040 remain outstanding, including 40 rejects.

The federation view returns `fulfilment` and `reserve_plan`. Send the reviewed plan's `day`,
`revision` and `offers` to `POST /orders/{id}/reserve/release`. Stale plans return HTTP 409.
To withdraw the outstanding batch, post its `pending_ids` array to `/orders/{id}/reserve/withdraw`.
The existing offer call and `POST /transfers/{id}/respond` handle replies.

### Payouts

Payout statements: once a group is closed its leader prepares the payout. Received (buyer-accepted
pieces x price) minus material (every piece handed in), overhead (order's per-piece rate x accepted)
and the group fund (a share of what is left, default 10%) gives the labour pool, split by paid pieces.
Each statement shows pieces made, paid, not paid, her share and the per-piece rate. Re-preparable
until voting starts.

Statement call and vote: the leader opens the vote, which freezes the statements. Each member is
called, keys her 4-digit PIN (keypad only: no audio goes to the speech service and digits are never
logged; 3 tries per call, locked after 5 in a row until her leader resets it), hears her statement
in rupees and paise, and says yes, no or "again". Only members who heard their own statement can
approve; the payout is approved when more than half of the members on it approve and no dispute
is open. A leader can resolve a dispute after talking to her. Demo: `scripts/demo_setup.py --stage
voting`, then `scripts/dial.py statement SIM-SHG-03-M02 1 --to <phone>`, PIN 1234.

Paying members (simulated): the buyer pays the federation, which holds the group's money. Once the
group approves and the buyer's payment is recorded, a federation office bearer releases the payout:
each member's share to her UPI ID, or to her bank account (account number and IFSC) if she has none,
and the group fund to the group's own bank account. Release is refused, with the shortfall, until the
buyer's recorded payments cover every group released so far plus this one. The payer is simulated: no
provider account and no real money. Outcomes depend only on the destination, so a demo is repeatable,
and a real provider (RazorpayX, Cashfree Payouts) slots in as another `Payer`. Each attempt carries an
idempotency key, and the database allows one live attempt per member and one for the group fund, so
releasing twice never pays twice. The payout is PAID only when every member and the group fund are paid.

Where a member is paid: her leader can set her first account, but a leader replacing one only
proposes it. Nothing is paid there until she confirms it on a call after her PIN, hearing who asked
and the last digits. Account numbers and UPI IDs are masked in events, responses and stored calls. Demo:

```
uv run python scripts/demo_setup.py --stage deciding --groups SIM-SHG-03 SIM-SHG-01  # one approval short
uv run python scripts/dial.py statement SIM-SHG-03-M02 1 --to <phone>               # PIN 1234, say yes
uv run python scripts/release.py 1 SIM-SHG-03                                        # refused: buyer has not paid
uv run python scripts/release.py 1 SIM-SHG-03 --buyer-pays UTR0001                   # paid; M05's UPI fails
uv run python scripts/release.py 1 SIM-SHG-03 --fix SIM-SHG-03-M05 --upi rekha.k@okaxis  # leader proposes
uv run python scripts/dial.py account SIM-SHG-03-M05 1 --to <phone>                  # she confirms (or --confirm)
uv run python scripts/release.py 1 SIM-SHG-03 --confirm SIM-SHG-03-M05               # without a call: retry, paid
```

The deciding stage works once: after the yes the payout is approved and statement calls stop, so
run `demo_setup` again to repeat it.

Dashboard: `uv run uvicorn paaludar.api.main:app --port 8102`, then open
http://127.0.0.1:8102/dashboard/ (localhost only; the tunnelled app does not serve it). Sign in; the
screen follows your role (see "Sign-in and roles"). A leader sees each member's number, progress against where she should be by
now, today's count, tonight's call and who couldn't be reached; enters a count or an absence for a
member; moves pieces between members before they are asked (the total stays the same); and follows
and settles the payout vote. The federation sees every group's progress, delivery and payout, records
the buyer's payments, uploads the buyer-approved sample, releases approved payouts and retries failed
payments. New order takes the buyer's purchase order as pasted text, a voice note or a photo, shows
the draft beside the source with the words each value was read from, leaves empty every field the
checks didn't confirm, and saves only what the office bearer submits; if Lyzr can't be reached the
same form is filled in by hand. A leader adds a photo of a member's finished piece, sees it beside
the sample with what the photo check noticed, and passes it or sends it back with a note.

The whole order can be walked on the dashboard. The look is the Daybook direction (docs/frontend.md):
a white page read like a day's diary, the date at the top, one rani pink block for the one thing
waiting on you, and the order picker in the page rather than the top bar.
- **The federation** sees the job waiting on it, the other jobs below it, each with its button, the
  delivery plan, and one line per group saying where it stands and whether it is the federation's turn.
  Order tools open dialogs. Clicking a group opens a side panel with everything about it.
- **A leader** sees what is happening now and whose turn it is, news about her members, photos to
  check, the pay vote, and one row per member. Clicking a member opens her panel with her numbers and
  what can be done for her. The
federation works out the cost from a day's wage and margin, splits the order and approves it,
records each group's buyer receipt and closes its delivery. The leader splits her share among
members, records each member's handover (pieces handed in and passed), prepares the payout with the
group-fund share and starts the vote. A member's own steps (her yes to a number, tonight's count, her
statement and vote, a new account) are played from her row through the same call flow her phone
uses, with a keypad and a box for what she says, in her language or in English for visitors. Nothing
on the screen dials a phone. The player is a demo aid: whoever presses its keys answers as the member
(her yes to a number needs no PIN), so it must be switched off before a pilot, where members answer
only on their own phones. Costing is refused once an order is split, and a group's split once a
member has answered, so neither can wipe answers.

Evening calls: at 7 pm India time the scheduler queues a check-in call for every member with
accepted pieces in an order in production, and a statement call for every member who hasn't voted
on an open payout. Just before placing each call it checks again, and skips anyone who has already
reported that day (on a call or through her leader), is away, has voted, or whose PIN is locked. A
call that isn't answered, or that ends before she got through, is tried again 20 minutes later, at
most three times and never after 9 pm; a check-in asks about today, so there is no next-morning
retry. After the last try the member shows as unreached in `GET /calls/schedule?day=`, so her
leader can enter the count. Only calls the scheduler placed are retried. It simulates by default:
calls are created and answered through the simulator; `--dial` rings one allowlisted phone.

Morning calls to leaders (L-07): at 8:30 am the scheduler calls each group leader who has something
she hasn't been told about the evening before: a member who reported an absence herself (the days,
never the reason, since anyone may answer her phone), a member at least 5 pieces short at her pace
(again each time that grows by 5, and once when she has caught up), and members the round couldn't
reach. She is never told about herself. It counts as told only when she says she heard it; otherwise
it is retried like any call. The same list is under "News about your members" on her screen, and
Mark as read there means the call won't repeat it.

```
uv run python scripts/scheduler.py plan --day 2026-12-01     # queue that evening's calls
uv run python scripts/scheduler.py tick --now 2026-12-01T19:00:00+05:30   # one pass at that time
uv run python scripts/scheduler.py status --day 2026-12-01
uv run python scripts/scheduler.py run --dial --to <phone> --member SIM-SHG-03-M02   # real calls, one member
```

Order intake: an office bearer sends the buyer's purchase order as text (`POST /intake/text`), a
voice note of up to 30 seconds in Kannada, Hindi or English (`POST /intake/voice`; Sarvam
transcribes it), or a photo (`POST /intake/photo`; a Lyzr reader agent copies its text out word for
word, marking what it can't read, and the response says to check that copy against the photo). A Lyzr agent reads it into the order fields and quotes, for each, the words it
read. Code then checks each one: the quote must be in the source, the number in the value must be the
number in the quote (digits or spoken words), amounts must be whole paise, the due date must be in
the future and its day in the quote, and the buyer can't be the federation itself. A field that fails
is left out of the draft and marked; fields the order never states (usually the material cost) are
marked too. The agent's notes are dropped if they bring in a number the order doesn't state. Nothing
creates an order: she checks the draft and sends it to `POST /orders`.

Photo check: when a leader uploads a photo of a member's piece (`POST /orders/{id}/photos`), a Lyzr
vision agent compares it with the buyer-approved sample and lists what looks different (a missing
print, a crooked handle, loose threads), and whether the photo is too dark or blurred to show
defects. It never passes or fails a piece; the leader decides, and "no difference found" still asks
her to check by hand. Differences that give a measurement not in the order's spec are dropped (the
leader measures). If Lyzr can't be reached, the photo still goes to her to compare by eye.

Buyer deductions (O-20): when the buyer pays less for a group's pieces than they are worth, the federation
records the amount and reason for that group (`POST /orders/{id}/groups/{gid}/buyer-deduction`, or
Record deduction on its screen). The group's payout is worked out again from the lower amount and goes
back to its members: votes on the old numbers are dropped, so nobody is paid on numbers they didn't hear.
Refused once release has started. The federation screen shows, for each group, how much the buyer's
money would be short if that group were released next.

Shared accounts (X-10): when one UPI ID or bank account is on two members, both are flagged on the
leader's and federation's screens, and payment to that account is held: release marks those lines
failed with the reason, and a retry is refused, until the federation clears it with a note (`POST
/members/{id}/shared-account/allow`), say for a household account. A clearance covers exactly those
members on that account, so anyone else added to it needs clearing again. Matching is loose on purpose:
UPI IDs ignore case and spaces, and a bank account matches on the bank (first four letters of the IFSC)
and the number. Two UPI IDs for one bank account (name@ybl and a phone number @paytm), or a UPI ID and the
bank account behind it, can't be matched without the provider's name lookup.

Advances (D4, provisional defaults): the federation can offer a group money for material once its
members have accepted pieces, up to those pieces x material per piece (`POST
/orders/{id}/groups/{gid}/advance`). Nothing moves until the group's leader accepts (`.../advance/answer`);
then it is paid to the group's account through the same simulated payer as the group fund, and the
federation can retry a failed payment. It is repaid out of the material cost the payout already deducts
from the buyer's payment, never on top of it, so no member's share changes; the payout shows what was
repaid and what is still owed (material for pieces never handed in), which the group owes, not its members.

Buyer updates: `POST /orders/{id}/buyer-update` (or Write update on the federation screen) drafts a
short progress message for the buyer; nothing is sent, the office bearer edits and sends it herself.
Code works out the facts from the log: pieces made, delivered and accepted, and how many each group's
members can't finish by the last working day at their pace even with work moved between them. A
Lyzr agent writes the wording with placeholders such as {made} and {due}, never a number, so it
can't change or swap one; code fills them in and the result must pass `guard.check` (every fact's
number, no other). A draft with a digit, a number word, a missing or unknown placeholder is dropped
for a plain English template, and so is one naming a month (dates come in through placeholders). Not
caught: a count as एक, दो or "one", which are left out of the word check because they are also everyday
words; the office bearer reads every draft. English and Hindi are written by the model; Kannada uses the English
template until a native speaker gives the wording (both gpt-4o-mini and gpt-4o wrote broken Kannada).

Lyzr setup: `LYZR_API_KEY` in `.env`, then `uv run python scripts/lyzr_agents.py` once; it creates or
updates the four agents (intake, reader, quality, buyer update) by name and prints their ids for `.env`. Tests
never call Lyzr. Photos sent to Lyzr stay in its storage: photograph the piece or the page only, no
faces or hands. The model is gpt-4o-mini; tested on synthetic images, not yet on real pieces.

Next:
- "She's not here, call later" when someone else answers (needs kn/hi wording)
- Advance offer against a confirmed order (week 3; needs who offers it and on what terms)
- Pickup delay on calls, and Kannada prompt review
- Speech: test on real phone recordings (docs/speech-sarvam.md)
- Photo check on real pieces with known defects (only synthetic images so far)
- Moves of already assigned work across groups
- Member names in Kannada/Hindi script for TTS
