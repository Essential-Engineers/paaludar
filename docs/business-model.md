# Business model

SHGs pay nothing. Buyers pay a fee for an order that arrives on time and passes their quality check;
lenders and state missions come later. The full research, with a source for every figure, is in
[business-model-research.md](business-model-research.md). Figures marked *assumption* are ours, not
sourced, and will be replaced by pilot data.

## Who pays

| Stream | Price | When |
|---|---|---|
| Buyer fee per fulfilled order | 3% of order value (range 2 to 5%), only on delivered, quality-passed pieces | From the first pilot order |
| Lender referral fee on material advances | 0.25 to 1% of the advance, paid by the lender | Year 2, once groups have delivery records |
| State livelihood mission licence | about Rs 25,000 to 1 lakh per cluster federation a year (estimate, no precedent found) | Year 3 at the earliest |
| Grants and CSR-funded pilots (through an NGO partner) | Startup India Seed Fund up to Rs 20 lakh; Karnataka ELEVATE up to Rs 50 lakh | Years 1 and 2 |

Why a buyer would pay: late or rejected batches already cost them, and listed companies report the
share of inputs bought directly from small producers in their BRSR filing. Marketplaces charge little or
nothing to list, so the fee is for assured delivery and member-level proof, not for listing. Comparable
intermediaries take more: GoCoop 5 to 15%, sourcing agents about 5%.

## One order, worked through

The demo order: 10,000 cloth bags at Rs 48 (Rs 4.8 lakh), 4 SHGs, 40 members, about 19 working days.

| Line | Amount |
|---|---|
| Buyer fee at 3% | Rs 14,400 (Rs 1.44 a bag), plus GST |
| Calls (about 1,000 one-minute calls) | Rs 1,440 |
| Speech (Sarvam TTS and STT) | Rs 900 |
| Photo checks and order reading (LLM) | Rs 100 |
| 44 payouts by UPI | Rs 264 |
| **Cost to run the order** | **about Rs 2,720 (range Rs 945 to 4,480)** |
| **Left after running costs** | **about Rs 11,700 (81%)** |
| Lender referral, if the material advance is financed | about Rs 900 more (0.5% of an assumed Rs 1.8 lakh advance; *assumption:* Rs 18 of material a bag) |

The call rate is the least certain cost: Exotel does not publish one, so it rests on third-party
estimates until we get a quote.

## Paaludar never touches the money

The buyer pays the federation's own account. Members are paid from that account after the group vote.
A lender disburses to the group's account and is repaid directly. Paaludar invoices only its own fee.
This one rule keeps Paaludar clear of four problems:

- **RBI payment aggregator rules:** holding buyers' money needs Rs 15 crore net worth.
- **RBI digital lending rules:** loan money may not pass through the platform, and the platform's fee
  comes from the lender, never the borrower.
- **GST:** an e-commerce operator that collects payment must collect 0.5% TCS and would force every
  supplying SHG to register.
- **BRSR:** buying through an intermediary does not count as direct sourcing from small producers.

Personal data is handled under the DPDP Act: notice, consent, security, breach reporting and members'
rights apply from about 13 May 2027, and the consent call and rights features are on our list before then.

## Three years

Fixed costs are mostly people: four founders on stipends, field coordinators in rural Karnataka, and a
product and operations lead from year 2. Order counts are *assumptions*.

| Rs lakh | Base Y1 | Base Y2 | Base Y3 | High Y3 |
|---|---|---|---|---|
| Federations live (year end) | 3 | 13 | 33 | 65 |
| Orders | 12 | 80 | 276 | 675 |
| Buyer fees | 1.7 | 11.5 | 39.7 | 129.6 |
| Referrals, licences, CSR pilots | 0 | 25.3 | 31.0 | 112.3 |
| Running costs | 0.3 | 2.2 | 7.5 | 18.4 |
| Fixed costs | 46.4 | 97.4 | 146.9 | 187.9 |
| **Operating result** | **-45.0** | **-62.8** | **-83.6** | **+35.7** |
| Grants | 20 | 27 | 0 | 0 |

- **Break-even:** about 385 orders a year at year-1 costs, about 1,220 (Rs 58 crore of orders, about 100
  active federations) at year-3 costs.
- **Base case:** does not break even inside three years; it needs about Rs 1.45 crore beyond grants,
  the size of a seed round.
- **High case:** profitable in year 3, but only with CSR pilot contracts and state licences on top of fees.
- **Low case** (2% fee, slow onboarding): a signal to change course by mid-year 2.

Each order is profitable; the risk is volume. Agritech platforms have taken many years to break even,
so we plan on four to seven years.

## Risks and what we test first

1. **Buyers refuse a fee.** No study shows Indian buyers paying a premium for SHG supply. First test:
   letters of intent from three to five Karnataka buyers, at least one listed company and one
   government department, at 2 to 5% on fulfilment.
2. **Call costs.** Get an Exotel quote and measure characters and seconds per call from pilot logs.
3. **Orders per federation and onboarding cost** (about Rs 70,000 to 1.45 lakh per federation, estimate).
   Run one federation end to end.
4. **The money flow.** One legal review (payment aggregator, GST, lender agent rules) before any money moves.
5. **First anchors.** A third-party-funded pilot with Karnataka's livelihood mission, and one lender
   conversation, for example Karnataka Grameena Bank.
