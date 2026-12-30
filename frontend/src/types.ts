// Hand-written for the fields the screens read. The view endpoints return plain dicts, so OpenAPI
// has no response schemas to generate these from; keep them in step with dashboard.py, payouts.py,
// advances.py, alerts.py and fulfilment.py.

export type Role = "admin" | "office_bearer" | "leader" | "viewer";

export interface Me {
  calls: boolean; // whether members are phoned; if not, the leader asks and records
  user: {
    id: number;
    name: string;
    phone: string;
    role: Role;
    member_id: string | null;
    federation: { id: string; name: string } | null;
    must_change_password: boolean;
  };
  groups: { id: string; name: string; village: string }[];
  csrf: string;
  demo?: boolean;
  ring_real?: boolean;
}

export interface OrderSummary {
  id: number;
  buyer: string;
  product: string;
  quantity: number;
  due: string;
  status: string;
  round: number; // 1, or 2 and up for a later round of the same buyer's order
  groups: string[];
}

export interface Order {
  id: number;
  federation: string;
  buyer: string;
  product: string;
  quantity: number;
  due: string;
  trade: string | null;
  trade_label: string | null;
  status: string;
  started_on: string | null;
  last_work_day: string | null;
  has_sample: boolean;
  reserve: number;
  price: number; // paise per piece
  value: number; // paise
  days_left: number | null; // working days
  price_inr: string;
  round: number;
  cancelled: boolean;
  checked: boolean; // the federation buys the material, and work is checked at each step
}

/** Material as the office sees it (materials.federation_view). Amounts are whole units; per_piece is in thousandths. */
export interface FedMaterial {
  id: number; name: string; unit: string; per_piece: number; waste_bp: number; need: number; stock: number; to_buy: number; short: boolean;
  bought: { amount: number; good: number; cost: number; supplier: string; at: string }[];
  groups: { id: string; name: string; need: number; short: number; suggest: number; sent: number; good: number; coming: number; returned: number; problem: string | null }[];
}
export interface LeaderMaterialItem {
  id: number; name: string; unit: string; need: number; good: number; left: number; handed: number; faulty: number; returned: number;
  members: Record<string, number>; suggest: Record<string, number>; expect_left: number | null; arriving: { id: number; amount: number; at: string }[];
}

/** The federation's look at a group's pieces before they are sent (inspection.dispatch_view). */
export interface Dispatch {
  state: "check" | "fixing" | "ok"; lot: number; look_at: number;
  last: { looked_at: number; faulty: number; ok: boolean; note: string | null; whose: { name: string; pieces: number }[] } | null;
}
export interface BuyerReport { id: number; pieces: number; reason: string; label: string | null; whose: string | null; photo: boolean; at: string; answer: string | null }

/** The buyer's money over every round, in paise (family.money). */
export interface Money { for_accepted: number; deducted: number; kept: number; paid: number; balance: number; owed_back: number }

/** An order among its rounds, and how it was cancelled (family.view). */
export interface Family {
  round: number;
  of: number;
  rounds: { id: number; quantity: number; due: string; status: string }[];
  missing: number;
  can_open: boolean;
  can_cancel: boolean;
  cancelled: { at: string; by: "buyer" | "federation"; reason: string; kept: number; settled: boolean } | null;
  money: Money;
}

export interface Stage {
  stage: string;
  step: string;
  who: string;
  asked?: number;
  answered?: number;
  handovers_missing?: string[];
  lost_inr?: string;
}

export interface Vote {
  approvals: number;
  eligible: number;
  disputes?: unknown[];
}

export interface Advance {
  cap: number;
  cap_inr: string;
  can_offer: boolean;
  advance: {
    amount_inr: string;
    status: string; // offered, accepted, declined
    paid: string | null; // processed, failed, ...
    to: string | null;
    reason: string | null;
    repaid_inr: string | null;
    outstanding_inr: string | null;
  } | null;
}

export interface SharedAccount {
  member: string;
  name: string;
  shared_with: string[];
  shared_allowed: boolean;
}

export interface FedGroup {
  id: string;
  name: string;
  village: string;
  share: number;
  capacity: number;
  stage: Stage;
  handed_in: number;
  passed: number;
  committed: number;
  made: number;
  expected: number;
  short: number;
  behind: string[];
  shared_accounts: SharedAccount[];
  delivery: { sent: number; accepted: number; closed: boolean } | null;
  advance: Advance;
  deducted_inr: string;
  dispatch: Dispatch | null;
  bundles: { member: string; name: string; label: string; passed: number }[];
  payout: {
    status: string;
    received_inr: string;
    labour_pool_inr: string;
    group_fund_inr: string;
    members: number;
    paid_members: number;
    failed: { line: number; member: string; name?: string; reason: string; proposed?: string | null }[];
    fund_payment: { status: string; reason?: string } | null;
    by_hand: boolean;
    to_pay: HandPayment[];
    paid_by_hand: HandPayment[];
    in_person: string[];
    vote: Vote;
    short_inr: string | null;
  } | null;
}

export interface Quote {
  labour_per_piece: number;
  overhead_per_piece: number;
  cost_per_piece: number;
  floor_price_per_piece: number;
  buyer_price_per_piece: number;
  gap_per_piece: number;
  gap_total: number;
  daily_wage: number;
  material_per_piece: number;
  below_cost: boolean;
  below_floor: boolean;
}

export interface ReserveOffer { group: string; member: string; reserve_pieces: number; pieces: number }

export interface FederationView {
  order: Order;
  day: string;
  groups: FedGroup[];
  steps: string[];
  fulfilment: { sent: number; accepted: number; rejected: number; outstanding: number; assigned: number; uncovered: number; reserve: number };
  reserve_plan: { day: string; revision: number; pending: number; pending_ids: number[]; offers: ReserveOffer[] };
  stage: { stage: string; step: string } | null;
  quote: Quote | null;
  split: { unplaced: number; reserve: number; days: number; notes: string[]; left_out: { id: string; name: string }[] } | null;
  family: Family;
  material: {
    items: FedMaterial[]; units: string[]; pieces: number; spent: number; planned: number; can_buy: boolean; waits: boolean;
    list_it: boolean; buy: boolean; send: string[]; // what the office has to do next
  } | null;
  reports: BuyerReport[];
  buyer: Money & { paid_inr: string; payments: { amount_inr: string; ref: string; day: string; refund: boolean }[] };
  calls_tonight: Record<string, number>;
  unreached: { member: string; flow: string }[];
  leaders_unreached: { member: string; group: string }[];
}

export interface Statement {
  member: string;
  name: string | null;
  made: number;
  paid_pieces: number;
  share_inr: string;
  line: number;
  heard: boolean;
  vote: string | null; // approve, dispute
  in_person: boolean; // she voted on a signed-in phone, not on a call
  payment: { status: string; method: string; to: string; reason?: string | null; by_hand: boolean; ref: string | null } | null;
}

/** A payment the federation makes itself. No name: the group fund. */
export interface HandPayment { id: number; member: string | null; name: string | null; amount_inr: string; method: string; to: string; ref: string | null }

export interface Call { flow: string; ref: number | null; pieces?: number; giver?: string | null }

/** What can be moved off a member, and who could be asked (moves.options). */
export interface MoveOptions {
  member: string; name: string; left: number;
  offers: { id: number; to: string; name: string; pieces: number }[];
  people: { id: string; name: string; has: number; room: number; declined: boolean; suggest: number }[];
}

export interface LeaderMember {
  id: string;
  name: string;
  language: string;
  is_leader: boolean;
  assignment: { id: number; proposed: number; accepted: number | null; status: string; capacity: number } | null;
  made: number;
  expected: number | null;
  short: number;
  made_today: number | null;
  away: { reason: string; days: number; start: string } | null;
  call_tonight: { status: string; attempt: number; note: string | null } | null;
  unreached: boolean;
  handed_in: { handed_in: number; passed: number; material_faults: number } | null;
  pieces: { first: "passed" | "rework" | "waiting" | null; open: boolean; note: string | null; midway_due: boolean; label: string } | null;
  pin_locked: boolean;
  account: { to: string | null; proposed: string | null; proposed_by_leader: boolean; shared_with: string[]; shared_allowed: boolean; proposed_shared_with?: string[] };
  calls: Call[];
}

export interface Notice {
  kind: "away" | "behind" | "caught_up" | "unreached";
  key: string;
  member: string;
  name: string;
  start?: string;
  days?: number;
  reason?: string;
  short?: number;
  day?: string;
}

export interface LeaderView {
  order: Order;
  day: string;
  group: { id: string; name: string; village: string; leader: string; leader_name: string | null; share: number };
  uncovered: number; // good pieces of the share that no member has
  members: LeaderMember[];
  photos: { id: number; member: string; name: string | null; flags: { area?: string; detail: string }[] }[];
  payout: {
    status: string; // draft, voting, approved, paid
    inr: { received: string; material: string; overhead: string; group_fund: string; labour_pool: string };
    deductions: { amount_inr: string; reason: string }[];
    statements: Statement[];
    vote: Vote;
  } | null;
  not_told: Notice[];
  advance: Advance;
  stage: Stage;
  steps: string[];
  delivery: { sent: number; accepted: number; day: string; closed: boolean } | null;
  material: { items: LeaderMaterialItem[]; enough: boolean } | null;
  dispatch: Dispatch | null;
}

export interface GroupRow {
  id: string;
  name: string;
  village: string;
  leader: string | null;
  members: number;
  pending: number;
  trades: string[];
  federation: string;
}

export interface Trade { id: string; label: string }
export interface Federation { id: string; name: string }

export interface Account {
  id: number;
  name: string;
  phone: string;
  role: Role;
  active: boolean;
  locked: boolean;
  must_change_password: boolean;
}

export interface Sheet {
  product: string; quantity: number; due: string; details: Record<string, string>; must: string[]; reject: string[];
  price?: number; total?: number; deposit?: number; deposit_bp?: number; balance_days?: number; transport?: string; samples?: string;
  sample_rounds?: number; defect_days?: number; tax?: string; help?: string; open?: string[];
}

/** What the buyer agreed to, their sample, and each group's copy (briefing.py). */
export interface Brief {
  request: number | null; // null: the federation typed the order in, so nothing waits for a sample
  sheet: Sheet;
  sample_by: string | null;
  photos: number;
  allowed: number; // samples the buyer has agreed to
  extra_ask: string | null; // one more has been asked for; the buyer hasn't answered
  rounds: { round: number; by_hand: boolean; note: string | null; sent_at: string; approved: boolean | null; answer: string | null }[];
  groups: { id: string; name: string; holds: string | null; sent_at: string | null; received_at: string | null; understood_at: string | null;
    question: string | null; answer: string | null }[];
}

export interface BuyerRequest {
  id: number; status: string; product: string; trade: string; trade_label: string; quantity: number; target_price: number | null; due: string;
  details: Record<string, string>; state: string; district: string; place: string | null; sample: string; created_at: string; reason: string | null;
  photos: number; order_id: number | null; federation_id: string | null; contact: string | null; organisation: string | null; phone: string | null;
  email: string | null; kind: string; heard: string | null; preferred: string | null; called_at: string | null; call_note: string | null; slow: boolean;
  offers: { version: number; sheet: Sheet; created_at: string; expires_at: string; expired: boolean; agreed_at: string | null; material: number; overhead: number; wage: number }[];
  check?: { days: number; lead_days: number; total: number; enough: boolean; pieces_a_day: number | null; others: { requests: number; pieces: number };
    groups: { id: string; name: string; village: string; members: number; pieces: number; orders: number[] }[] } | null;
}

export interface FederationRow {
  id: string; name: string; state: string | null; district: string | null; serves: string[]; listed: boolean; paused: boolean; groups: number; members: number;
}

/** One line of "What happened today": India time, the group it is about (none for the whole order), a sentence. */
export interface TodayItem {
  at: string;
  group: string | null;
  text: string;
}
