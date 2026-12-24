# Plan: the UnderCover Agent harness

Build the Week 1 Day 5 brief in `docs/HARNESS.md` on the existing pilot. One CLI invocation starts a queue agent that chooses the order, publishes a to-do list and delegates each claim to a fresh worker. Python and the backend enforce scope, retries and payment rules; the model does not decide whether those rules apply. Keep FastAPI, SQLite, React, LangChain `create_agent` and OpenRouter. No new agent framework.

## Decisions to review

- **The model picks the order; the backend enforces the cap.** Take a snapshot of waiting claims when a run begins. The planner can select and order claims from that snapshot, up to the requested number of distinct claims. A retry uses the same slot. With no cap, cover the whole snapshot. If the planner misses work or ends early, the controller sends the remaining eligible claims through the same worker path in queue order. Claims outside a completed capped run remain waiting and untouched; claims arriving after the snapshot are for the next run.
- **The queue agent delegates; only the claim worker can decide.** Give the planner claim IDs, brief summaries, to-do states and one-line outcomes. It gets no decision, payment or sign-off tool. Each attempt gets a fresh worker and thread, scoped to one claim, including its policy and customer history. The worker's final sentence is not proof of success: use the backend's stored outcome.
- **Separate a work failure from an insurance decision.** A first failure before a decision returns the claim to `waiting` and the item to `to_do`. A second moves it to `needs_handler` and `left_for_handler`, with no fabricated `refer` decision. An actual referral or approval awaiting sign-off is a recorded decision and counts as `done` on the to-do list; the claim UI still shows what action is pending.
- **A committed decision is never retried as a new decision.** After an error, reread the claim before changing its state. If a valid small approval was saved but payment did not complete, reconcile only the payment. If it cannot be recorded after bounded attempts, flag it for a handler without altering the decision. An approval over $1,000 still waits for eligible handler sign-off; no money moves.
- **Look up the sources rather than inserting them into the prompt.** Search and read sections of `data/policy_wording.md` and `data/claims_manual.md` through the backend. The wording controls coverage; the manual explains how to apply it and supplies handling rules. Both the worker and the claim page should be able to name what was read. The eval answer key is out of scope.

## Phase 1: Persist a run and its to-do list

Add SQLite storage for runs, ordered work items and attempts. A run stores its eligible snapshot and target count; work items hold `to_do`, `in_progress`, `done` or `left_for_handler`, with the attempt count and short outcome. Keep run mutations in backend helpers rather than expanding route handlers. Plan for one active run at a time; there is no parallel dispatch in this build.

Add run creation, plan publication, latest-run read and completion operations. The backend accepts only distinct, eligible claim IDs and rejects plans above the target. Once a claim has been attempted, its slot cannot be removed or replaced, even while it is back in `to_do`. The backend marks a run complete only when the target is covered and every admitted item is terminal. Publish the active run or the most recent terminal run if none is active; label interrupted runs separately. Keep the existing API convention: an operation ID matching the handler, one-line docstrings and required inputs only. Add the new tables on startup without resetting existing pilot records; explicit seeding also resets harness history.

Success criteria:

- [x] An existing pilot DB with decisions and steps opens without losing them; a fresh DB starts with 25 waiting claims and no run; reseeding an isolated DB clears run history.
- [x] With a cap of two, publishing a valid plan in reverse queue order preserves that order in the latest-run response. Duplicate, out-of-scope and over-cap plans are rejected without changing it. Reordering cannot free an attempted slot, and completion is refused while there is work left within the target.
- [x] Two run starts cannot both win; the rejected start leaves the active run untouched. Finishing a run leaves its final list available to the dashboard.
- [x] OpenAPI contract tests and `npm run check:python` pass.

## Phase 2: Make worker attempts recoverable

Run attempt start, failure handling and work-item updates as short SQLite transactions. A start claims a waiting item and assigns a fresh attempt ID. Bind agent-side writes to the active run and attempt so an old worker or replay cannot write to a requeued claim. Keep the handler sign-off route separate. Gate decision and payment writes atomically on the current state, and reconcile ambiguous responses by rereading the stored decision and payment before retrying or reporting an outcome.

Handle provider/API errors, timeouts, step failures, loop limits and a worker ending without a decision. Keep the steps from failed attempts and log a short failure reason. Before a decision, requeue once, then leave for a handler. After a decision, never requeue; reconcile any eligible unpaid payout through the existing payment rule and flag unresolved follow-up. Bound model and HTTP calls and limit agent loops. Use a run lease renewed by the CLI so a later invocation can recover an abandoned run: reconcile its active attempt by the same rules and close the old run, rather than resuming its model conversation. A backend outage must be reported, not mistaken for success; abandoned work is reconciled once the backend is reachable. No checkpointed model state or background recovery service.

Success criteria:

- [x] Simulate a timeout before decision: the claim visibly returns to waiting, then succeeds on a fresh attempt. A second simulated failure moves a different claim to `needs_handler`, leaves its decision empty and keeps it out of later waiting queues.
- [x] Simulate an error after the decision commits and a lost response after the payment commits. The decision and payment timestamps stay unchanged on replay; a committed small approval can finish payment without rerunning the worker. An unresolved payment remains visible and does not erase the decision.
- [x] Exactly $1,000 can be paid without sign-off. At $1,000.01 the approval remains unpaid until an eligible handler signs off. Duplicate payment, mismatched amount and stale-attempt writes cannot change the record.
- [x] With a controlled clock, an expired run is reconciled on the next start; an active lease is not taken over, and a late write from an expired attempt is refused. `npm run check:python` passes.

## Phase 3: Give each worker searchable guidance

Index the two approved Markdown documents by numbered section. Use simple keyword matching over titles and text, plus a section list and direct reads by document and section ID. Search returns a bounded list of titles and short excerpts; a read returns only the selected section with its source, version and heading. Do not accept filesystem paths. Record each successful section read on the claim timeline, with the attempt and source, so search matches are distinguishable from material actually read.

Split the backend's instructions into queue and claim prompts; `/api/instructions` returns both prompts without appending either full document. The claim prompt directs the worker to check the coverage section, exclusions and applicable plan limits, and to use the manual for documents, repeat claims and other interpretations. Preserve the plain-language decision and policy citation. Require the worker to open sections of both sources before recording a decision and cite a policy section it actually opened. Record the manual version and a brief payout calculation where applicable. Use the backend's known document versions, not version strings invented by the model. Default to `deepseek/deepseek-v4.1-flash` with low reasoning effort; preserve `MODEL_NAME` overrides and their current reasoning-setting behavior.

Success criteria:

- [x] Searches for “wild animals,” “meals without receipts” and “repeat claims” find the relevant manual sections; “trip delay” finds the policy benefit. Reading a section shows its version and heading but not adjacent sections. Unknown IDs and arbitrary file paths cannot return files.
- [x] A scripted worker retrieves from both documents before submitting a decision. The stored timeline names the sections actually opened, and the decision records the policy citation, manual version and applicable calculation. Submitting before opening both sources, citing an unopened section or reading another claim's policy or customer is refused.
- [x] Both prompts are available from the backend and neither contains the full manual or wording. Only the two named guidance documents are accessible through lookup; no test or prompt authorship opens `data/evals/`.
- [x] A test checks the model default, low reasoning effort and override without making a provider call. `npm run check:python` passes.

## Phase 4: Run the queue through the planner

Replace the CLI's fixed-order loop with a queue agent and a small controller. Give the planner tools to inspect eligible work, publish/update the ordered list, delegate a planned item and check remaining work. Keep state transitions derived from the persisted attempt rather than accepting a model's assertion that an item is done. Each delegation runs one fresh claim agent with its own context and reports only the outcome. A retry is a fresh attempt and does not consume another cap slot.

Expose `uv run -m agent`, `uv run -m agent --limit 5`, and `uv run -m agent CLM-1001`. Keep the pilot's ability to pass multiple explicit IDs as a fixed scope; do not mix IDs and `--limit`. Fail fast on invalid arguments or configuration. Before ending, compare work items and claims with the run's target. If a planner stops early or hits its step limit, finish uncovered slots in stable queue order and exhaust permitted retries through the same controller. If verification is impossible, report the run incomplete. Print a compact summary of decisions, sign-offs pending, items left for handlers and any claims left waiting outside the cap.

Success criteria:

- [x] A stub planner chooses a non-default order; each worker sees only its own claim context and uses a fresh thread, including on retry. The planner receives one-line outcomes, not documents or worker conversation history.
- [x] On a fresh 25-claim fixture, `--limit 5` works exactly five distinct claims, even with a retry, and leaves the other 20 waiting. An uncapped run covers the snapshot; explicit IDs touch only those claims; an empty queue does not call a model.
- [x] If a planner ends after one of five slots, the final check processes the other four. If one claim fails twice, the remaining claims still finish and the summary counts the handoff separately from business referrals and sign-offs.
- [x] Invalid limits, duplicate explicit IDs and mixed arguments are rejected before a run starts. `npm run check:python` passes with stub models only.

## Phase 5: Show the run and evidence on the dashboard

Add a Current run panel to the queue page, using the existing polling pattern, typed API client and UnderCover styling. Show the order, run target, the four to-do states, retry progress and short outcomes. Keep the claim table; add `Needs handler` to its claim states and show a failure or unpaid follow-up on the relevant claim. On the claim page, display documentation reads in the timeline with source, heading and expandable text; retain the worker steps, decision and sign-off form. Show the two prompts in separate read-only blocks on `/instructions`.

Success criteria:

- [x] Vitest shows an empty run state, then updated counts and `To do → In progress → To do → Done` without a reload; `Left for handler` is visible and distinguishable from a normal referral or sign-off.
- [x] Playwright drives the API on its isolated DB to verify the live to-do list, section reads on the claim timeline, sign-off behavior and both read-only prompts. No model calls.
- [x] Browser review at desktop and phone widths shows the panel and timeline without horizontal scrolling. `npm run check:ts` and `npm run e2e` pass.

## Phase 6: Verify the harness and update the product docs

Run the full checks. Update `docs/SPEC.md` to include the manual, `docs/TECH_STACK.md` to describe the harness, model and lookup, and `docs/STATUS.md` with the new commands, tested behavior and remaining limits. Update the README's run examples. Leave `docs/PLAN.md` as the completed pilot plan. Do not add sign-in, real payments, customer messaging, eval scoring, parallel dispatch or durable graph resume.

Success criteria:

- [x] `npm run check` passes: Ruff, Pyright, pytest, Prettier, ESLint, TypeScript, Vitest and Playwright, including the existing coverage thresholds. Tests make no paid or live model calls.
- [ ] Pending approval for provider spend:, seed a separate throwaway local DB, start the backend and dashboard against it, and run `uv run -m agent --limit 5` on the default model. Watch the list update, verify exactly five distinct claims are worked and 20 remain untouched, and spot-check the actual sections read and the payment/sign-off state. Record the observed outcomes and any failures in `docs/STATUS.md`; don't reset the engineer's DB.
- [x] Docs match the implementation, including how to run a single claim, how a failure is handled and what happens after a stopped run. If the live trial is not approved or cannot be run, mark it pending rather than counting it as passed.
