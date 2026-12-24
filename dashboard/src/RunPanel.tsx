import {
  getLatestRun,
  type QueueRun,
  type RunItem,
  type WorkState,
} from "./api";
import { usePolling } from "./usePolling";

const WORK_LABELS: Record<WorkState, string> = {
  to_do: "To do",
  in_progress: "In progress",
  done: "Done",
  left_for_handler: "Left for handler",
};

const RUN_LABELS: Record<QueueRun["state"], string> = {
  active: "Running",
  finished: "Finished",
  interrupted: "Interrupted",
};

function Item({ item }: Readonly<{ item: RunItem }>) {
  return (
    <li>
      <div className="run-item">
        <a className="claim-link mono" href={`/claims/${item.claim_id}`}>
          {item.claim_id}
        </a>
        <span className={`badge work-${item.state}`}>
          {WORK_LABELS[item.state]}
        </span>
        {item.attempts > 0 && (
          <span className="muted">
            {item.state === "to_do"
              ? "Retry pending"
              : `Attempt ${String(item.attempts)}`}
          </span>
        )}
        {item.outcome && <span className="muted">{item.outcome}</span>}
      </div>
    </li>
  );
}

function Progress({ run }: Readonly<{ run: QueueRun }>) {
  const done = run.items.filter((item) => item.state === "done").length;
  const handedOff = run.items.filter(
    (item) => item.state === "left_for_handler",
  ).length;
  return (
    <>
      <div className="run-meta">
        <strong>{RUN_LABELS[run.state]}</strong>
        <span>
          {done + handedOff} of {run.target} worked
        </span>
        <span className="muted">{handedOff} left for a handler</span>
      </div>
      {run.items.length ? (
        <ol className="run-list" aria-label="Run to-do list">
          {run.items.map((item) => (
            <Item key={item.claim_id} item={item} />
          ))}
        </ol>
      ) : (
        <p className="muted">
          {run.target
            ? "The agent hasn't published its plan yet."
            : "No waiting claims in this run."}
        </p>
      )}
    </>
  );
}

export function RunPanel() {
  const { data: run, error } = usePolling(getLatestRun, 2000);
  return (
    <section className="panel stack run-panel" aria-labelledby="run-heading">
      <h2 id="run-heading">Current run</h2>
      {error !== undefined && (
        <p className="muted">The run could not be refreshed.</p>
      )}
      {run === null && <p className="muted">No run has started yet.</p>}
      {run && <Progress run={run} />}
    </section>
  );
}
