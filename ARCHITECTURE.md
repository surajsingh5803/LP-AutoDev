# LP AutoDev design and quality gates

## States

Project: `active`, `paused`, `needs_review`, `completed`.
Task: `ready`, `running`, `done`, `waiting_manual`, `paused_interrupted`.
Manual action: `open`, `resolved`.

## Scheduler invariants

1. At most one controller owns the database runner lock at any given time.
2. No review until the previous execution has both a `turn.completed` event and successful subprocess exit.
3. No new execution begins until the review has finished and the prior turn's subprocess has exited.
4. No automatic retry on incomplete/unknown execution results: require explicit operator retry to avoid duplicate writes.
5. No goal-complete status when configured tests fail, when no tests are configured, or when open human tasks remain.
6. All owner verification commands are invoked as explicit argv arrays with `shell=False`; the supervisor does not run model-generated arbitrary test commands outside Codex's sandbox.
7. Manual tasks can coexist with independently queued work. Manual steps are recorded and optionally emailed.
8. Project execution stops after maximum configured number of cycles; no indefinite loops.

## Interfaces and permissions

The external AI is the official Codex CLI, using its own authentication and any MCP permissions configured for Codex. The local app does **not** have access to the tools of the interactive ChatGPT conversation hosting the user. It does **not** scrape/chat-control ChatGPT.com.

Potential future supported providers: Codex app-server (interactive streaming protocol), API-backed assistant with user-owned connectors. Neither is claimed to be implemented yet.

## Risk acceptance

This package is a functional local controller/prototype, not production-hardened autonomous operations. For unattended production code changes, add explicit branch isolation, comprehensive test suites, CI enforcement, approval workflows, secret scanning, resource caps, crash replay inspection, audit-log retention, and provider-specific deployment policies.