# Changelog

## 0.3.0 — Provider selection and real Git workspaces

- Added Claude Code CLI integration via noninteractive JSON output and structured review.
- Added per-project worker selection and backwards-compatible SQLite migration.
- Added authenticated GitHub HTTPS clone option and local workspace moved to Documents for better Windows accessibility.
- Added optional ChatGPT/Claude conversation *reference links*, explicitly not a session connection.
- Preserved task-boundary sequencing, persisted review state, pause/resume, email manual-action queue, verification checks, and local CSRF protections.
- Added unit tests for provider parsing, schema migration, and URL validation.

Limitations: Live Claude CLI and Codex subscription-backed sessions cannot be tested in this build environment. No auto-push or existing-browser-chat automation.