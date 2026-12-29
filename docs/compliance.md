# Compliance plan

Draft for legal review. It lists what applies to Paaludar, what is already done and what has to be done
by when. Nothing here is legal advice; a lawyer and a chartered accountant should confirm it before the
pilot.

## 1. Data protection: DPDP Act 2023 and DPDP Rules 2025

**Who is responsible.** Either Paaludar is the data fiduciary (it decides why and how members' data is
used), or the federation is the fiduciary and Paaludar its processor under a contract. Legal review
decides which. Until then we plan as a fiduciary, which is the stricter case.

**When.** The Rules were notified in November 2025. Notice, consent, security, breach reporting, retention
and members' rights apply from about 13 May 2027. The pilot starts earlier, so we follow them from the
first real member.

### What we hold and why

| Data | Why | Where | Kept (proposed) |
|---|---|---|---|
| Member name, phone, language, SHG | To call her and split work | Database | While she is a member, then 1 year |
| UPI ID or bank account and IFSC | To pay her | Database, encrypted | While she is a member, then 1 year |
| PIN (hash only) | So only she approves her pay | Database | While she is a member |
| Counts, absences, handovers, votes | Her work and pay record | Event log, by member ID only | As long as tax and audit rules require (to confirm) |
| What she says on a call | To understand her answer | Sent to Sarvam for speech-to-text; the text is kept with the call | 1 year |
| Greeting audio with her name | To play on the call | Disk; deleted once played | Deleted after the call |
| Photos of pieces and samples | Quality check | Storage; also sent to Lyzr | 1 year after the order is paid |
| Purchase orders (text, photo, voice) | To create the order | Storage | 1 year after the order is paid |
| Staff accounts | Sign-in | Database | While active, then 1 year |

The event log cannot be edited, so names, phones and accounts are kept outside it; it refers to members
only by ID. Erasing a member's personal details therefore leaves the pay record intact but anonymous.
How long the pay record must be kept for tax and audit is a question for the chartered accountant.

### What has to be done

| Duty | Status | Plan |
|---|---|---|
| Notice in her language before collecting data | Read out by her leader when she is added; the words need a lawyer and a fluent reader | A short notice read on a consent call (draft below) |
| Consent recorded | Her leader ticks that she heard it and agreed; the record keeps when, by whom and which notice | She presses 1 to agree on a call herself |
| Withdrawal as easy as consent | Built: she tells her leader or the federation. Work and calls stop; once she has been paid, her details are removed and the pay record keeps her LokOS ID only (`leaving.py`). Backups keep them until they expire | Press 9 on any call |
| Security safeguards | Largely built | See [security](security.md); accounts are encrypted |
| Breach reporting | Plan written | Affected members and the Board without delay; detailed report to the Board within 72 hours ([security](security.md)) |
| Members' rights: see, correct, erase her data | Built, through her leader or the federation | A request through her leader or a helpline number, answered within 90 days |
| Grievance contact | Not named | Name one person and publish the number |
| Retention and deletion | Not built | A nightly job deleting by the table above |
| Logs kept at least 1 year | Planned | See [deployment](deployment.md) |
| Processors under contract | Not done | Data processing agreements with Exotel, Sarvam, Lyzr, the payout provider and the host |
| Adults only | Confirmed with the consent when she is added | |

### Data leaving India

Lyzr runs on OpenAI, so purchase orders and photos may be processed outside India. The Act allows
transfers except to countries the government restricts; the notice must say it happens. Photos are of the
piece only, never faces or hands.

### Consent call (English draft; Kannada and Hindi by a native speaker)

> Namaskara. This is Paaludar, for [federation name]. Your group uses Paaludar to share out orders and
> pay members. To do this we keep your name, phone number, your bank or UPI account, the pieces you
> make and your answers on these calls. We use them only to give you work, track it and pay you. Your
> answers are turned into text by a speech service, and photos of finished pieces are checked by a
> computer service that may be outside India. You can ask your leader to see or correct your details,
> or to stop. Press 9 on any call to stop. If you have a complaint, call [grievance number].
> To agree, press 1. To hear this again, press 2. To say no, press 3.

Saying no must not cost her work: her leader can still enter her counts by hand, and she is paid as
before.

### Privacy notice for the website and dashboard

The same content in plain words: what we hold, why, who we share it with (by name), where it is
processed, how long we keep it, her rights, how to withdraw, and the grievance contact.

## 2. Money: RBI and GST

The design rule from the [business model](business-model.md): **Paaludar never holds or moves order or
loan money.**

| Rule | What it means for us | Status |
|---|---|---|
| RBI Payment Aggregator Directions (Sep 2025) | Holding buyers' money needs Rs 15 crore net worth, so the buyer pays the federation's account directly | Design follows it; the release flow assumes the federation's account |
| RBI digital lending rules | If a bank or NBFC lends the material advance, Paaludar is its service provider: fee from the lender only, money straight between lender and group, named on the lender's website | Today the federation lends; bank lending not built |
| GST, e-commerce operator rules | If Paaludar collected payment it would collect 0.5% TCS and every supplying SHG would need GST registration, so it must not collect | Design follows it |
| GST on Paaludar's own fee | Register for GST and charge 18% on the fee | At incorporation |
| Payouts through a provider | The provider pays from the federation's account under the federation's instruction | Provider not yet chosen |

Questions for the lawyer: is Paaludar a lending service provider or a direct selling agent for advances,
and does a payout provider acting on the federation's account need anything from us.

Questions for the chartered accountant: how the federation books members' pay, whether tax deduction
at source applies, and how long pay records must be kept.

## 3. Calls and messages

- Calls go only to members who agreed on the consent call and only about their own work. Ask the lawyer
  to confirm these count as service calls under the TRAI rules on commercial communication.
- If SMS is used as a fallback, register the sender ID and templates on DLT.
- Calls are placed between 7 and 9 pm and at 8:30 am only (already in the scheduler).

## 4. CSR and BRSR

- CSR money cannot pay a buyer's order fee (business activity). It can fund a pilot through a registered
  NGO partner (Form CSR-1).
- For the buyer's BRSR "direct sourcing" claim, the buyer contracts with and pays the federation;
  Paaludar is a facilitator, not a reseller.

## 5. Company

| Item | When |
|---|---|
| Private limited company registered | Before the first invoice or grant |
| Founders' agreement and assignment of the code to the company | At registration, with a lawyer |
| DPIIT startup recognition (needed for Startup India Seed Fund) | After registration |
| GST registration | Before charging the fee |
| A licence for the code (or a decision to keep it closed) | Before sharing the repo outside the team |
| Cyber insurance | Before the pilot handles real money |

## Checklist before the first real member

- [ ] Legal review of fiduciary role, the money flow and the call rules
- [ ] Consent call built, translated and recorded; notice version stored with each agreement
- [ ] Privacy notice published; grievance contact named
- [ ] Data processing agreements signed with every vendor
- [x] Withdrawal and erasure built and tested
- [ ] Retention job running (details of members who left without asking, old photos and call texts)
- [x] Account fields encrypted ([security](security.md))
- [x] Members confirmed 18 or over when added
