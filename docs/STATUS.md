# Status

The claims pilot from `docs/PLAN.md` is being built. Phase 1 of 6 is done.

## Built

- `backend/`: FastAPI on SQLite. The database is `backend/undercover.db`, or the file in `DATABASE_PATH`, and the backend seeds it on its first start from the queue, policies, customers and handlers in `data/`. It never reads `data/evals/` or `data/security/`.
  - Read routes: `health`, `list_claims`, `get_claim`, `get_policy`, `get_customer` (name and claim history only) and `list_handlers`.
- `agent/`: still the skeleton's entry point `run(claim_id, thread_id)`, with one tool that calls the health route.
- `dashboard/`: still the skeleton's page that shows whether the backend is up.
- `e2e/`: one test of that page.

## How to run it

- `npm run dev` starts the backend on port 8000 and the dashboard on port 5173.
- `uv run -m backend.seed` resets the database to the 25 waiting claims.
- `npm run check` runs every check.
