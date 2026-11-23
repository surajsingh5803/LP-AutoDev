# LP AutoDev architecture, capabilities and invariants

## Model

An owner sets a goal, chooses an official CLI provider (Codex or Claude Code)
and supplies a local Git checkout or a GitHub clone URL. The controller
executes **one bounded worker turn** then independently reviews the report
against the original goal. It runs owner-configured verification commands
outside the LLM, stores decisions in SQLite, queues follow-ups and escalates
manual steps by optional email. An owner explicitly starts/stops this work.

A ChatGPT or Claude browser conversation URL can be saved as a **reference**;
no direct browser-chat automation or inherited app permissions are implemented.

## States

Project: `active`, `paused`, `needs_review`, `completed`.
Task: `ready`, `running`, `done`, `waiting_manual`, `paused_interrupted`.
Manual action: `open`, `resolved`.

## Scheduler safeguards

1. One controller owns the database runner lock.
2. Codex execution must report `turn.completed` and exit successfully. Claude
   Code execution must return a validated print-mode success result.
3. The reviewer is read-only; it runs only after the worker process exits.
4. No automatic retry of interrupted/incomplete work: inspect before retrying.
5. Completion is rejected when checks are missing/failing or manual actions remain.
6. Verification commands are configured by owner and use `shell=False`.
7. Manual tasks can coexist with independent ready work.
8. Repeated prompts, reviewer errors and cycle budgets prevent runaway loops.
9. Selected provider uses its separately authenticated CLI credentials.

## GitHub integration

Clone via local Git authentication. **Auto-publishing is off by default.**
When an owner opts in for a fresh clone, LP AutoDev creates a dedicated
`lp-autodev/...` branch. After tests and reviewer pass it scans staged/source
filenames for obvious sensitive patterns, stages allowlisted source files,
commits and pushes the feature branch. It never merges/force-pushes or updates
main. More comprehensive secret scanning and CI/PR policies are recommended.

## Operational boundaries

The dashboard binds to loopback and requires same-origin requests + CSRF.
Secrets are never entered into goal fields. The app does not deploy to
production, alter billing, or bypass model approval mechanisms. The local
computer and authenticated worker must remain available. This is a functional
local controller, not a hosted 24/7 production automation service.