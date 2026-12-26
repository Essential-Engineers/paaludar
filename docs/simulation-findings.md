# Findings from the full simulation

On 25 December 2026 a complete order was run on the demo site in a real browser: buyer's request, terms,
deposit, sample, split, members' calls, slow and absent members, delivery, pay and a failed payment.
Everything that went wrong is listed here with its fix and the test that proves it. New problems found
while fixing or re-testing are added at the end. All data was simulated.

Status: **checked** means seen working in a real browser, **fixed** means changed but not looked at again by hand.
An automated test is named where there is one.

## Orders that get stuck

| # | What happened | How to see it | Fix | Status |
|---|---|---|---|---|
| 1 | An absent member's pieces could not be given to anyone else | Record an absence for a member with pieces left; no screen offered to move them | Her leader offers them to others in the group, who must agree, or gives them back to the federation's reserve | checked, `test_moves` |
| 2 | One member who never answered her first call blocked her whole group | Leave one member unanswered and hand in everyone else's pieces | The leader records her answer in person, or frees her pieces once she could not be reached | checked, `test_moves` |
| 3 | A late "no" asked members who had already handed in to make more | Hand in, then let the last member say no | Only members who are still working, and have the days for it, are asked | fixed, `test_moves` |
| 4 | A locked PIN could not be reset | Key five wrong PINs, then look for a reset | "Set a new PIN" for the leader and the office bearer | checked, `test_delivery_flow` |
| 5 | A wrong UPI ID could not be corrected, so a failed payment failed for ever | Release pay to a UPI ID the bank does not know | The leader or the office bearer enters the new one; she confirms it on a call with her PIN; then "Try again" | checked, `test_moves` |
| 6 | The evening round never called members about their first number, pieces moved to them or a new account (found in the code) | Run the scheduler with an unanswered number | All three are in the round, with the same retries | fixed, `test_moves` |

## Missing from the flow

| # | What happened | Fix | Status |
|---|---|---|---|
| 7 | When groups delivered fewer pieces than ordered, the rest could not be made | A second round: a linked order for the missing pieces, sharing the buyer's page and payments | checked, `test_rounds` |
| 8 | A confirmed order could not be cancelled, though the terms describe it | The office bearer cancels with a reason; finished pieces are still counted and paid; what is kept and owed back is recorded | checked, `test_rounds`, `changes.spec.ts` |
| 9 | Leaders never saw the buyer's photos | Shown with the order sheet to the leaders on that order | checked, `test_rounds` |
| 10 | The public form did not say photos can be added, and they vanished from the buyer's page once the order was confirmed | Said on the form and after sending; kept on the page | checked |

## Wrong numbers and checks

| # | What happened | Fix | Status |
|---|---|---|---|
| 11 | After a deduction the office still showed the buyer owing it; the buyer's page did not | Both use the same sum | checked, `test_rounds` |
| 12 | A leader could enter 500 pieces for a member who agreed to 20 | Refused above what she agreed to, as on the phone; the same for handovers | checked, `test_moves` |
| 13 | A text file named .jpg was accepted as a photo of a piece | Every photo's contents are checked, not only the buyer's | checked, `test_dashboard` |
| 14 | A third sample could be sent when the terms allow two | Another round needs the buyer's agreement first | checked, `test_rounds` |
| 15 | "Answered" and "said yes" disagreed when a member was asked again about extra pieces | Someone asked again keeps her yes and no longer holds the group up | checked, `test_moves` |

## Wording

| # | What happened | Fix | Status |
|---|---|---|---|
| 16 | A buyer whose request was marked as spam read "undefined" | A plain "not accepted" | checked |
| 17 | A member who said no heard "Great, 0 pieces are in your name" | Her own sentence, in all three languages | checked, `test_numbers` |
| 18 | After a deduction the leader read that the vote had started again; she has to start it | Says so | checked |
| 19 | A form sent within 3 seconds was dropped, and the buyer landed on "Page not active" | The page waits, and the server says so instead of dropping it | checked, `test_requests` |
| 20 | Members read "Not in this order" before the split | "No number yet" | checked |
| 21 | "Split the order across 1 groups" | "1 group" | fixed, `test_timeline` |
| 22 | The drafted update for the buyer called pieces late when there was time to make them | Uses the same forecast as the buyer's page | checked, `test_buyer_update` |
| 23 | The leader's photo check showed "No vision model configured" | "Compare it with the sample yourself." | checked, `test_quality` |

## Found while fixing and re-testing

| # | What happened | Fix | Status |
|---|---|---|---|
| 24 | When every member said no, the group was stuck with its share | The leader or the office bearer gives the share back; the group then reads that it is not in the order | checked, `test_moves` |
| 25 | A group whose accepted pieces don't cover its material could never finish | It is shown as a loss with the amount, to be settled in person; there is no pay to vote on | checked, `test_rounds` |
| 26 | Whoever set a member's PIN could not correct her account, and that was nearly always the leader | The office bearer can enter it; the member still confirms it herself | checked, `test_moves` |
| 27 | A member who had not answered could be skipped, or answer after delivery | Receipts wait for every answer; late answers are refused | fixed, `test_moves` |
| 28 | The same bank reference could be entered again on another round | Refused over all rounds of the order | fixed, `test_rounds` |
| 29 | A buyer could still approve a sample after the order was cancelled | Refused | fixed, `test_rounds` |
| 30 | The "undefined" fix told a buyer marked as spam to send a new request, which is blocked for 30 days | They are told to call the federation | checked |
| 31 | A few pieces were offered to nearly the whole group, two or three each, and rounding up for rejects wasted work | About one member is asked for every ten pieces | fixed, `test_moves`, `test_reserve` |
| 32 | A member who had just given pieces away was asked to take more | She is left out | fixed, `test_moves` |
| 33 | A member who could not be reached was counted as having said no | Only her own answers are counted | fixed, `test_moves` |
| 34 | With a dispute open, the leader read that the vote had passed | She reads who disputes her pay and what to do | checked |
| 35 | "Try again" on a failed payment always said it had been tried, even when it failed again | Says whether it was paid, and why not | fixed |
| 36 | Leaders in a second round did not see the order sheet and photos | Shown | checked |
| 37 | After a second round was cancelled, the buyer's request page did not say so, and the office still read "87 missing" | Both say the rest was cancelled | checked |
| 38 | Ending an order could leave the buyer owing the federation's costs. The terms only let it keep them from money already paid | Never more than what is left of the buyer's payments | checked, `test_rounds` |
| 39 | Second rounds held back a tenth again, so a piece or two was always left over | Only the first round has a reserve | checked, `test_rounds` |
| 40 | The buyer's page counted pieces the group itself had rejected as "made, not yet delivered" after delivery | Not shown once the groups are done | fixed |
| 41 | The office could draft a "25 outstanding" message from the first round after a later round had delivered them | Drafted only from the latest round | fixed |
| 42 | "Cancel" and "Cancel the order" stood side by side | "Keep the order" and "Cancel the order" | checked |

## Material and checks on the work

A second full run on 25 December 2026, on a local copy, with the federation buying the material and the work
checked at the first piece, midway, at handover and before sending. It covered cloth that didn't match the sample, a short
delivery, colour that ran later, pieces spoiled by the cloth, rework, a batch sent back, returns by label, a buyer's
report with a photo, a second round, and cancelling after the material was bought.

| # | What happened | Fix | Status |
|---|---|---|---|
| 43 | The day's activity had one line for each first piece, which hid everything else | One line a group; rework keeps its own line | checked, `test_materials` |
| 44 | Thread is sent in whole reels. Four groups needed 7, but the app said to buy 6 | It buys enough for every group's whole units | fixed, `test_materials` |
| 45 | The bundle labels printed as an empty page | A sheet of their own for the printer | checked, `quality.spec.ts` |
| 46 | The material list stayed above the order's figures after every group had enough | It folds away | checked |
| 47 | Handing out to members who agreed later started from 0 instead of the suggested amount | Starts from the suggestion | fixed |
| 48 | "2 reels of thread was sent", "1 piece a piece", and "needs 45" for a group whose 42 metres were enough | Reworded | fixed |
| 49 | The receipt form filled in the group's share as accepted: 270, when 290 good pieces were sent and the buyer was still short. Left as it was, 20 pieces went unpaid | Fills in every good piece the order still has room for, keeping room for other groups' shares | checked, `quality.spec.ts` |

## Not covered

- Real phone calls, voice recognition and bank payments: the calls were played on screen and payments were simulated.
- The new Kannada and Hindi sentences ("no pieces are in your name", the federation asking about an account) need a native reader.
- The demo's Day bar moves the date on the screens, but the record of what happened keeps real time. So "What happened" is
  empty on a day chosen in the bar.
