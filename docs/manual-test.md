# Manual test checklist

Tick each box as you go. For every problem, note: the step, what you did, what you expected, what
happened, and a screenshot. One list in one message at the end is fine.

## Setup

```
docker compose up -d
uv sync
uv run python scripts/demo_setup.py
uv run uvicorn paaludar.api.main:app --port 8102
```

Put `PAALUDAR_DEMO=1` in `.env`, build the dashboard (`cd frontend && npm ci && npm run build`), then open http://127.0.0.1:8102/dashboard/. Sign in with a demo account
(one click on the sign-in page, or phone + password `paaludar-demo`, see the README). Switch accounts with
**Signed in as** in the dark demo strip at the top, and move days with **Day**.

`demo_setup.py` wipes your local database and reloads the demo data (4 groups, 40 members, one
cloth-bag order in production). Rerun it whenever you want a clean start.

Without the API keys in `.env`, these still work with a fallback, so test them both ways if you can:
order intake falls back to the manual form, the photo check falls back to a manual pass/rework, and
the buyer update falls back to the English template. Voice intake needs the Sarvam key.

## 0. Sign-in and roles

- [ ] Signed out, every screen asks you to sign in; a wrong password shows an error
- [ ] Five wrong passwords lock the account for 15 minutes (use an account you add, not a demo one)
- [ ] Office bearer: **Accounts**, add a leader or viewer; they must choose their own password at first sign-in
- [ ] **Reset password** and **Switch off** an account; a switched-off account cannot sign in
- [ ] A leader sees only her own group; the viewer and admin can look but every change is refused
- [ ] **Sign out** works; the browser's back button does not show the dashboard again
- [ ] With `PAALUDAR_DEMO` unset: no demo strip, no one-click accounts, no **Play** buttons

## 1. New order (federation)

- [ ] **New order** from pasted text: the draft form fills in, fix anything wrong, save
- [ ] **New order** from a photo of an order
- [ ] **New order** from a voice note (30 s at most)
- [ ] Wrong or missing values are caught before the order is saved
- [ ] **Enter the wage and margin**, then cost it; **Cost again** after changing a value
- [ ] **Split across groups**, then **Approve split**
- [ ] Upload the **Buyer's sample** photo

## 2. Members' share (leader)

- [ ] **Split among members**; try **Split again** before anyone answers
- [ ] **Play her call** on a member: she accepts her number
- [ ] Another member says no: her pieces can be moved
- [ ] The board shows the group at the right step and who acts next

## 3. Making (leader)

- [ ] **Enter her count** for a few members, then change **Day** and check progress and the "behind" chip
- [ ] **Record an absence**
- [ ] **Record a handover**
- [ ] **News about your members**, then **Mark as read**

## 4. Quality

- [ ] Leader: **Add a photo of her piece**
- [ ] Federation: **Photos to check**: the sample shows beside the piece; pass one, send one back for rework

## 5. Delivery and vote

- [ ] **Record the buyer's receipt** (sent, accepted, tagged)
- [ ] **Record a buyer deduction**: shares get smaller and the vote restarts
- [ ] **Close the delivery**, **Prepare the payout**, **Start the vote**
- [ ] **Play her vote call** for members: yes, no, wrong PIN
- [ ] Lock a PIN with wrong tries: **Her PIN is locked** shows, and the leader can reset it
- [ ] A member says no: **Settle her dispute**

Shortcut to the money part: `uv run python scripts/demo_setup.py --stage deciding` (one approval short
of a majority).

## 6. Paying (federation)

- [ ] **Release the payout** before the buyer pays: refused, with the shortfall
- [ ] **Buyer's payments**: record one, then release
- [ ] One member's UPI fails on purpose: leader enters a **New account to confirm**, **Play her account
      call** to confirm, then retry
- [ ] **Shared accounts**: **Check the shared account** and **Clear account** with a note
- [ ] **Offer an advance for material**; leader **Accept advance**; check that it is repaid from the payout
- [ ] **Draft a progress message** for the buyer (Write update), in English and Hindi

## 7. Everywhere

- [ ] Phone width (dev tools, about 375 px): nothing cut off, everything reachable
- [ ] Dark mode
- [ ] Every number adds up: pieces, rupees and paise, shares against the total
- [ ] No button does nothing; no confusing wording; browser console has no errors
