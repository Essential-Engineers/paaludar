# Findings from the full simulation

On 25 December 2026 a complete order was run on the demo site in a real browser: buyer's request, terms,
deposit, sample, split, members' calls, slow and absent members, delivery, pay and a failed payment.
Everything that went wrong is listed here with its fix and the test that proves it. New problems found
while fixing or re-testing are added at the end. All data was simulated.

Status: **open**, **fixed** (with an automated test), or **checked** (seen working in a browser as well).

## Orders that get stuck

| # | What happened | How to see it | Fix | Status |
|---|---|---|---|---|
| 1 | An absent member's pieces could not be given to anyone else | Record an absence for a member with pieces left; no screen offered to move them | Her leader offers them to others in the group, who must agree, or gives them back to the federation's reserve | open |
| 2 | One member who never answered her first call blocked her whole group | Leave one member unanswered and hand in everyone else's pieces | The leader records her answer in person, or frees her pieces once she could not be reached | open |
| 3 | A late "no" asked members who had already handed in to make more | Hand in, then let the last member say no | Only members who are still working, and have the days for it, are asked | open |
| 4 | A locked PIN could not be reset | Key five wrong PINs, then look for a reset | "Set a new PIN" for the leader and the office bearer | open |
| 5 | A wrong UPI ID could not be corrected, so a failed payment failed for ever | Release pay to a UPI ID the bank does not know | The leader or the office bearer enters the new one; she confirms it on a call with her PIN; then "Try again" | open |
| 6 | The evening round never called members about their first number, pieces moved to them or a new account (found in the code) | Run the scheduler with an unanswered number | All three are in the round, with the same retries | open |

## Missing from the flow

| # | What happened | Fix | Status |
|---|---|---|---|
| 7 | When groups delivered fewer pieces than ordered, the rest could not be made | A second round: a linked order for the missing pieces, sharing the buyer's page and payments | open |
| 8 | A confirmed order could not be cancelled, though the terms describe it | The office bearer cancels with a reason; finished pieces are still counted and paid; what is kept and owed back is recorded | open |
| 9 | Leaders never saw the buyer's photos | Shown with the order sheet to the leaders on that order | open |
| 10 | The public form did not say photos can be added, and they vanished from the buyer's page once the order was confirmed | Said on the form and after sending; kept on the page | open |

## Wrong numbers and checks

| # | What happened | Fix | Status |
|---|---|---|---|
| 11 | After a deduction the office still showed the buyer owing it; the buyer's page did not | Both use the same sum | open |
| 12 | A leader could enter 500 pieces for a member who agreed to 20 | Refused above what she agreed to, as on the phone; the same for handovers | open |
| 13 | A text file named .jpg was accepted as a photo of a piece | Every photo's contents are checked, not only the buyer's | open |
| 14 | A third sample could be sent when the terms allow two | Another round needs the buyer's agreement first | open |
| 15 | "Answered" and "said yes" disagreed when a member was asked again about extra pieces | Someone asked again keeps her yes and no longer holds the group up | open |

## Wording

| # | What happened | Fix | Status |
|---|---|---|---|
| 16 | A buyer whose request was marked as spam read "undefined" | A plain "not accepted" | open |
| 17 | A member who said no heard "Great, 0 pieces are in your name" | Her own sentence, in all three languages | open |
| 18 | After a deduction the leader read that the vote had started again; she has to start it | Says so | open |
| 19 | A form sent within 3 seconds was dropped, and the buyer landed on "Page not active" | The page waits, and the server says so instead of dropping it | open |
| 20 | Members read "Not in this order" before the split | "No number yet" | open |
| 21 | "Split the order across 1 groups" | "1 group" | open |
| 22 | The drafted update for the buyer called pieces late when there was time to make them | Uses the same forecast as the buyer's page | open |
| 23 | The leader's photo check showed "No vision model configured" | "Compare it with the sample yourself." | open |

## Found while fixing and re-testing

| # | What happened | Fix | Status |
|---|---|---|---|
