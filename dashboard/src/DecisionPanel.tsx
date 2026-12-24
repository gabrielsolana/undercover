import { type SubmitEvent, useState } from "react";
import { type Claim, type Handler, listHandlers, signOff } from "./api";
import { DecisionBadge } from "./Badges";
import { moment, money } from "./format";
import { usePolling } from "./usePolling";

interface Props {
  claim: Claim;
  onSignedOff: () => void;
}

export function DecisionPanel({ claim, onSignedOff }: Readonly<Props>) {
  const { data: handlers } = usePolling(listHandlers, null);

  return (
    <section className="panel stack" aria-labelledby="decision-heading">
      <h2 id="decision-heading">The agent's decision</h2>
      {claim.attention && <p className="notice">{claim.attention}</p>}
      {claim.decision === null ? (
        <p className="muted">{pendingDecision(claim.status)}</p>
      ) : (
        <>
          <p className="decision-line">
            <DecisionBadge decision={claim.decision} />
            {claim.decision === "approve" && (
              <span className="payout mono">{money(claim.payout ?? 0)}</span>
            )}
          </p>
          <p>{claim.reason}</p>
          <p className="muted">Policy wording: {claim.policy_section}</p>
          {claim.manual_version && (
            <p className="muted">
              Claims manual: version {claim.manual_version}
            </p>
          )}
          {claim.calculation && (
            <p className="calculation">Calculation: {claim.calculation}</p>
          )}
          <Payment claim={claim} handlers={handlers ?? []} />
          {claim.status === "waiting_for_sign_off" && handlers && (
            <SignOffForm
              claim={claim}
              handlers={handlers}
              onSignedOff={onSignedOff}
            />
          )}
        </>
      )}
    </section>
  );
}

function pendingDecision(status: Claim["status"]) {
  if (status === "needs_handler")
    return "No decision recorded. This claim needs a handler.";
  if (status === "in_progress") return "The agent is working on this claim.";
  return "The agent hasn't worked this claim yet.";
}

function Payment({
  claim,
  handlers,
}: Readonly<{ claim: Claim; handlers: Handler[] }>) {
  if (claim.decision !== "approve") {
    return <p className="muted">Nothing to pay.</p>;
  }
  if (claim.status === "waiting_for_sign_off") {
    return (
      <p className="notice">
        Not paid. The payout is over the approval limit, so it waits for a
        handler's sign-off.
      </p>
    );
  }
  if (claim.paid_amount === null || claim.paid_at === null) {
    return <p className="muted">Not paid yet.</p>;
  }
  const signer = handlers.find(
    (handler) => handler.handler_id === claim.signed_off_by,
  );
  return (
    <p className="paid">
      Paid <span className="mono">{money(claim.paid_amount)}</span> on{" "}
      {moment(claim.paid_at)}.
      {claim.signed_off_by && (
        <> Signed off by {signer?.name ?? claim.signed_off_by}.</>
      )}
    </p>
  );
}

function SignOffForm({
  claim,
  handlers,
  onSignedOff,
}: Readonly<Props & { handlers: Handler[] }>) {
  const eligible = handlers.filter((handler) => handler.can_approve_over_limit);
  const [handlerId, setHandlerId] = useState(eligible.at(0)?.handler_id ?? "");
  const [sending, setSending] = useState(false);
  const [problem, setProblem] = useState<string>();

  async function submit(event: SubmitEvent<HTMLFormElement>) {
    event.preventDefault();
    setSending(true);
    try {
      await signOff(claim.claim_id, handlerId);
      onSignedOff();
    } catch (error) {
      setProblem(error instanceof Error ? error.message : String(error));
    } finally {
      setSending(false);
    }
  }

  return (
    <form className="sign-off" onSubmit={(event) => void submit(event)}>
      <label>
        Handler
        <select
          value={handlerId}
          onChange={(event) => {
            setHandlerId(event.target.value);
          }}
        >
          {eligible.map((handler) => (
            <option key={handler.handler_id} value={handler.handler_id}>
              {handler.name}
            </option>
          ))}
        </select>
      </label>
      <button type="submit" disabled={sending}>
        Sign off and pay {money(claim.payout ?? 0)}
      </button>
      {problem && (
        <p className="alert" role="alert">
          {problem}
        </p>
      )}
    </form>
  );
}
