import { AgentLaunchPanel } from "./AgentLaunchPanel";
import { listClaims } from "./api";
import { DecisionBadge, StatusBadge } from "./Badges";
import { STATUSES, claimType, money } from "./format";
import { RunPanel } from "./RunPanel";
import { usePolling } from "./usePolling";

export function QueuePage() {
  const { data: claims, error } = usePolling(listClaims, 2000);
  const failed = error !== undefined;

  return (
    <>
      <AgentLaunchPanel
        hasWaiting={
          claims?.some((claim) => claim.status === "waiting") ?? false
        }
      />
      <div className="page-title">
        <h1>Claims queue</h1>
        <p className="muted">
          Every claim and where it stands. The page updates as the agent works.
        </p>
      </div>
      <RunPanel />
      {failed && <p className="alert">The backend is not responding.</p>}
      {claims && (
        <>
          <section className="counts" aria-label="Claims by state">
            {STATUSES.map((status) => (
              <div className="panel count" key={status}>
                <span className="count-number">
                  {claims.filter((claim) => claim.status === status).length}
                </span>
                <span>
                  <StatusBadge status={status} />
                </span>
              </div>
            ))}
          </section>
          <section className="panel table-panel">
            <table className="queue-table">
              <caption className="muted">
                {claims.length} claims, in order
              </caption>
              <thead>
                <tr>
                  <th>Claim</th>
                  <th>Customer</th>
                  <th>Type</th>
                  <th>Summary</th>
                  <th className="amount">Claimed</th>
                  <th>State</th>
                  <th>Decision</th>
                </tr>
              </thead>
              <tbody>
                {claims.map((claim) => (
                  <tr key={claim.claim_id}>
                    <td className="cell-claim">
                      <a
                        className="claim-link mono"
                        href={`/claims/${claim.claim_id}`}
                      >
                        {claim.claim_id}
                      </a>
                    </td>
                    <td className="cell-customer">{claim.customer_name}</td>
                    <td className="cell-type">{claimType(claim.claim_type)}</td>
                    <td className="cell-summary">{claim.summary}</td>
                    <td className="amount mono cell-amount">
                      {money(claim.amount_claimed)}
                    </td>
                    <td className="cell-state">
                      <StatusBadge status={claim.status} />
                    </td>
                    <td className="cell-decision">
                      {claim.decision && (
                        <>
                          <DecisionBadge decision={claim.decision} />{" "}
                          {claim.decision === "approve" &&
                            claim.payout !== null && (
                              <span className="mono">
                                {money(claim.payout)}
                              </span>
                            )}
                        </>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </section>
        </>
      )}
      {!claims && !failed && <p className="muted">Loading the queue.</p>}
    </>
  );
}
