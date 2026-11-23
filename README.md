# LP AutoDev — Autonomous Development Supervisor (v0.5)

**Status:** 37 offline regression tests; GitHub CI verification pending. Tested local supervisor and Mission Control; Codex and Claude Code require separate local authentication and live acceptance testing. It **does not** control an existing ChatGPT/Claude browser conversation, scrape website output, or inherit connected apps.

## New in v0.5 — reliable manual-action emails and recovery

- Email configuration without putting passwords in goals, GitHub, or source files. Non-secret SMTP settings live in `~/.lp-autodev/notifications.json`. Store the SMTP app password in your OS credential manager with the optional free `keyring` dependency, or supply `LP_SMTP_PASSWORD` only in the process environment.
- Local `email-test` command validates actual SMTP delivery (not just the presence of settings). Mission Control displays the configuration state, pending unsent alerts and a **Retry unsent alerts** control. `email-retry` is also available in the terminal. Retrying does not resend delivered or already-resolved alerts.
- Failed or interrupted Codex/Claude execution, malformed AI review, empty next instruction and repeated-task loops now set **needs_review**, preserve the interrupted task and queue a human-action notification. This prevents an `active` project silently becoming idle with no runnable task.
- Notification-specific environment variables are removed from spawned Codex, Claude, verification and Git subprocesses. This is a defense in depth measure, **not** a guarantee that an unsandboxed local process cannot read files or credentials available to your Windows account.
- Structured reviewer output must include valid evidence and risk lists, and completion decisions require nonempty evidence in addition to passing configured tests.

### Email setup on Windows (one time)

From the LP AutoDev installation folder run these commands in PowerShell. Replace only the example email addresses with yours:

```powershell
python -m pip install keyring
python -m lp_autodev email-setup --host smtp.gmail.com --port 587 --username "youraddress@gmail.com" --sender "youraddress@gmail.com" --recipient "youraddress@gmail.com"
python -m lp_autodev email-password
python -m lp_autodev email-test
python -m lp_autodev email-retry
```

`email-password` prompts privately and saves the app password to the OS credential store; the password must **not** go in the command line, chat, GitHub, or the web dashboard. If your Gmail account supports SMTP app passwords, create one using Google's supported account controls. Your regular account password is not appropriate. If SMTP app passwords are unavailable or blocked by account policy, use another authorised SMTP service. No outgoing email is sent until `email-test` or a real manual alert triggers it.

Email configuration and delivery do **not** use ChatGPT's Gmail connection. This program runs independently on your Windows PC. If an alert was created before setup, use **Retry unsent alerts** to send it once. The manual-action queue continues to work without email.

### Recover an interrupted run

If the worker stops unexpectedly, the project moves to **needs_review** and creates a manual action instead of retrying unknown partial edits. Inspect its last report and the local Git checkout, resolve the manual action after completing the required fix, explicitly retry the paused task if necessary and click Start / Resume. No review or new instruction is emitted while its worker turn is active.

## Quick update on your Windows PC

The older v0.2 copy in Downloads can remain untouched. Prefer a new clone of your private GitHub repository:

```powershell
cd "$env:USERPROFILE\Documents"
git clone https://github.com/surajsingh5803/LP-AutoDev.git
cd LP-AutoDev
python -m pip install -e .
python -m lp_autodev doctor
python -m lp_autodev dashboard
```

Use Git for Windows / Git Credential Manager / GitHub Desktop authentication for the private repository. If `git clone` reports authentication failure, authenticate locally; do not paste GitHub tokens into project goals.

Open `http://127.0.0.1:8765`. **Stop your old dashboard using Ctrl+C before opening the new one** because both use port 8765. Your existing projects remain in `~/.lp-autodev/state.sqlite3`; schema updates add worker and reference fields without deleting previous data. Older projects continue to use Codex.

In Mission Control select:

- **AI development worker:** Codex (existing `codex login`) or Claude Code (requires separate `claude auth login` and eligible subscription/usage).
- **Existing local Git checkout:** Point to the actual working source directory containing `.git`, not the extracted v0.2 update folder.
- **Alternatively GitHub URL:** `https://github.com/surajsingh5803/LP-AutoDev` to clone into `~/Documents/LP-AutoDev-Workspaces`. On a private repository, Git must already be authenticated.
- **Existing conversation URL:** Optional reference only. This never attaches to the ChatGPT/Claude chat, inherits permissions, or reads its output.
- **Auto-publish verified changes:** Optional checkbox, only supported when cloning a GitHub URL into a fresh isolated workspace. LP AutoDev creates a random `lp-autodev/...` branch, commits allowlisted code/doc files after successful configured checks, and pushes that feature branch with your existing local Git credentials. It never pushes to `main`, merges PRs, or force-pushes. Secret-like files and obvious secret text are rejected; this is not a substitute for an independent secret scan or human review.
- **Verification commands:** `[["python","-m","unittest","discover","-s","tests"]]` for LP AutoDev itself.
- **Cycles:** Start with `5`, increase deliberately after observing verified progress.
- Choose **Save project without starting** until you are ready. Select Start / Resume to authorize a bounded run.

If the Windows Codex sandbox cannot read a workspace, move or clone it under your standard `Documents` folder, then confirm your own account can read the files. Do not disable Windows security or bypass Codex permissions globally.

## Operation and safeguards

One development worker turn finishes before a separate read-only reviewer begins. Configured verification commands run outside the model. The reviewer must provide JSON evidence and a next task, manual blocker, or completion decision. Review failures, interrupted workers, repeat loops, and a cycle budget stop unintended continuation; a crash does not silently retry possibly applied edits.

The local Mission Control dashboard provides goal creation, pause/resume, edits and instructions, manual-action confirmation, recent events, and run excerpts. Manual actions can be emailed through an optional SMTP sender; the queue works even when SMTP isn't configured. The dashboard binds to loopback and is not intended for internet exposure.

**Automatic GitHub feature-branch publishing is opt-in only.** Without that setting, code remains in the local checkout. Even with it, production deployment, merging to `main`, billing changes and destructive operations are not enabled. Keep feature branches under review before merging. Do not point an AI at your active dashboard installation: clone the source separately.

## Claude Code

Install and sign in to the official Claude Code CLI. Run `claude auth status` to verify. LP AutoDev uses `claude --print --output-format json`, `--json-schema` for review, file read/edit tools for execution and restricted read tools for review. It does not enable `--dangerously-skip-permissions`, unattended Bash, or web-tab automation. Features vary with the installed CLI version and your account limits, so execute one harmless local test before trusting it. Claude accounts are independent of your ChatGPT login.

## Chat URLs

You may record a ChatGPT or Claude conversation URL in a project so you can quickly open the original discussion. The URL is **not an authentication or API mechanism**. The application will not type messages into an existing browser chat or automatically read it. The alternative for automated work is an official CLI or API connection, configured with your own permissions.

---

# LP AutoDev — Autonomous Development Supervisor

**Local-first, open-source, no additional platform fee when used within existing plan and GitHub free-tier limits.**

LP AutoDev turns one high-level software goal into a serial **execute → wait for actual completion → verify → independent review → decide → next task** workflow. The application runs on your own computer. It has a local dashboard, durable SQLite memory, manual-action escalation, optional SMTP email and safe stop/resume behavior.

> **Important scope disclosure:** This implementation communicates through the official **Codex CLI**, not the ChatGPT website. It does **not** type into your current ChatGPT conversation, read that conversation, inherit ChatGPT memories, or inherit its GitHub/Render/Neon/Gmail connectors. An automated website-reading bridge is intentionally not implemented. OpenAI's current ChatGPT Terms prohibit automatically/programmatically extracting output. [Terms](https://openai.com/policies/terms-of-use/). Codex CLI is documented for non-interactive workflows: [official docs](https://learn.chatgpt.com/docs/non-interactive-mode).

It can operate on local GitHub repository **checkouts** using Codex's workspace-write sandbox, and can optionally push to an isolated feature branch after owner-configured verification passes; protected production releases and general remote account integrations are not provisioned by this package. You can add authorized MCP integrations to Codex later using official mechanisms; those require independent permissions.

## Version 0.2 — interactive Mission Control

The original dashboard in v0.1 was read-only. **v0.2 replaces it with a functional local operator console.** Open `http://127.0.0.1:8765` and you can:

- Type a **project name** and a detailed **overall goal / plan**, then click **Create project & start AI** or **Save project without starting**.
- Leave **Local Git repository folder** blank to have LP AutoDev make a private local Git workspace automatically (`~/.lp-autodev/workspaces/`). It **does not create a remote GitHub repository or inherit ChatGPT integrations**.
- Open **Advanced settings** to enter an existing local Git checkout, explicitly configured verification commands as JSON argv arrays, and a maximum AI cycle budget.
- Control work using **Start / Resume**, **Pause after current task**, **Add instruction**, **Edit goal**, **Verification checks**, and **Increase cycle budget** (when exhausted).
- Review the **task queue**, **AI execution and review excerpts**, **activity log**, and **manual actions**, and confirm a manual action only after you have actually completed it.

**Important:** The dashboard controls a Codex CLI worker on your Windows computer, not this exact ChatGPT conversation. Use a disposable local project to validate first. The app does not push to GitHub, provision accounts, or connect to Gmail automatically. Without SMTP settings, manual actions appear in the dashboard but no emails are sent. Goal-only projects can start in a freshly initialised **local** repository; they will not produce GitHub changes without separately authorised tooling.

### Upgrade from v0.1 without losing your projects

1. In the PowerShell window running the dashboard, press **Ctrl+C** to stop the server. If an AI task is running, wait until it finishes before stopping; avoid terminating the process mid-task.
2. Extract the update ZIP **into the existing `lp-autodev` folder**, merging folders and replacing files. Do not delete `C:\Users\suraj\.lp-autodev\state.sqlite3` — that contains your project history and is outside the extracted folder.
3. From your existing project directory in PowerShell:

```powershell
python -m pip install -e .
python -m lp_autodev dashboard
```

4. Refresh `http://127.0.0.1:8765/` (Ctrl+Shift+R). Your new **Give AutoDev a goal** panel will appear.

The local writable UI is bound to 127.0.0.1 and mutating actions require a random server-session token and same-origin requests. Do not forward or expose port 8765 publicly.

## Features implemented

- **Noninterrupting AI turns:** A task isn't finished until Codex emits `turn.completed`, the process exits successfully, and the completion watchdog has not timed out. No arbitrary "wait 30 seconds" sleep.
- **Independent review:** A second, **read-only** Codex turn inspects the result and produces a JSON decision: `continue`, `fix`, `manual`, `blocked`, or `complete`.
- **Persistent multi-project queue:** SQLite stores project goals, tasks, decisions, evidence, events and manual-action queue. Each project has a maximum cycle budget to stop runaway loops.
- **Manual escalation:** If keys, OAuth, DNS or account approval are needed, creates a manual-action record, optionally emails instructions via SMTP STARTTLS, and queues independent work where available.
- **Verification gates:** Runs **only owner-configured** command argument arrays. Goal cannot be marked complete without at least one configured passing check and no open manual blockers. Reviews are still probabilistic; human production signoff remains necessary.
- **Crash-safe restart:** `running` turns are marked `paused_interrupted` on restart, not silently treated as successful and not blindly replayed.
- **Stop and control:** Pause projects, explicitly retry interrupted tasks, resolve manual actions, view status, add new tasks. Single-worker OS lock prevents concurrent controllers on the same SQLite database.
- **Interactive local console:** `127.0.0.1:8765` includes goal submission, start/pause, task queue, verification configuration, manual-action confirmation and review reports. No public web server.

## Windows setup (PowerShell)

Requirements: Python 3.10+, Node.js/npm, Git, and available Codex usage in your account. A local Git checkout is optional: Mission Control can create a new local workspace when you leave the path blank.

```powershell
# 1. Extract this ZIP to a local folder and enter it.
cd C:\Users\YOUR_NAME\Downloads\lp-autodev

# 2. Install Codex CLI, then sign in to your account once.
npm install -g @openai/codex
codex login

# 3. Install LP AutoDev locally (no paid dependencies).
python -m pip install -e .

# 4. Check local requirements.
lp-autodev doctor
```

If `lp-autodev` is not recognized, replace it with `python -m lp_autodev` in every example below.

### 1. Create/clone a development repo

Create a GitHub repository through the GitHub web UI if you don't already have one. Then clone it (replace with your repo):

```powershell
git clone https://github.com/YOUR_ACCOUNT/YOUR_REPO.git C:\Projects\YOUR_REPO
```

Use a **test repository** first. LP AutoDev will never auto-create remote GitHub repositories or auto-push to production.

### 2. Add a project goal and verification commands

```powershell
lp-autodev add `
  --name "LP Forms" `
  --repo "C:\Projects\YOUR_REPO" `
  --goal "Make LP Forms production-ready in stages using free-only tooling, preserving licensing compliance; implement, review and test each milestone. No production deploy without my approval." `
  --check '["python","-m","unittest","discover","-s","tests"]' `
  --max-cycles 30
```

Replace the `--check` command with one that actually exists and succeeds in your project (`npm test`, `pytest`, etc.). You can repeat `--check` for more tests. Without any configured checks, the reviewer **cannot** declare the whole goal complete.

### 3. Test the logic without using AI (optional)

```powershell
lp-autodev run --demo --steps 1
```

Demo mode doesn't change any source files. It creates a manual action reminding you to connect actual Codex. To remove demo tasks, use a fresh local test database or project. **Do not run demo against your real production queue.**

### 4. Start autonomous work

```powershell
# Recommended: one bounded iteration first
lp-autodev run --project 1 --steps 1

# Then run until no actionable tasks remain or the configured cycle budget is reached
lp-autodev run --project 1
```

The controller never starts a second Codex turn while the first is still running. A separate **read-only** review turn begins only after the execution turn completes. On your PC it runs while the terminal is open and the computer is awake.

### 5. Open the local dashboard

Use another PowerShell window:

```powershell
lp-autodev dashboard
```

Visit **http://127.0.0.1:8765**. Enter a project name and a goal in the form, choose **Create project & start AI**, and supervise the queue from the same page. You can still use CLI commands if preferred. Do not expose this server to the internet.

## Gmail/manual-action emails

The agent cannot inherit Gmail permissions from your existing ChatGPT session. Configure a **separate, authorized SMTP connection** on your computer if you want the app itself to email you. Gmail may require an app password with two-factor authentication; availability depends on your account. Never use your main account password or paste app passwords into ChatGPT or GitHub.

In PowerShell, set environment variables **in your own local shell**, not the repository (placeholders below):

```powershell
$env:LP_SMTP_HOST="smtp.gmail.com"
$env:LP_SMTP_PORT="587"
$env:LP_SMTP_USER="YOUR_EMAIL"
$env:LP_SMTP_PASSWORD="YOUR_LOCAL_APP_PASSWORD"
$env:LP_SMTP_FROM="YOUR_EMAIL"
$env:LP_SMTP_TO="YOUR_EMAIL"
```

Then start `lp-autodev run`. This uses SMTP STARTTLS and emails only step instructions; secrets are not included in notification content. If SMTP is unavailable, all manual actions still appear in `lp-autodev status` and the dashboard.

## Manual approval workflow

Suppose Codex needs `META_APP_SECRET` in Render but it can continue coding the dashboard. The reviewer returns `manual` with the missing secret's name and setup steps, plus an independent `next_prompt`. LP AutoDev logs the manual blocker, emails you (if configured), marks the blocked task waiting, and schedules the independent task.

**After YOU enter the secret in the provider console**, run:

```powershell
lp-autodev status
lp-autodev resolve 1
```

This requeues the blocked task for verification; it never needs or reads the actual secret value from the email.

## Other commands

```powershell
lp-autodev status
lp-autodev tasks --project 1
lp-autodev pause 1
lp-autodev resume 1
lp-autodev review 1
lp-autodev retry 2     # only for an interrupted task, after inspecting changes
lp-autodev enqueue 1 --prompt "Add tests for the authentication flow"
lp-autodev run --steps 5
lp-autodev doctor
```

## Security and operational limits

- `codex exec --sandbox workspace-write` is used for coding; `--sandbox read-only` for review. **No `--yolo` or unrestricted/unsandboxed command execution**.
- Codex may have capabilities through tools/MCP configured on your workstation. Review those permissions before allowing automatic tasks. Do not give the agent direct production write credentials.
- If a model creates a code change that breaks verification, configured tests cause a `fix` task regardless of the reviewer's subjective completion claim.
- The local model's judgment and configured verification commands cannot guarantee production readiness. Backup, deploy and live customer-data actions need a separate explicit release process.
- There is a hard **30-iteration default cap** per project. The project enters `needs_review` at the cap. Increase the cap intentionally in SQLite/config if needed, rather than silently running forever.
- The app stores a bounded excerpt of Codex's final messages in SQLite; don't put secrets in goals or messages. Keep local database private and back it up.
- There is **no automatic GitHub push**, no browser ChatGPT automation, no agent-owned Gmail OAuth, no Render or Neon deployment integration in this version.
- ChatGPT/Codex plan usage is **limited**; using Codex through your eligible ChatGPT login can avoid separately billed API calls, but does not guarantee unlimited free usage. [Official non-interactive docs](https://learn.chatgpt.com/docs/non-interactive-mode).
- One autonomous run occurs locally on your machine, not in this ChatGPT session. It will not start automatically when you download the ZIP.

## Testing

```powershell
python -m unittest discover -s tests -v
```

## Architecture

```text
Owner high-level goal
  └── Local SQLite queue
      └── LP AutoDev supervisor loop
          ├── Codex execution turn (workspace-write)
          │   └── waits for turn.completed + process exit
          ├── Owner-configured verification checks
          ├── Codex independent review turn (read-only, schema-bound)
          │   └── decision: continue | fix | manual | blocked | complete
          ├── Manual-action queue → optional SMTP notification
          └── Next bounded task / pause / explicit completion
```

## Licensing

MIT. The package is original controller code and does not contain or relicense the code of any of the user's target applications.
