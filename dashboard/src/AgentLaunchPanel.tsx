import { useState } from "react";
import {
  ApiError,
  getLaunchStatus,
  launchAgent,
  type AgentProvider,
  type LaunchScope,
} from "./api";
import { usePolling } from "./usePolling";

const SCOPES: Record<LaunchScope, { button: string; detail: string }> = {
  next: { button: "Run next claim", detail: "the next waiting claim" },
  five: { button: "Run 5 claims", detail: "up to five waiting claims" },
  all: { button: "Run all claims", detail: "all waiting claims" },
};
const SCOPE_ORDER: LaunchScope[] = ["next", "five", "all"];
const PROVIDER_LABEL: Record<AgentProvider, string> = {
  anthropic: "Anthropic API",
  "openrouter-free": "OpenRouter Free",
  openrouter: "OpenRouter Paid",
  ollama: "Ollama",
};
const PROVIDER_HINT: Record<AgentProvider, string> = {
  anthropic:
    "Uses Anthropic API credits or incurs API charges. Each run requires confirmation.",
  "openrouter-free": "The free call budget or provider quota can pause a run.",
  openrouter:
    "Paid inference can incur charges. Each run requires confirmation.",
  ollama: "Uses the local model configured on the backend.",
};

export function AgentLaunchPanel({
  hasWaiting,
}: Readonly<{ hasWaiting: boolean }>) {
  const {
    data: status,
    error: pollError,
    reload,
  } = usePolling(getLaunchStatus, 2000);
  const [provider, setProvider] = useState<AgentProvider>("anthropic");
  const [confirm, setConfirm] = useState<LaunchScope | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [launchError, setLaunchError] = useState("");
  const unavailable =
    !status || pollError !== undefined || status.busy || submitting;
  const statusMessage = status?.busy
    ? "An agent run is active."
    : status?.message;

  async function start(scope: LaunchScope, paid: boolean) {
    setConfirm(null);
    setSubmitting(true);
    setLaunchError("");
    try {
      await launchAgent(scope, provider, paid);
      reload();
    } catch (error) {
      setLaunchError(
        error instanceof ApiError
          ? error.message
          : "Could not launch the agent.",
      );
    } finally {
      setSubmitting(false);
    }
  }

  function choose(scope: LaunchScope) {
    if (provider === "anthropic" || provider === "openrouter") {
      setLaunchError("");
      setConfirm(scope);
    } else {
      void start(scope, false);
    }
  }

  return (
    <section
      className="panel stack launch-panel"
      aria-labelledby="launch-heading"
    >
      <h2 id="launch-heading">Run the agent</h2>
      <div className="launch-controls">
        <label className="launch-provider">
          Model provider
          <select
            value={provider}
            disabled={unavailable || confirm !== null}
            onChange={(event) => {
              setProvider(event.target.value as AgentProvider);
            }}
          >
            {Object.entries(PROVIDER_LABEL).map(([id, label]) => (
              <option key={id} value={id}>
                {label}
              </option>
            ))}
          </select>
        </label>
        <div className="launch-buttons">
          {SCOPE_ORDER.map((scope) => (
            <button
              type="button"
              className={scope === "next" ? undefined : "secondary"}
              disabled={unavailable || !hasWaiting || confirm !== null}
              onClick={() => {
                choose(scope);
              }}
              key={scope}
            >
              {SCOPES[scope].button}
            </button>
          ))}
        </div>
      </div>
      {confirm && (
        <div
          className="notice"
          role="group"
          aria-label="Confirm possible charges"
        >
          <p>
            Run {SCOPES[confirm].detail} with {PROVIDER_LABEL[provider]}? This
            can incur charges.
          </p>
          <div className="launch-buttons">
            <button
              type="button"
              disabled={unavailable || !hasWaiting}
              onClick={() => void start(confirm, true)}
            >
              Confirm paid run
            </button>
            <button
              type="button"
              className="secondary"
              onClick={() => {
                setConfirm(null);
              }}
            >
              Cancel
            </button>
          </div>
        </div>
      )}
      <p className="muted">{PROVIDER_HINT[provider]}</p>
      {pollError !== undefined && (
        <p className="muted">The launcher is unavailable.</p>
      )}
      {launchError && (
        <p role="alert" className="alert">
          {launchError}
        </p>
      )}
      {status && (
        <p role="status" className="muted">
          {submitting ? "Starting the agent." : statusMessage}
        </p>
      )}
    </section>
  );
}
