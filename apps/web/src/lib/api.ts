/** Typed client for the HAFIZAL-GHIDHA API (same origin; session cookie + CSRF header). */

export type Me = {
  email: string;
  name: string;
  picture: string;
  roles: string[];
  permissions: string[];
  tenant_id: string;
  method: string;
};

export type AuthConfig = {
  entra: { client_id: string; authority: string } | null;
  dev_sign_in: boolean;
  /** Entra External ID: people can create their own account. */
  sign_up?: boolean;
};

export type UsagePeriod = { used: number; limit: number; remaining: number; resets_at: number };
export type Usage = { daily: UsagePeriod; monthly: UsagePeriod };

export type Passage = { key: string; title: string; url?: string | null };

export type AnswerOutcome = "answered" | "needs_review" | "refused" | "failed";

export type AnswerRecord = {
  request_id: string;
  correlation_id: string;
  outcome: AnswerOutcome;
  answer: string;
  language: "en" | "ar" | null;
  notices: string[];
  citations: string[];
  passages: Passage[];
  route: { tier: string; reasons: string[] } | null;
  corpus_version: string | null;
  cache_hit: string | null;
  cost_usd: number;
  tokens: number;
  ttft_ms: number | null;
  total_ms: number;
  question?: string;
};

export type ShipmentOutcome = "accept" | "hold" | "reject" | "insufficient_data";
export type Checkpoint = "H1" | "H2" | "H3" | "H4";

export type Finding = { rule_id: string; outcome: ShipmentOutcome; detail: string };
export type Assessment = {
  outcome: ShipmentOutcome;
  rule_ids: string[];
  findings: Finding[];
  peak_c: number | null;
  minutes_out_of_range: number | null;
  shelf_life_fraction: number | null;
  thresholds_signed_off: boolean;
  engine_version: string;
  evidence_hash: string;
};
export type MemoPoint = { text_en: string; text_ar: string; citations: string[] };
export type Memo = {
  summary_en: string;
  summary_ar: string;
  points: MemoPoint[];
  generated_by?: string;
  outcome?: ShipmentOutcome;
  sources?: string[];
};
export type Verification = { round: number; passed: boolean; reasons: string[]; unknown: string[]; faithfulness?: number };
export type HumanAction = {
  checkpoint: Checkpoint;
  by: string | null;
  action: string;
  reason?: string | null;
  new_outcome?: ShipmentOutcome | null;
  changes?: Record<string, unknown>;
  at: string;
};
export type Pending = {
  checkpoint: Checkpoint;
  error?: string | null;
  // H1
  low_confidence?: string[];
  conflicts?: string[];
  facts?: Record<string, unknown>;
  // H2
  questions?: string[];
  outcome_if_unanswered?: ShipmentOutcome;
  // H3 / H4
  outcome?: ShipmentOutcome;
  memo?: Memo;
  verification?: Verification;
  thresholds_signed_off?: boolean;
  reasons?: string[];
  h3?: { action: string; by: string; reason?: string; new_outcome?: ShipmentOutcome } | null;
};
export type FinalRecord = {
  case_id: string;
  outcome: ShipmentOutcome;
  outcome_source: string;
  rules_outcome: ShipmentOutcome;
  rule_ids: string[];
  approved_by: string;
  signed_off_by?: string | null;
  memo: Memo;
  audit_hash: string;
  engine_version?: string;
  graph_version?: string;
  [k: string]: unknown;
};
export type CaseView = {
  case_id: string;
  stage: string | null;
  pending: Pending | null;
  assessment: Assessment | null;
  final: FinalRecord | null;
  human_actions: HumanAction[];
  verdicts: Verification[];
  rounds: number | null;
};
export type CaseSummary = {
  case_id: string;
  created_by: string | null;
  created_at: number | null;
  stage: string | null;
  checkpoint: Checkpoint | null;
  outcome: ShipmentOutcome | null;
  final: boolean;
};
export type EvidenceKind = "logger_csv" | "manifest" | "note" | "health_certificate" | "halal_certificate";
export type EvidenceFile = { name: string; kind: EvidenceKind; text: string };

export type Product = {
  id: string;
  name_en: string;
  name_ar: string;
  regime: string;
  min_c: number;
  max_c: number;
  required_evidence: string[];
};
export type Reading = { at: string; temp_c: number | null };
export type Shipment = {
  product: string;
  jurisdiction: string;
  readings: Reading[];
  production_date: string;
  expiry_date: string;
  arrival_date: string;
  documents: string[];
};
export type SimulateResult = { shipment: Shipment; assessment: Assessment };

export type Account = {
  email: string;
  name: string;
  picture: string;
  roles: string[];
  disabled: boolean;
  created_at: number;
  last_login_at: number | null;
  updated_by: string | null;
  config_admin: boolean;
  self_registered?: boolean;
  /** The account's own overrides; null = the default. */
  token_limit_daily?: number | null;
  token_limit_monthly?: number | null;
  /** The limits in force (override or default) and this period's usage. */
  limits?: { daily: number; monthly: number };
  default_limits?: { daily: number; monthly: number };
  usage?: Usage;
};
export type AccountUpdate = {
  roles?: string[];
  disabled?: boolean;
  token_limit_daily?: number | null;
  token_limit_monthly?: number | null;
};
export type RoleInfo = { id: string; permissions: string[] };

export type ReviewQueue = {
  answers: AnswerRecord[];
  cases: { case_id: string; checkpoint: Checkpoint; stage: string }[];
};

export class ApiError extends Error {
  status: number;
  code: string;
  correlationId?: string;
  /** Extra fields of the error body, e.g. period and resets_at for token_limit. */
  details: Record<string, unknown>;
  constructor(status: number, code: string, message: string, correlationId?: string, details: Record<string, unknown> = {}) {
    super(message);
    this.status = status;
    this.code = code;
    this.correlationId = correlationId;
    this.details = details;
  }
}

let onUnauthorized: (() => void) | null = null;
export function setUnauthorizedHandler(fn: () => void) {
  onUnauthorized = fn;
}

async function toError(res: Response): Promise<ApiError> {
  try {
    const body = await res.json();
    const e = body?.error ?? {};
    return new ApiError(res.status, e.code ?? "error", e.message ?? res.statusText, e.correlation_id, e);
  } catch {
    return new ApiError(res.status, "error", res.statusText);
  }
}

export async function request<T>(method: string, path: string, body?: unknown, extra?: Record<string, string>): Promise<T> {
  const headers: Record<string, string> = { accept: "application/json", ...extra };
  if (body !== undefined) headers["content-type"] = "application/json";
  if (method !== "GET") headers["x-ghidha-csrf"] = "1";
  const res = await fetch(path, {
    method,
    headers,
    credentials: "same-origin",
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (res.status === 401 && !path.startsWith("/auth/")) onUnauthorized?.();
  if (!res.ok) throw await toError(res);
  if (res.status === 204) return undefined as T;
  return (await res.json()) as T;
}

export const api = {
  authConfig: () => request<AuthConfig>("GET", "/auth/config"),
  me: () => request<Me>("GET", "/auth/me"),
  signInEntra: (id_token: string) => request<Me>("POST", "/auth/entra", { id_token }),
  signInDev: (email: string, name: string) => request<Me>("POST", "/auth/dev", { email, name }),
  signOut: () => request<void>("POST", "/auth/logout"),
  myUsage: () => request<Usage>("GET", "/me/usage"),

  cases: () => request<CaseSummary[]>("GET", "/cases"),
  getCase: (id: string) => request<CaseView>("GET", `/cases/${encodeURIComponent(id)}`),
  createCase: (files: EvidenceFile[], idempotencyKey: string) =>
    request<CaseView>("POST", "/cases", { files }, { "idempotency-key": idempotencyKey }),
  resumeCase: (id: string, checkpoint: Checkpoint, payload: Record<string, unknown>) =>
    request<CaseView>("POST", `/cases/${encodeURIComponent(id)}/resume`, { checkpoint, payload }),

  catalog: () => request<Product[]>("GET", "/simulate/catalog"),
  simulate: (product: string, jurisdiction: string, fault: string, seed: number) =>
    request<SimulateResult>("POST", "/simulate", { product, jurisdiction, fault, seed }),

  reviewQueue: () => request<ReviewQueue>("GET", "/review-queue"),
  reviewAnswer: (id: string, body: Record<string, unknown>) =>
    request<unknown>("POST", `/review/answers/${encodeURIComponent(id)}`, body),
  feedback: (request_id: string, rating: "up" | "down", reason?: string) =>
    request<void>("POST", "/feedback", { request_id, rating, reason: reason || null }),

  users: () => request<Account[]>("GET", "/admin/users"),
  roles: () => request<RoleInfo[]>("GET", "/admin/roles"),
  invite: (email: string, roles: string[]) => request<Account>("POST", "/admin/users", { email, roles }),
  updateUser: (email: string, body: AccountUpdate) =>
    request<Account>("PUT", `/admin/users/${encodeURIComponent(email)}`, body),
};

/** POST /ask is a server-sent event stream over a POST body, so EventSource cannot be used. */
export type AskEvent =
  | { event: "meta"; data: { request_id: string; correlation_id: string } }
  | { event: "passages"; data: { passages: Passage[] } }
  | { event: "token"; data: { text: string } }
  | { event: "reset"; data: { reason: string } }
  | { event: "final"; data: { outcome: AnswerOutcome } }
  | { event: "answer"; data: AnswerRecord };

export async function streamAsk(
  question: string,
  sessionId: string,
  onEvent: (e: AskEvent) => void,
  signal: AbortSignal,
): Promise<void> {
  const res = await fetch("/ask", {
    method: "POST",
    credentials: "same-origin",
    headers: { "content-type": "application/json", accept: "text/event-stream", "x-ghidha-csrf": "1" },
    body: JSON.stringify({ question, session_id: sessionId }),
    signal,
  });
  if (res.status === 401) onUnauthorized?.();
  if (!res.ok || !res.body) throw await toError(res);
  const reader = res.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += value.replace(/\r\n/g, "\n");
    let cut: number;
    while ((cut = buffer.indexOf("\n\n")) >= 0) {
      const frame = buffer.slice(0, cut);
      buffer = buffer.slice(cut + 2);
      let name = "message";
      const data: string[] = [];
      for (const line of frame.split("\n")) {
        if (line.startsWith("event:")) name = line.slice(6).trim();
        else if (line.startsWith("data:")) data.push(line.slice(5).replace(/^ /, ""));
      }
      if (!data.length) continue;
      try {
        onEvent({ event: name, data: JSON.parse(data.join("\n")) } as AskEvent);
      } catch {
        /* ignore keep-alives and malformed frames */
      }
    }
  }
}

/** Tell usage displays to refresh after something spent tokens. */
export const USAGE_CHANGED = "ghidha:usage-changed";
export function announceUsageChanged() {
  window.dispatchEvent(new Event(USAGE_CHANGED));
}
