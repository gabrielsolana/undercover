# Plan: free OpenRouter and local models

Let the engineer choose how UnderCover runs its queue planner and claim workers: free OpenRouter inference or local inference with Ollama. Keep the existing paid OpenRouter path only as an explicit opt-in. Do not change the claims workflow, dashboard, or payout rules.

## Design decisions

- **Default to free.** The proposed CLI selects `openrouter-free` if no provider is configured. `--provider` overrides `AGENT_PROVIDER`; an explicit `--model` overrides `MODEL_NAME`. Shell environment values take priority over `.env`. An old configuration naming a paid model will produce an actionable error unless `openrouter` was explicitly selected. No mode silently falls back to a paid provider.
- **Use the same model configuration for the planner and workers.** Resolve and validate it once per CLI invocation. Reuse LangChain’s `create_agent` and the existing `ChatOpenAI` adapter, targeting the correct OpenAI-compatible API. A local run must not require or send the OpenRouter key. Avoid provider-specific reasoning parameters unless supported by the selected profile.
- **Require tools, not just chat.** Both the planner and claim worker need structured tool calls. For free OpenRouter, start with `openrouter/free`, and allow explicit IDs ending in `:free` for more reproducible trials. Check current availability and tool support for named models; document that the free router can select different models during a run. For Ollama, use an explicitly chosen installed model with advertised tool support and enough context for the evidence. Ollama Cloud is not part of local mode: reject remote-backed models rather than sending claim data through them.

Proposed commands, not yet implemented except for the existing `MODEL_NAME` override:

```text
uv run -m agent --provider openrouter-free --limit 1
uv run -m agent --provider openrouter-free --model <provider/model:free> CLM-1006
uv run -m agent --provider ollama --model <installed-tag> CLM-1006
uv run -m agent --provider openrouter --model <paid-model> CLM-1006
```

## Phase 1: Provider selection and safe defaults

Move configuration out of `agent/main.py` into a small provider module. Keep `.env` for local configuration and secrets; add a keyless example. Pass the resolved model factory into `run_queue` so both roles get the selected provider. Validate configuration before `POST /api/runs`; missing credentials, invalid modes and ambiguous or disallowed model IDs must not claim work or change claim state. Print the effective provider and model at run start, never credentials.

- [x] Parser and configuration tests cover CLI, shell and `.env` precedence, the free default and invalid combinations. A paid model ID fails in free mode before any request to a model or mutation of the queue.
- [x] A provider-aware CLI test proves the same resolved model is used for the planner and workers, and that explicit paid mode preserves the previous OpenRouter path.

## Phase 2: Free and local adapters

Free OpenRouter uses the existing official endpoint and `OPENROUTER_API_KEY`, with a strict model allowlist rule (`openrouter/free` or the `:free` variant of a named model). Ollama uses `http://127.0.0.1:11434/v1` by default and a non-secret local placeholder if the SDK requires one. Document running Ollama in the same WSL distro as the agent, so its endpoint is reachable without exposing it to the network. Check the configured Ollama instance for the selected local tag and tool capability; fail before starting a run if the service, model or capability is missing. Do not download models automatically.

- [x] Mocked HTTP tests verify the API URL, model and headers for each provider. Local mode succeeds with no OpenRouter key and sends no request to an external service.
- [x] A stubbed OpenAI-compatible response exercises `bind_tools` and a tool call in each mode. An unavailable local service or a local model without tool support gives a useful error before a run starts.

## Phase 3: Free quota and provider errors

A claim cap is not a request budget: one claim can take many model calls. Add a configurable per-run call budget in free mode, shared by planner and workers and independent of `--limit`. Set a conservative default, document it separately from OpenRouter’s account quotas, and log the number of calls used. Apply a bounded wait for retryable rate limits; honor `Retry-After` when it fits within the wait limit. Treat a rejected key, exhausted quota, unavailable provider or exhausted call budget as a run-level interruption, not a series of claim failures.

If a run is interrupted, return its active, undecided claim to waiting without consuming a claim failure; leave the rest of the queue untouched. If it already committed a decision, use the existing settlement rules. Keep ordinary claim-specific failures on the existing retry and handoff path. Never switch providers mid-run.

- [x] Stub tests show that a rate limit or budget stop ends the run without marking untouched claims as failed, and does not cause duplicate decisions or payments after a committed decision.
- [x] The free request counter counts the planner, all workers and retries; no model receives a request once the configured limit is reached. The error and summary tell the engineer how to continue later.

## Phase 4: Document and verify

Update `README.md`, `docs/STATUS.md`, and `docs/TECH_STACK.md` with examples for WSL and PowerShell. Explain how to choose an installed tool-capable Ollama model for available RAM/VRAM, local runtime and context limitations, and what to do when OpenRouter’s free quota or availability changes. OpenRouter sees claim material sent to it; explain when to prefer local processing and review the provider’s data-handling settings before using anything other than fictional sample data.

- [x] `npm run check` passes. Automated tests use stubs only and never contact a hosted model.
- [ ] When requested, run one synthetic claim on each free/local route against a separate test database. Check that tools were called, citations were recorded, and the payment rule still holds. Do not reseed the engineer’s database, invoke a paid model, or claim comparable quality without an evaluation.
