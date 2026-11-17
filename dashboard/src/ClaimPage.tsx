import { useCallback } from "react";
import { ApiError, getClaim, listSteps } from "./api";
import { StatusBadge } from "./Badges";
import { ClaimDetails } from "./ClaimDetails";
import { DecisionPanel } from "./DecisionPanel";
import { claimType, day } from "./format";
import { HistoryPanel, PolicyPanel } from "./PolicyPanels";
import { StepsPanel } from "./StepsPanel";
import { usePolling } from "./usePolling";

export function ClaimPage({ claimId }: Readonly<{ claimId: string }>) {
  const load = useCallback(
    () => Promise.all([getClaim(claimId), listSteps(claimId)]),
    [claimId],
  );
  const { data, error, reload } = usePolling(load, 1000);

  if (error instanceof ApiError && error.status === 404) {
    return (
      <div className="page-title">
        <h1>Claim not found</h1>
        <p>
          There is no claim {claimId}. <a href="/">Back to the queue</a>
        </p>
      </div>
    );
  }
  const alert = error !== undefined && (
    <p className="alert">The backend is not responding.</p>
  );
  if (!data) return alert || <p className="muted">Loading the claim.</p>;

  const [claim, steps] = data;
  return (
    <>
      <div className="page-title">
        <p>
          <a href="/">Back to the queue</a>
        </p>
        <h1 className="claim-title">
          <span className="mono">{claim.claim_id}</span>{" "}
          <StatusBadge status={claim.status} />
        </h1>
        <p className="lede">{claim.summary}</p>
        <p className="muted">
          {claim.customer_name} · {claimType(claim.claim_type)} · submitted{" "}
          {day(claim.submitted_on)} · incident on {day(claim.incident_date)} in{" "}
          {claim.incident_location}
        </p>
      </div>
      {alert}
      <div className="claim-layout">
        <div className="column">
          <DecisionPanel claim={claim} onSignedOff={reload} />
          <ClaimDetails claim={claim} />
        </div>
        <div className="column">
          <StepsPanel steps={steps} status={claim.status} />
          <PolicyPanel policyId={claim.policy_id} />
          <HistoryPanel customerId={claim.customer_id} />
        </div>
      </div>
    </>
  );
}
