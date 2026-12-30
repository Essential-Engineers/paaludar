# Security plan

## What we protect

| Asset | Why it matters |
|---|---|
| Members' personal data: name, phone, language, UPI ID or bank account, PIN (hashed), what she says on calls, photos of her work | Rural women on feature phones; a leak can lead to fraud or pressure on them |
| Payout instructions | A changed account or a double release sends members' money to the wrong place |
| The event log | The record of who agreed to what and who was paid; the basis for trust and for disputes |
| Staff accounts (admin, office bearer, leader, viewer) | An office bearer can release money |
| Vendor keys (Exotel, Sarvam, Lyzr, payout provider) | Calls, speech and payouts run on them |

## Threats we design against

| Threat | Example |
|---|---|
| Outsider on the internet | Guesses a password, forges a request from another site, probes the call endpoints |
| Staff overreach | A leader looks at or changes another group; a viewer tries to change something |
| Someone else answers her phone | A family member hears her pay or changes where it goes |
| Payout redirection | A leader swaps a member's UPI ID for her own |
| Tampering with records | Someone edits a count or a vote after the fact |
| A language model making up numbers | An agent writes a wrong amount into a message |
| Vendor leak or outage | Photos or call audio held by a provider are exposed |

## What is already built

**Sign-in and sessions** (`api/auth.py`, `core/password.py`)
- Phone and password; passwords hashed with PBKDF2 at 310,000 iterations.
- The first admin is made by a script that never prints a password or takes one as an argument; without a
  terminal it accepts only a hash made elsewhere, and that password must be changed at the first sign-in.
- 5 wrong passwords lock the account for 15 minutes. A password set by someone else must be changed at
  the next sign-in.
- Session cookie is HttpOnly, SameSite=Strict, and Secure in production. Every change needs the
  `X-CSRF-Token` header. Sign-out ends the session on the server.

**Who can do what** (`api/access.py`)
- Every route has a rule in one table, `POLICY`; a route without a rule is refused, and a test fails if
  one is added without a rule.
- Four roles: admin and viewer can look but not change; office bearers act for their own federation;
  leaders only for their own group. Whole-order reads and moves stay with the federation.
- Every action is logged under the person who did it, taken from the session, not from the request.
- Demo-only routes (one-click sign-in, the on-screen call player, ringing the test phone) exist only when
  `PAALUDAR_DEMO=1`; otherwise they return 404. The dashboard at `/dashboard/` keeps its demo tools
  (account switcher, one-click sign-in, call player) in a separate built file (`assets/demo-*.js`): the
  server adds it to the page and serves it only in demo mode, and `frontend/scripts/check-dist.mjs` fails
  the build if any other file mentions it. Without it the page carries no demo controls or code.
  Built files are served only from a listing of `web/app/assets/` (regular files of the page's types,
  no links or dotfiles): the requested name is looked up in it, never joined into a path.
- "What happened today" (`timeline.py`) returns only sentences written from a fixed list of event kinds,
  never a payload, so account numbers, UPI ids, payment references and absence reasons stay on the
  server. The whole-order feed is for federation roles; a leader's feed needs her own group's id.

**Environments** (`db.py`, `reset_guard.py`, [environments.md](environments.md))
- A deployed app does not start with the wrong switches; demo does not start with any provider key set.
- `seed()` drops every table, so it runs only against a database on a developer's own machine or the demo,
  where the environment, database, role and upload folder must all be the demo's.
- Demo and staging have their own Postgres, networks, volumes and passwords, no route to the internet, and
  a password at the proxy on every path.

**Members' money**
- A member's PIN is entered on the keypad only: no audio goes to the speech service and the digits are
  never logged. 3 tries per call, locked after 5 in a row until her leader resets it.
- A leader can set a member's first account, but replacing one only proposes it: nothing is paid there
  until the member confirms it on her own call, after her PIN, hearing who asked and the last digits.
- Account numbers and UPI IDs are masked in events, responses and stored calls.
- One account on two members is held until the federation clears it with a note.
- Release is refused until the buyer's recorded payments cover it. Each payment has an idempotency key
  and the database allows one live attempt per member, so releasing twice never pays twice.

**Records**
- `events` is append-only, enforced by a Postgres trigger, and hash-chained; `GET /ledger/verify`
  re-checks the chain.

**AI**
- No number comes from a language model: code computes every number and every outgoing message passes
  `guard.check`. The photo check never passes or fails a piece; the leader decides.

**Calls**
- The public app exposes only the two Exotel endpoints; the dashboard is not reachable through it.
- The call stream needs a shared token (`EXOTEL_STREAM_TOKEN`).
- Only allowlisted numbers can be dialled.
- Uploads are limited to 10 MB.

**Buyer tracking links** (`buyer_view.py`)
- An office bearer creates a link for one order; only the SHA-256 of its random token is stored, and the
  token never goes into the event log. The token sits after `#`, so browsers never send it to the server
  in the URL or in a Referer header; the page posts it to `/track/view`.
- A link expires (90 days by default) and can be switched off; revoked, expired and unknown tokens all
  return the same 404.
- The view is a fixed list of fields: the order, its stage, progress, the buyer's own receipts and
  payments, and counts of women and SHGs. No names, villages, members' pay, costs, wage, margin or reserve.
  `tests/test_buyer_link.py` fails if the list grows.
- The page is separate from the dashboard (`web/buyer.html`), sets no cookies, and is served with
  `no-store`, `no-referrer` and `noindex`.

**Public request form.** No account and no file upload until the federation has phoned the buyer. A hidden field, limits
per connection, phone number and federation, a spam mark, and a switch that closes the form. The private link's token is
made in the buyer's browser, travels after `#` or in request bodies (so it is in no log), and is stored as a hash; the
federation can replace it. Contact details never go in the event log. The buyer never sees costs, capacity or members.
Not built: a challenge such as Turnstile. The limits per connection live in memory and need the proxy to pass on the
visitor's address; `FORWARDED_ALLOW_IPS=*` is safe only while the app's port is reachable from the proxy alone.

**Accounts at rest.** Bank account numbers, IFSCs and UPI IDs are encrypted in the database (`vault.py`), so a backup
or a look at the tables shows none. The key is in the server's settings only. A keyed fingerprint of each account
finds two members on one account. Names and phone numbers are not encrypted.

## Known gaps, in order

| # | Gap | Fix | Before |
|---|---|---|---|
| 1 | A member who votes on her leader's phone is proven by her PIN alone; a call also proves her phone | The record names the phone it was given on, the federation is told whose votes these are and asked to speak to one or two before it releases, and an account change can't be confirmed on the phone of whoever entered it. Calls remove the gap | Live calls |
| 2 | The Exotel status callback is not signed, so a forged post with a real call ID could mark a call ended | Check the request against Exotel's API before acting, or restrict by source | Pilot |
| 3 | The call stream accepts connections when no token is set | Make the token required in production | Pilot |
| 4 | No security headers (content security policy, HSTS, frame options) | Add them at the proxy | Pilot |
| 5 | Lockout is per account only; no limit per IP address | Rate limit sign-in at the proxy | Pilot |
| 6 | An office bearer alone can release a payout | A second office bearer's approval above a set amount | Before large orders |
| 7 | Photos and intake files are on local disk | Private, encrypted object storage | Pilot |
| 8 | No dependency scanning or CI | CI with tests and dependency audit on every push | Pilot |
| 9 | Reads of personal data are not logged, only changes | Log who opened member panels | Within the pilot |

## If something goes wrong

1. **Contain.** Switch off the affected accounts (Accounts screen), rotate the exposed keys, stop the
   scheduler, and hold payout releases.
2. **Assess.** What data, which members, since when. Check `GET /ledger/verify` for tampering.
3. **Tell people.**
   - **Members and the Data Protection Board:** under the DPDP Rules, the affected members and the
     Board are told without delay, and the Board gets a detailed report within 72 hours.
   - **CERT-In:** gets its own report under its 2022 directions; check the current deadline.
   - **The federation and the buyer** are told on the same day.
4. **Fix and review.** Patch, restore from backup if needed, write down what happened and what changes.

Incident lead and deputy: to be named before the pilot, with phone numbers in the deployment notes.

## Reviews

- Before the pilot: work through the gaps above, then an outside review of sign-in, roles and the payout
  flow.
- During the pilot: monthly check of who has accounts, key rotation every 90 days, and the nightly
  ledger check.
