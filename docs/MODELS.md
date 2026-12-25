# Running the claims agent

Start the backend with `npm run dev`. The commands below work in WSL and PowerShell. In WSL, use the project's Linux `uv` environment and run Ollama in the same WSL distro if you choose local inference.

## From the dashboard

The **Run the agent** panel above the claims queue lets you run the first waiting claim, up to five, or the entire waiting queue. The first option follows the displayed claim ID order and skips the planner. The other two use the queue planner. Anthropic API is selected by default. Direct Anthropic and paid OpenRouter require confirmation for each launch. The per-run call budget still applies to **Run all claims**. The panel is disabled during any active run and shows startup or provider errors without exposing credentials.

For Ollama, set `OLLAMA_MODEL` in the backend's `.env` to an already installed tool-capable tag. For paid OpenRouter, optionally set `OPENROUTER_PAID_MODEL` to override DeepSeek Flash. `OPENROUTER_API_KEY`, `AGENT_MAX_MODEL_CALLS`, and `OLLAMA_BASE_URL` are also read on the server. The dashboard does not read the CLI's `AGENT_PROVIDER` or `MODEL_NAME`; the selector and dashboard settings control the run. Keep this dashboard and API local; the pilot has no sign-in.

## Direct Anthropic (default)

Set `ANTHROPIC_API_KEY` in the backend's `.env`. The CLI and dashboard default to `claude-sonnet-5-5` and read the optional `ANTHROPIC_MODEL` override. Use a native model ID from your Anthropic API workspace, without an `anthropic/` prefix. The API has separate billing from the Claude web app; check the credits and spending limit of the workspace tied to the key. The default 25 call attempts per run are not a dollar limit. The CLI starts a potentially billable run when invoked; narrow the scope and call count when testing. Anthropic never falls back to OpenRouter.

## The local Tiny Software Factory

The factory has its own provider, independent of the claims dashboard. It reads `ANTHROPIC_API_KEY` from the same root `.env` and defaults to `TSF_PROVIDER=anthropic`. When it opens an existing OpenRouter stack, it uses the direct Anthropic stack without changing the selected grade or other settings: Opus 5.5 for SOTA, Sonnet 5.5 for Workhorse A and selected Workhorse grades, and Haiku 5.5 for Lightweight and the lower Workhorse grades. Conversation inference follows the model assigned to the selected grade, with no automatic fallback between providers. `image_create` and `image_edit` remain available through `OPENROUTER_API_KEY`; image requests are billed by OpenRouter, not deducted from Anthropic API credits. Existing pages and images are kept.

To mix providers while leaving `TSF_PROVIDER=anthropic`, open **Settings > Models**, enable **Full Model Names**, and edit the grade's model ID. A native ID such as `claude-sonnet-5-5` uses Anthropic directly. A `vendor/model` ID uses OpenRouter and needs `OPENROUTER_API_KEY`. For example, `z-ai/glm-5.3:free` is a free candidate for Lightweight C, and `deepseek/deepseek-v4.1-flash-1017` is a low-cost paid candidate. Availability and prices may change. For `:free` and `openrouter/free`, the factory verifies listed zero prices and tool support, sends a zero-price cap, and does not switch to a paid model when the free call fails. OpenRouter grades receive the model conversation; use them only for data you can share with that provider.

Wait for the factory to be idle, then run `just restart` in `.tsf/` from the same shell and operating system that started that factory. Do not start a WSL copy against a live Windows factory database. If the factory was started manually, restart it using the original launcher. On startup the factory log should report `provider: anthropic`. The previous provider is still available as an explicit rollback with `TSF_PROVIDER=openrouter` and a compatible OpenRouter stack; it is never an automatic fallback.

## OpenRouter Free (explicit opt-in)

Add `OPENROUTER_API_KEY` to `.env` using [`.env.example`](../.env.example). Start with one waiting claim:

```sh
uv run -m agent --provider openrouter-free --model openrouter/free CLM-1001
```

The free router can choose a different available model on each call. If the router returns HTTP 404, the agent checks the public catalog, picks one named `:free` model that supports tools and lists zero text/request prices, and retries the same model call without rerunning the claim or its previous tools. It keeps the alternative for the rest of the run. The failed call and its retry both count toward the budget. If there is no verified alternative or the alternative is also unavailable, the run stops safely.

To pin a model and disable automatic model changes, pass a current OpenRouter model ID ending in `:free`. The CLI verifies its pricing and tool support before opening a run. Free mode never switches to a paid model. If an old `.env` names a paid model, replace the name or remove `MODEL_NAME`; it is not used silently in free mode. Provider errors report the HTTP status and request ID when supplied, not the request body or credentials.

`--limit` caps distinct claims. `--max-model-calls` caps the total calls from the planner, workers and retries. Free mode defaults to **25 calls per run**. This local cap is separate from OpenRouter's account and key limits, which you can review in OpenRouter. The CLI prints both its model selection and the calls attempted; OpenRouter may count requests differently. For a short rate limit the agent retries once, honoring `Retry-After` up to 5 seconds. If the budget, quota or provider blocks the run, any undecided active claim goes back to waiting without consuming a claim failure. Saved decisions remain in place, and a payout over $1,000 still waits for sign-off. Start a new run later for the remaining waiting claims; the interrupted model conversation does not resume.

A hosted provider receives the claim information sent to the model. Use the fictional sample data unless you have reviewed the provider's data handling and your authorization to share the data.

## Ollama (local)

Install Ollama in the environment that runs the agent, start its loopback server and use `ollama list` to check what is already installed. Choose a tool-capable tag that fits your RAM/VRAM. For example, `qwen3:8b` is a candidate if it fits; a smaller tool-capable tag may be needed on a CPU-only machine. Allow for context and runtime memory in addition to the model weights. A tag that accepts tool calls is not necessarily reliable at reading long documents or making decisions. Set `OLLAMA_NO_CLOUD=1` on the Ollama server before starting it to disable its cloud features.

```sh
uv run -m agent --provider ollama --model qwen3:8b CLM-1001
```

Set `OLLAMA_BASE_URL` only if using a different loopback host or port (the default is `http://127.0.0.1:11434`). Windows and WSL localhost may not be interchangeable; run Ollama and the agent on the same side. The agent does not need an OpenRouter key in this mode, download models, or accept Ollama Cloud models. It checks the installed model and its tool capability before opening a run.

## Paid OpenRouter (explicit opt-in)

Only select this mode if you intend to allow charges:

```sh
uv run -m agent --provider openrouter --model deepseek/deepseek-v4.1-flash CLM-1001
```

The CLI flags `--provider`, `--model`, and `--max-model-calls` override `AGENT_PROVIDER`, the selected provider's environment setting (`ANTHROPIC_MODEL` for Anthropic, `MODEL_NAME` otherwise), and `AGENT_MAX_MODEL_CALLS`, respectively. Shell environment variables take priority over `.env`. Ollama and explicit OpenRouter mode have no local call cap unless you configure one.

## Verify without touching the daily queue

`npm run check` uses a stubbed model and isolated databases. For an opt-in live smoke test, start a second backend with a new database on port 8002. On WSL:

```sh
export DATABASE_PATH="$(mktemp -d)/smoke.db"
uv run -m uvicorn backend.main:app --port 8002
```

On PowerShell:

```powershell
$env:DATABASE_PATH = Join-Path ([System.IO.Path]::GetTempPath()) "undercover-$([guid]::NewGuid()).db"
uv run -m uvicorn backend.main:app --port 8002
```

In a separate terminal, set `BACKEND_URL` to `http://localhost:8002` (`export BACKEND_URL=...` in WSL, `$env:BACKEND_URL = '...'` in PowerShell). Use one named synthetic claim and check its steps, wording citation and payment or sign-off status. Use a new database for each comparable trial. Do not reset the regular database to prepare a test.
