// Hand-written for the fields the screens read. The view endpoints return plain dicts, so OpenAPI
// has no response schemas to generate these from; keep them in step with api/main.py and dashboard.py.

export type Role = "admin" | "office_bearer" | "leader" | "viewer";

export interface Me {
  user: {
    id: number;
    name: string;
    role: Role;
    member_id: string | null;
    federation: { id: string; name: string } | null;
    must_change_password: boolean;
  };
  groups: { id: string; name: string; village: string }[];
  csrf: string;
}

export interface OrderSummary {
  id: number;
  buyer: string;
  product: string;
  quantity: number;
  due: string;
  status: string;
  groups: string[];
}

export interface Order {
  id: number;
  buyer: string;
  product: string;
  quantity: number;
  due: string;
  status: string;
  started_on: string | null;
  has_sample: boolean;
  price: number; // paise per piece
  value: number; // paise
  days_left: number;
}

export interface Stage {
  stage: string;
  step: string;
  who: string;
  asked?: number;
  answered?: number;
  handovers_missing?: string[];
}

export interface Vote {
  approvals: number;
  eligible: number;
}

export interface FedGroup {
  id: string;
  name: string;
  village: string;
  share: number;
  stage: Stage;
  passed: number;
  committed: number;
  made: number;
  short: number;
  delivery: { sent: number; accepted: number; closed: boolean } | null;
  advance: { advance: { paid?: string; reason?: string } | null };
  payout: {
    status: string;
    labour_pool_inr: string;
    group_fund_inr: string;
    members: number;
    paid_members: number;
    failed: { line: number; member: string; name?: string; reason: string }[];
    fund_payment: { status: string; reason?: string } | null;
    vote: Vote;
    short_inr?: string;
  } | null;
}

export interface FederationView {
  order: Order;
  day: string;
  groups: FedGroup[];
  fulfilment: { sent: number; accepted: number; rejected: number; outstanding: number; assigned: number; uncovered: number; reserve: number };
  reserve_plan: { pending: number };
  stage: { stage: string } | null;
  buyer: { paid: number; payments: { amount_inr: string; ref: string; day: string }[] };
}

export interface Statement {
  member: string;
  name: string;
  made: number;
  paid_pieces: number;
  share_inr: string;
  vote: string | null;
}

export interface LeaderView {
  order: Order;
  day: string;
  group: { id: string; name: string; village: string; share: number; leader_name: string };
  members: { id: string; name: string; made: number; assignment: { proposed: number; accepted: number; status: string } | null }[];
  stage: Stage;
  delivery: { sent: number; accepted: number; closed: boolean } | null;
  payout: {
    status: string;
    inr: { labour_pool: string; group_fund: string };
    statements: Statement[];
    vote: Vote;
  } | null;
}
