"""One bounded step at a time. No overlap, no interruption, no blind 'continue'."""
from __future__ import annotations
import json
import os
import time
from pathlib import Path
from .engine import parse_decision, verify_commands, CodexEngine, ClaudeEngine
from .notifications import send_manual_email
from .storage import Store
from .lock import RunnerLock
from .gitops import publish_verified


EXEC_INSTRUCTIONS = """You are the AI developer controlled by LP AutoDev. The OWNER'S OVERALL GOAL is:
{goal}

YOUR SINGLE CURRENT TASK:
{task}

PRIOR PROJECT HISTORY (may be incomplete; check repository directly):
{history}

Rules:
- Perform ONE substantial, bounded task then finish this turn. LP AutoDev will decide the next step.
- Do not wait for the supervisor to send another message while this turn is active.
- Inspect existing code before editing and do not silently invent test results.
- Work within this repository. Avoid destructive commands, live production deployments,
  paid services, broad permission changes, and secret changes.
- If an environment secret is needed, state only its variable name and setup steps;
  never request or print its value. Do everything possible without it first.
- Include changed files, test results, what remains, blockers and exact evidence in your final message.
"""

REVIEW_INSTRUCTIONS = """You are an INDEPENDENT development supervisor. You MUST NOT modify files.
Assess whether the execution achieved a meaningful milestone for the OVERALL GOAL.
Do NOT assume a worker's claim is true; inspect the repository and evidence if possible.

OVERALL GOAL:
{goal}
CURRENT TASK:
{task}
WORKER REPORT:
{report}
VERIFICATION CHECKS (commands were explicitly configured by owner):
{verification}
RECENT HISTORY:
{history}

Return ONLY the required structured JSON review (schema is supplied).
Possible decisions:
- fix: Something specific failed; next_prompt gives exact repair plan.
- continue: Current task is complete but goal has a next independent bounded milestone; next_prompt must be concrete.
- manual: A specific user-only action is required now; manual_title and manual_instructions explain it. If independent work is possible, next_prompt must describe that independent task.
- blocked: No progress possible; describe next owner action, manual_title and manual_instructions must not be empty.
- complete: All acceptance criteria have evidence and configured tests pass. No important outstanding blockers.
Only use complete when implementation is verified, NOT merely when worker says "done".
If no configured checks exist, do not claim complete: provide a next_prompt to implement appropriate verification.
Never recommend bypassing permissions, sharing secrets in email, or changing production without consent.
Do not repeat an identical next_prompt indefinitely; when blocked, identify a manual path.
"""


class Supervisor:
    def __init__(self, store: Store, engine, mailer=send_manual_email):
        self.store=store
        self.engine=engine
        self.mailer=mailer

    def _notify(self, project, task_id, title, instructions):
        action_id=self.store.add_manual(project["id"],task_id,title,instructions)
        row=next(x for x in self.store.manual_actions(project["id"]) if x["id"]==action_id)
        if not row["emailed"]:
            ok, detail=self.mailer(project["name"],title,instructions,action_id)
            if ok:
                self.store.execute("UPDATE manual_actions SET emailed=1 WHERE id=?",(action_id,))
            self.store.event(project["id"],task_id,"notification",detail)
        return action_id

    def _interrupted(self, project, task, title, details):
        """Never silently strand a project with no ready tasks after worker failure."""
        self.store.set_task(task["id"], "paused_interrupted", details[:1800])
        self.store.set_project(project["id"], "needs_review")
        self._notify(project, task["id"], title, details[:1800] +
                     "\nReview the last run and inspect the checkout before explicitly retrying this task.")

    def step(self, project_id: int) -> str:
        project=self.store.project(project_id)
        if not project:
            raise ValueError(f"Unknown project #{project_id}")
        if project["state"]!="active":
            return f"Project {project_id} is {project['state']}"
        if project["cycles"]>=project["max_cycles"]:
            self.store.set_project(project_id,"needs_review")
            self._notify(project,None,"Cycle budget exhausted","Review project progress, increase max_cycles if appropriate, and resume.")
            return "Cycle budget exhausted"
        task=next((x for x in self.store.tasks(project_id) if x["status"]=="ready"),None)
        if not task:
            if any(x["status"]=="waiting_manual" for x in self.store.tasks(project_id)):
                return "Waiting on manual actions; no independent tasks ready"
            return "No ready tasks"
        self.store.set_task(task["id"],"running")
        self.store.execute("UPDATE tasks SET attempts=attempts+1 WHERE id=?",(task["id"],))
        self.store.event(project_id,task["id"],"task_started",task["prompt"][:300])
        history=self.store.recent_context(project_id)
        instructions=EXEC_INSTRUCTIONS.format(goal=project["goal"],task=task["prompt"],history=history)
        if project.get("chat_url"):
            # It is context only, never an automated browser session.
            instructions += "\nOwner supplied reference chat URL (not a connected session): " + project["chat_url"] + "\n"
        run_id=self.store.begin_run(project_id,task["id"],"execute")
        try:
            provider=project.get("provider", "codex")
            engine = self.engine or (ClaudeEngine() if provider == "claude" else CodexEngine())
            execution=engine.execute(project["repo_path"],instructions)
        except Exception as exc:
            self.store.finish_run(run_id,"failed",str(exc))
            self._interrupted(project,task,"AI worker failed",str(exc))
            self.store.event(project_id,task["id"],"engine_failed",str(exc))
            return f"Execution error: {exc}"
        self.store.finish_run(run_id,"complete" if execution.completed else "failed",execution.text, [e.get("type") for e in execution.events[-10:]])
        if not execution.completed:
            self._interrupted(project,task,"Incomplete AI task",execution.error or "No confirmed completion event")
            self.store.event(project_id,task["id"],"incomplete_turn",execution.error)
            return "AI turn did not finish; paused to avoid overlap or duplicate work"

        # The next review only starts after the execution process fully exits.
        checks=json.loads(project["verify_json"])
        verification=verify_commands(project["repo_path"],checks)
        review_prompt=REVIEW_INSTRUCTIONS.format(goal=project["goal"],task=task["prompt"],
                           report=execution.text[-12000:],verification=json.dumps(verification,indent=2),history=history)
        review_id=self.store.begin_run(project_id,task["id"],"review")
        try:
            review=engine.review(project["repo_path"],review_prompt)
            decision=parse_decision(review)
        except Exception as exc:
            self.store.finish_run(review_id,"failed",str(exc))
            self._interrupted(project,task,"AI review failed",f"Review failed: {exc}")
            self.store.event(project_id,task["id"],"review_failed",str(exc))
            return f"Review failed: {exc}"
        self.store.finish_run(review_id,"complete",json.dumps(decision),decision["evidence"])
        self.store.incr_cycles(project_id)
        mode=decision["decision"]
        self.store.event(project_id,task["id"],"decision",mode+": "+decision["summary"][:500])
        failed_checks=[x for x in verification if not x["passed"]]
        if failed_checks and mode in ("complete", "continue"):
            mode="fix"
            decision["next_prompt"]="Fix the failing configured verification checks: "+json.dumps(failed_checks)[:3000]
            self.store.event(project_id,task["id"],"review_override","Completion rejected: configured checks failed")
        if mode=="complete" and not checks:
            mode="continue"
            decision["next_prompt"]="Implement and configure at least one reproducible verification command for the project before requesting goal completion."
        # Opt-in auto-publish only after a successful configured verification.
        # Never force-push, merge, or touch main. Failed publishing becomes a
        # manual task while independent development can continue.
        if mode in ("continue", "complete") and project.get("publish_branch") and checks and not failed_checks and not any(a["status"] == "open" for a in self.store.manual_actions(project_id)):
            try:
                result = publish_verified(project["repo_path"], project["publish_branch"], task["id"])
                self.store.event(project_id, task["id"], "git_publish", result)
            except Exception as exc:
                self._notify(project, task["id"], "Feature branch publishing requires attention", str(exc))
        if mode=="complete" and any(x["status"]=="open" for x in self.store.manual_actions(project_id)):
            mode="blocked"
            decision["manual_title"]="Outstanding manual approvals"
            decision["manual_instructions"]="Resolve the existing manual actions and rerun verification."
        if mode=="complete":
            self.store.set_task(task["id"],"done")
            self.store.set_project(project_id,"completed")
            return "Goal verified complete"
        if mode in ("continue","fix"):
            new=decision["next_prompt"].strip()
            if not new:
                self._interrupted(project,task,"Reviewer gave no next task","Reviewer offered no next prompt")
                return "Reviewer omitted next prompt; paused"
            duplicates=[x for x in self.store.tasks(project_id) if x["prompt"].strip()==new]
            if len(duplicates)>=2:
                self._interrupted(project,task,"Repeated task loop", "The supervisor generated the same task repeatedly. Inspect the task log and provide a new direction.")
                return "Repeated task loop stopped"
            self.store.set_task(task["id"],"done")
            self.store.add_task(project_id,new)
            return f"Decision {mode}; queued next milestone"
        if mode in ("manual","blocked"):
            title=decision["manual_title"].strip() or "Manual action required"
            details=decision["manual_instructions"].strip() or decision["summary"]
            self._notify(project,task["id"],title,details)
            self.store.set_task(task["id"],"waiting_manual")
            independent=decision["next_prompt"].strip()
            if independent and mode=="manual":
                self.store.add_task(project_id,independent)
                return "Manual action recorded; independent work queued"
            return "Manual action recorded; project waiting for owner"
        self._interrupted(project,task,"Unknown reviewer decision","AI review returned an unsupported decision")
        return "Unknown reviewer decision"

    def run(self, project_id=None, max_steps=None, interval=2):
        """Round robin across active projects; bounded tasks; owner can Ctrl+C safely."""
        with RunnerLock(self.store.path):
            self.store.recover_interrupted()
            count=0
            while max_steps is None or count<max_steps:
                projects=[p for p in self.store.projects() if p["state"]=="active"]
                available=[p for p in projects if any(t["status"]=="ready" for t in self.store.tasks(p["id"]))]
                if project_id is not None:
                    available=[p for p in available if p["id"]==project_id]
                if not available:
                    return count
                for project in available:
                    if max_steps is not None and count>=max_steps:
                        break
                    try:
                        message=self.step(project["id"])
                    except KeyboardInterrupt:
                        raise
                    except Exception as exc:
                        self.store.event(project["id"],None,"supervisor_error",str(exc))
                        message=f"Supervisor error: {exc}"
                    print(f"[Project {project['id']}] {message}",flush=True)
                    count+=1
                if interval and (max_steps is None or count<max_steps):
                    time.sleep(interval)
            return count
