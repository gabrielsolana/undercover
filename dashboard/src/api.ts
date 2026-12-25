export type Status =
  | "waiting"
  | "in_progress"
  | "waiting_for_sign_off"
  | "decided"
  | "needs_handler";

export type Decision = "approve" | "decline" | "refer";

export type StepKind = "tool_call" | "tool_result" | "message" | "section_read";
export type WorkState = "to_do" | "in_progress" | "done" | "left_for_handler";
export type AgentProvider =
  "anthropic" | "openrouter-free" | "openrouter" | "ollama";
export type LaunchScope = "next" | "five" | "all";

export interface LaunchStatus {
  state: "idle" | "running" | "finished" | "stopped";
  message: string;
  busy: boolean;
}

export interface RunItem {
  claim_id: string;
  state: WorkState;
  attempts: number;
  outcome: string;
}

export interface QueueRun {
  run_id: string;
  state: "active" | "finished" | "interrupted";
  eligible: string[];
  target: number;
  items: RunItem[];
}

export interface Evidence {
  source: "wording" | "manual";
  section_id: number;
  title: string;
  version: string;
  text: string;
}

export interface ClaimSummary {
  claim_id: string;
  customer_name: string;
  claim_type: string;
  summary: string;
  amount_claimed: number;
  submitted_on: string;
  status: Status;
  decision: Decision | null;
  payout: number | null;
}

export interface Item {
  description: string;
  category: string;
  amount: number;
}

export interface ClaimDocument {
  name: string;
  type: string;
  content: string;
}

export interface Claim extends ClaimSummary {
  policy_id: string;
  customer_id: string;
  incident_date: string;
  incident_location: string;
  story: string;
  items: Item[];
  documents: ClaimDocument[];
  reason: string | null;
  policy_section: string | null;
  decided_at: string | null;
  paid_amount: number | null;
  paid_at: string | null;
  signed_off_by: string | null;
  signed_off_at: string | null;
  attention: string | null;
  calculation: string | null;
  manual_version: string | null;
}

export interface Step {
  step_id: number;
  kind: StepKind;
  text: string;
  created_at: string;
  attempt_id: string | null;
  evidence: Evidence | null;
}

export interface Policy {
  policy_id: string;
  plan: string;
  add_ons: string[];
  purchased_on: string;
  sold_through: string;
  trip: {
    destination: string;
    departs_on: string;
    returns_on: string;
    trip_cost: number;
  };
  travelers: string[];
}

export interface PreviousClaim {
  claim_id: string;
  filed_on: string;
  claim_type: string;
  summary: string;
  outcome: string;
  amount_paid: number;
}

export interface Customer {
  customer_id: string;
  name: string;
  customer_since: string;
  previous_claims: PreviousClaim[];
}

export interface Handler {
  handler_id: string;
  name: string;
  role: string;
  can_approve_over_limit: boolean;
}

export interface Instructions {
  queue: string;
  claim: string;
}

export class ApiError extends Error {
  constructor(
    readonly status: number,
    message: string,
  ) {
    super(message);
  }
}

export async function request(path: string, init?: RequestInit) {
  const response = await fetch(path, init);
  const body: unknown = await response.json();
  if (!response.ok) {
    const detail = (body as { detail?: unknown }).detail;
    throw new ApiError(
      response.status,
      typeof detail === "string" ? detail : response.statusText,
    );
  }
  return body;
}

export async function getLatestRun() {
  return (await request("/api/runs/latest")) as QueueRun | null;
}

export async function getLaunchStatus() {
  return (await request("/api/agent/launch")) as LaunchStatus;
}

export async function launchAgent(
  scope: LaunchScope,
  provider: AgentProvider,
  confirmPaid: boolean,
) {
  return (await request("/api/agent/launch", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ scope, provider, confirm_paid: confirmPaid }),
  })) as LaunchStatus;
}

export async function listClaims() {
  return (await request("/api/claims")) as ClaimSummary[];
}

export async function getClaim(claimId: string) {
  return (await request(`/api/claims/${claimId}`)) as Claim;
}

export async function listSteps(claimId: string) {
  return (await request(`/api/claims/${claimId}/steps`)) as Step[];
}

export async function getPolicy(policyId: string) {
  return (await request(`/api/policies/${policyId}`)) as Policy;
}

export async function getCustomer(customerId: string) {
  return (await request(`/api/customers/${customerId}`)) as Customer;
}

export async function listHandlers() {
  return (await request("/api/handlers")) as Handler[];
}

export async function getInstructions() {
  return (await request("/api/instructions")) as Instructions;
}

export async function signOff(claimId: string, handlerId: string) {
  return (await request(`/api/claims/${claimId}/sign-off`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ handler_id: handlerId }),
  })) as Claim;
}
