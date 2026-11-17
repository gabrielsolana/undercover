import type { ClaimSummary } from "../api";

export function claimSummary(
  changes: Partial<ClaimSummary> = {},
): ClaimSummary {
  return {
    claim_id: "CLM-1001",
    customer_name: "Maya Patel",
    claim_type: "trip_delay",
    summary: "Flight home canceled by the airline",
    amount_claimed: 420,
    submitted_on: "2026-06-24",
    status: "waiting",
    decision: null,
    payout: null,
    ...changes,
  };
}
