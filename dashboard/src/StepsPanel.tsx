import type { Status, Step, StepKind } from "./api";
import { timeOfDay } from "./format";

const KIND_LABELS: Record<StepKind, string> = {
  tool_call: "Tool call",
  tool_result: "Result",
  message: "Message",
  section_read: "Section read",
};

function StepContent({ step }: Readonly<{ step: Step }>) {
  if (step.evidence) {
    const { evidence } = step;
    const document =
      evidence.source === "wording" ? "Policy wording" : "Claims manual";
    return (
      <details>
        <summary>
          {document}: {step.text}
        </summary>
        <p className="muted">Version {evidence.version}</p>
        <pre className="step-result">{evidence.text}</pre>
      </details>
    );
  }
  if (step.kind === "tool_result") {
    return (
      <details>
        <summary>Show the result</summary>
        <pre className="step-result">{step.text}</pre>
      </details>
    );
  }
  return (
    <p className={step.kind === "tool_call" ? "mono step-call" : ""}>
      {step.text}
    </p>
  );
}

export function StepsPanel({
  steps,
  status,
}: Readonly<{ steps: Step[]; status: Status }>) {
  const attempts = [
    ...new Set(steps.map((step) => step.attempt_id).filter(Boolean)),
  ];
  return (
    <section className="panel stack" aria-labelledby="steps-heading">
      <h2 id="steps-heading">The agent's work</h2>
      {status === "in_progress" && (
        <p className="working">The agent is working on this claim.</p>
      )}
      {steps.length === 0 ? (
        <p className="muted">No steps yet.</p>
      ) : (
        <ol className="steps" aria-label="The agent's steps">
          {steps.map((step) => (
            <li key={step.step_id} className={`step step-${step.kind}`}>
              <p className="step-meta">
                <span className="step-kind">{KIND_LABELS[step.kind]}</span>
                {step.attempt_id && (
                  <span className="muted">
                    Attempt {attempts.indexOf(step.attempt_id) + 1}
                  </span>
                )}
                <time className="mono muted" dateTime={step.created_at}>
                  {timeOfDay(step.created_at)}
                </time>
              </p>
              <StepContent step={step} />
            </li>
          ))}
        </ol>
      )}
    </section>
  );
}
