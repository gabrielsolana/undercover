# Plan: direct Anthropic API

Move the UnderCover claims agent and this project's Tiny Software Factory to the Anthropic Messages API. Keep the existing claims safeguards, credentials and database. Leave OpenRouter and Ollama as explicit alternatives, not fallbacks. Do not rewrite course notebooks or convert simulation payments into real payments.

## 1. Verify access and pick supported models

- [x] The existing API key can list models at `api.anthropic.com` without inference.
- [x] Pick models listed by both the account and the factory's installed adapter: Claude Opus 5.5, Sonnet 5.5 and Haiku 5.5. Default to Sonnet 5.5 for claims and Workhorse A.

## 2. UnderCover

- [x] The CLI defaults to direct Anthropic. The planner and claim workers share the same model and a default 25-attempt budget, including bounded retries. Provider interruptions release an undecided claim without a claim failure.
- [x] The dashboard defaults to Anthropic and requires confirmation before a paid-provider launch. All provider secrets stay on the backend.
- [x] Stub the native Messages API to verify tool calls, shared budgets and billing/rate-limit handling. All suites in `npm run check` passed (Playwright run separately), and the development database checksum was unchanged.

## 3. Tiny Software Factory

- [x] The server defaults to native Anthropic; replace OpenRouter stack entries with the Anthropic tier defaults without resetting other settings. Keep the explicit legacy provider available for rollback.
- [x] Native Messages transport and both OpenRouter image routes are verified with simulated API responses. `image_create` and `image_edit` remain available with separate OpenRouter credentials and billing.
- [x] Anthropic mode accepts explicit OpenRouter grades in the same stack. Stub tests cover paid and free OpenRouter requests, persisted mixed settings, zero-price caps and rejection of a supposedly free model that lists a per-request charge. No automatic cross-provider fallback.
- [x] Build the client, test in an isolated factory and document how to activate the changes by restarting the existing service. No paid inference or real claims launched during verification.
