import { getInstructions } from "./api";
import { usePolling } from "./usePolling";

export function InstructionsPage() {
  const { data, error } = usePolling(getInstructions, null);

  return (
    <>
      <div className="page-title">
        <h1>Agent instructions</h1>
        <p className="muted">
          What the UnderCover Agent works from on every claim, ending with the
          policy wording. Read only.
        </p>
      </div>
      {error !== undefined && (
        <p className="alert">The backend is not responding.</p>
      )}
      {data && (
        <section className="panel" aria-label="The agent's instructions">
          <pre className="instructions">{data.instructions}</pre>
        </section>
      )}
    </>
  );
}
