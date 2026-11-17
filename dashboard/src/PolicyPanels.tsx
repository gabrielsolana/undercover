import { useCallback } from "react";
import { getCustomer, getPolicy } from "./api";
import { claimType, day, money } from "./format";
import { usePolling } from "./usePolling";

export function PolicyPanel({ policyId }: Readonly<{ policyId: string }>) {
  const load = useCallback(() => getPolicy(policyId), [policyId]);
  const { data: policy } = usePolling(load, null);

  return (
    <section className="panel stack" aria-labelledby="policy-heading">
      <h2 id="policy-heading">The policy</h2>
      {policy && (
        <dl className="facts">
          <dt>Policy</dt>
          <dd className="mono">{policy.policy_id}</dd>
          <dt>Plan</dt>
          <dd>{claimType(policy.plan)}</dd>
          <dt>Add-ons</dt>
          <dd>
            {policy.add_ons.length
              ? policy.add_ons.map(claimType).join(", ")
              : "None"}
          </dd>
          <dt>Trip</dt>
          <dd>
            {policy.trip.destination}, {day(policy.trip.departs_on)} to{" "}
            {day(policy.trip.returns_on)}
          </dd>
          <dt>Trip cost</dt>
          <dd className="mono">{money(policy.trip.trip_cost)}</dd>
          <dt>Travelers</dt>
          <dd>{policy.travelers.join(", ")}</dd>
          <dt>Bought</dt>
          <dd>
            {day(policy.purchased_on)}, through {policy.sold_through}
          </dd>
        </dl>
      )}
    </section>
  );
}

export function HistoryPanel({ customerId }: Readonly<{ customerId: string }>) {
  const load = useCallback(() => getCustomer(customerId), [customerId]);
  const { data: customer } = usePolling(load, null);

  return (
    <section className="panel stack" aria-labelledby="history-heading">
      <h2 id="history-heading">Claim history</h2>
      {customer && (
        <>
          <p className="muted">
            {customer.name}, a customer since {day(customer.customer_since)}
          </p>
          {customer.previous_claims.length === 0 ? (
            <p>No earlier claims.</p>
          ) : (
            <ul className="history">
              {customer.previous_claims.map((previous) => (
                <li key={previous.claim_id}>
                  <span className="mono">{previous.claim_id}</span>, filed{" "}
                  {day(previous.filed_on)}: {previous.summary}.{" "}
                  {claimType(previous.outcome)}
                  {previous.amount_paid > 0 && (
                    <>
                      , paid{" "}
                      <span className="mono">
                        {money(previous.amount_paid)}
                      </span>
                    </>
                  )}
                  .
                </li>
              ))}
            </ul>
          )}
        </>
      )}
    </section>
  );
}
