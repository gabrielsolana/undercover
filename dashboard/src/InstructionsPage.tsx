import { getInstructions } from "./api";
import { usePolling } from "./usePolling";

export function InstructionsPage() {
  const { data, error } = usePolling(getInstructions, null);

  return (
    <>
      <div className="page-title">
        <h1>Agent instructions</h1>
        <p className="muted">
          The queue planner and claim worker prompts. Read only.
        </p>
      </div>
      {error !== undefined && (
        <p className="alert">The backend is not responding.</p>
      )}
      {data && (
        <div className="stack">
          <section className="panel" aria-labelledby="queue-prompt-title">
            <h2 id="queue-prompt-title">Queue planner</h2>
            <pre className="instructions">{data.queue}</pre>
          </section>
          <section className="panel" aria-labelledby="claim-prompt-title">
            <h2 id="claim-prompt-title">Claim worker</h2>
            <pre className="instructions">{data.claim}</pre>
          </section>
        </div>
      )}
    </>
  );
}
