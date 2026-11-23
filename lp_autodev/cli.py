"""Operator commands. The agent never auto-approves high-impact actions."""
from __future__ import annotations
import argparse
import json
import os
import sys
from pathlib import Path
from .storage import Store
from .supervisor import Supervisor
from .engine import CodexEngine, ClaudeEngine, DemoEngine
from .dashboard import serve
from .mailconfig import save_email_settings, save_password_to_keyring, settings, delivery_status
from .notifications import send_test_email, retry_unsent_notifications

DEFAULT_DB=Path.home()/".lp-autodev"/"state.sqlite3"


def main(argv=None):
    parser=argparse.ArgumentParser(prog="lp-autodev",description="LP AutoDev autonomous supervisor")
    parser.add_argument("--db",default=os.environ.get("LP_AUTODEV_DB",str(DEFAULT_DB)),help="Local SQLite state path")
    sub=parser.add_subparsers(dest="action",required=True)
    a=sub.add_parser("add",help="Add a local Git repository and a single high-level goal")
    a.add_argument("--provider",choices=("codex", "claude"),default="codex")
    a.add_argument("--chat-url",default="",help="Optional reference only; not a ChatGPT/Claude connection")
    a.add_argument("--name",required=True)
    a.add_argument("--repo",required=True)
    a.add_argument("--goal",required=True)
    a.add_argument("--check",action="append",default=[],help="JSON argv, e.g. '[\"python\",\"-m\",\"unittest\"]'")
    a.add_argument("--max-cycles",type=int,default=30)
    r=sub.add_parser("run",help="Run continuously or limit steps. Never interrupts active turns")
    r.add_argument("--project",type=int)
    r.add_argument("--steps",type=int)
    r.add_argument("--demo",action="store_true",help="Offline simulation only; no real code changes")
    r.add_argument("--interval",type=float,default=2)
    sub.add_parser("status",help="Show persisted projects, tasks and manual actions")
    t=sub.add_parser("tasks",help="Display task queue")
    t.add_argument("--project",type=int)
    for cmd in ("pause","resume","review"):
        pp=sub.add_parser(cmd,help={"pause":"Pause new tasks","resume":"Resume project","review":"Place project into human review"}[cmd])
        pp.add_argument("project",type=int)
    m=sub.add_parser("resolve",help="Confirm a user-only manual action was completed")
    m.add_argument("action_id",type=int)
    retry=sub.add_parser("retry",help="Explicitly retry an interrupted task after inspecting repo")
    retry.add_argument("task_id",type=int)
    task=sub.add_parser("enqueue",help="Add a specific instruction to a project")
    task.add_argument("project",type=int)
    task.add_argument("--prompt",required=True)
    ui=sub.add_parser("dashboard",help="Serve local Mission Control UI")
    ui.add_argument("--port",type=int,default=8765)
    sub.add_parser("doctor",help="Check Python, Codex and email configuration")
    email_setup=sub.add_parser("email-setup",help="Save NON-SECRET email settings on this PC")
    email_setup.add_argument("--host",required=True)
    email_setup.add_argument("--port",type=int,default=587)
    email_setup.add_argument("--username",default="")
    email_setup.add_argument("--sender",required=True)
    email_setup.add_argument("--recipient",required=True)
    sub.add_parser("email-password",help="Store password securely using the OS credential manager (optional keyring dependency)")
    sub.add_parser("email-test",help="Send a test message to the configured notification recipient")
    sub.add_parser("email-retry",help="Retry unsent OPEN manual-action notifications once")
    args=parser.parse_args(argv)
    if args.action=="email-setup":
        try:
            target=save_email_settings(args.host,args.port,args.username,args.sender,args.recipient)
        except ValueError as exc:
            print("Error:",exc,file=sys.stderr)
            return 2
        print("Saved non-secret SMTP settings to",target)
        print("To keep the password out of files, run: python -m pip install keyring; lp-autodev email-password")
        return 0
    if args.action=="email-password":
        from getpass import getpass
        try:
            user=settings()["username"]
            if not user:
                raise ValueError("Set --username using email-setup first")
            save_password_to_keyring(user,getpass("SMTP app password (not your normal account password): "))
        except (ValueError, RuntimeError, OSError) as exc:
            print("Error:",exc,file=sys.stderr)
            return 2
        print("SMTP password saved to OS credential store; not written to this repository.")
        return 0
    if args.action=="email-test":
        ok, message=send_test_email()
        print(message)
        return 0 if ok else 2
    if args.action=="dashboard":
        serve(args.db,port=args.port)
        return 0
    if args.action=="doctor":
        import shutil
        print("Python:",sys.version.split()[0])
        print("Codex CLI:",shutil.which("codex") or "NOT INSTALLED")
        print("Claude Code CLI:",shutil.which("claude") or "NOT INSTALLED (optional)")
        print("Chat URLs: references only (no website automation)")
        status=delivery_status()
        print("SMTP:","ready for delivery test" if status["ready"] else "needs configuration: " + ", ".join(status["missing"]))
        print("Database:",args.db)
        return 0
    s=Store(args.db)
    try:
        if args.action=="email-retry":
            summary=retry_unsent_notifications(s)
            print("Notification retry:",summary)
            return 0 if not summary["failed"] else 2
        if args.action=="add":
            checks=[json.loads(x) for x in args.check]
            if args.max_cycles<1:
                raise ValueError("--max-cycles must be >= 1")
            pid=s.add_project(args.name,args.repo,args.goal,checks,args.max_cycles,args.provider,args.chat_url)
            print(f"Project #{pid} created with task queue. Set verification commands with --check.")
        elif args.action=="run":
            engine=DemoEngine() if args.demo else None
            supervisor=Supervisor(s,engine)
            count=supervisor.run(args.project,args.steps,args.interval)
            print(f"Finished {count} execution/review cycle(s).")
        elif args.action=="status":
            for p in s.projects():
                print(f"#{p['id']} {p['name']}: {p['state']} | cycles={p['cycles']}/{p['max_cycles']}")
            for x in s.manual_actions():
                if x["status"]=="open":
                    print(f"MANUAL #{x['id']} project={x['project_id']}: {x['title']} | emailed={bool(x['emailed'])}")
        elif args.action=="tasks":
            for t in s.tasks(args.project):
                print(f"#{t['id']} project={t['project_id']} {t['status']} attempts={t['attempts']} {t['prompt'][:150]}")
        elif args.action in ("pause","resume","review"):
            states={"pause":"paused","resume":"active","review":"needs_review"}
            if not s.project(args.project):
                raise ValueError("Project not found")
            s.set_project(args.project,states[args.action])
            print(f"Project #{args.project} -> {states[args.action]}")
        elif args.action=="resolve":
            action=s.resolve_manual(args.action_id)
            print(f"Resolved manual action #{args.action_id}; dependent task requeued if needed.")
        elif args.action=="retry":
            item=s.task(args.task_id)
            if not item or item["status"]!="paused_interrupted":
                raise ValueError("Task must be paused_interrupted before explicit retry")
            s.set_task(args.task_id,"ready")
            print(f"Task #{args.task_id} requeued. Inspect previous changes to prevent duplication.")
        elif args.action=="enqueue":
            if not s.project(args.project):
                raise ValueError("Project not found")
            tid=s.add_task(args.project,args.prompt)
            print(f"Queued task #{tid}")
    except (ValueError,RuntimeError,json.JSONDecodeError) as exc:
        print("Error:",exc,file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("Stopped by owner; active step may require explicit retry.",file=sys.stderr)
        return 130
    finally:
        s.close()
    return 0


if __name__=="__main__":
    raise SystemExit(main())
