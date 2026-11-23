"""Local persistence; secrets are never placed in the database."""
from __future__ import annotations
import json
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path


def timestamp() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Store:
    def __init__(self, path: str | Path):
        self.path = Path(path).expanduser().resolve()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(self.path), timeout=20)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA foreign_keys=ON")
        self.conn.executescript("""
        CREATE TABLE IF NOT EXISTS projects (
            id INTEGER PRIMARY KEY, name TEXT NOT NULL, repo_path TEXT NOT NULL,
            goal TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'active',
            verify_json TEXT NOT NULL DEFAULT '[]', max_cycles INTEGER NOT NULL DEFAULT 30,
            cycles INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS tasks (
            id INTEGER PRIMARY KEY, project_id INTEGER NOT NULL REFERENCES projects(id),
            prompt TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'ready',
            attempts INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL, last_error TEXT NOT NULL DEFAULT ''
        );
        CREATE TABLE IF NOT EXISTS runs (
            id INTEGER PRIMARY KEY, project_id INTEGER NOT NULL REFERENCES projects(id),
            task_id INTEGER NOT NULL REFERENCES tasks(id), phase TEXT NOT NULL,
            started_at TEXT NOT NULL, finished_at TEXT, outcome TEXT,
            output TEXT NOT NULL DEFAULT '', evidence TEXT NOT NULL DEFAULT '[]'
        );
        CREATE TABLE IF NOT EXISTS manual_actions (
            id INTEGER PRIMARY KEY, project_id INTEGER NOT NULL REFERENCES projects(id),
            task_id INTEGER REFERENCES tasks(id), title TEXT NOT NULL,
            instructions TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'open',
            emailed INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL,
            resolved_at TEXT
        );
        CREATE TABLE IF NOT EXISTS events (
            id INTEGER PRIMARY KEY, project_id INTEGER REFERENCES projects(id),
            task_id INTEGER REFERENCES tasks(id), kind TEXT NOT NULL,
            message TEXT NOT NULL, created_at TEXT NOT NULL
        );
        """)
        # Additive migrations preserve the owner's existing local database.
        columns = {row[1] for row in self.conn.execute("PRAGMA table_info(projects)")}
        if "provider" not in columns:
            self.conn.execute("ALTER TABLE projects ADD COLUMN provider TEXT NOT NULL DEFAULT 'codex'")
        if "chat_url" not in columns:
            self.conn.execute("ALTER TABLE projects ADD COLUMN chat_url TEXT NOT NULL DEFAULT ''")
        if "publish_branch" not in columns:
            self.conn.execute("ALTER TABLE projects ADD COLUMN publish_branch TEXT NOT NULL DEFAULT ''")
        self.conn.commit()

    def close(self):
        self.conn.close()

    def execute(self, sql, args=()):
        cur = self.conn.execute(sql, args)
        self.conn.commit()
        return cur

    def project(self, project_id):
        r = self.conn.execute("SELECT * FROM projects WHERE id=?", (project_id,)).fetchone()
        return dict(r) if r else None

    def projects(self):
        return [dict(r) for r in self.conn.execute("SELECT * FROM projects ORDER BY id")]

    def task(self, task_id):
        r = self.conn.execute("SELECT * FROM tasks WHERE id=?", (task_id,)).fetchone()
        return dict(r) if r else None

    def tasks(self, project_id=None):
        if project_id:
            q = self.conn.execute("SELECT * FROM tasks WHERE project_id=? ORDER BY id", (project_id,))
        else:
            q = self.conn.execute("SELECT * FROM tasks ORDER BY id")
        return [dict(r) for r in q]

    def manual_actions(self, project_id=None):
        if project_id:
            q = self.conn.execute("SELECT * FROM manual_actions WHERE project_id=? ORDER BY id DESC", (project_id,))
        else:
            q = self.conn.execute("SELECT * FROM manual_actions ORDER BY id DESC")
        return [dict(r) for r in q]

    def events(self, project_id=None, limit=60):
        if project_id:
            q = self.conn.execute("SELECT * FROM events WHERE project_id=? ORDER BY id DESC LIMIT ?", (project_id, limit))
        else:
            q = self.conn.execute("SELECT * FROM events ORDER BY id DESC LIMIT ?", (limit,))
        return [dict(r) for r in q]

    def add_project(self, name, repo_path, goal, verify_commands=None, max_cycles=30, provider="codex", chat_url="", publish_branch=""):
        repo = Path(repo_path).expanduser().resolve()
        if not repo.is_dir():
            raise ValueError(f"Repository directory not found: {repo}")
        if not (repo / ".git").exists():
            raise ValueError("Repository must already be a local Git checkout (.git missing).")
        if publish_branch and not re.fullmatch(r"lp-autodev/[0-9a-f]{12}", publish_branch):
            raise ValueError("Feature branch is invalid")
        if provider not in {"codex", "claude"}:
            raise ValueError("Worker must be codex or claude")
        from .connections import validate_chat_url
        chat_url = validate_chat_url(chat_url)
        if not 1 <= max_cycles <= 300:
            raise ValueError("Cycle budget must be 1 to 300")
        if not goal.strip():
            raise ValueError("A nonempty project goal is required.")
        # Safe verification commands are passed as argv arrays, not shell scripts.
        checks = verify_commands or []
        if any(not isinstance(x, list) or not x or any(not isinstance(y, str) or not y for y in x) for x in checks):
            raise ValueError("Checks must be lists of command arguments, e.g. [[\"python\",\"-m\",\"unittest\"]].")
        now = timestamp()
        cur = self.execute(
            "INSERT INTO projects(name,repo_path,goal,verify_json,max_cycles,created_at,updated_at,provider,chat_url,publish_branch) VALUES(?,?,?,?,?,?,?,?,?,?)",
            (name, str(repo), goal.strip(), json.dumps(checks), max_cycles, now, now, provider, chat_url, publish_branch))
        pid = cur.lastrowid
        self.add_task(pid, "Inspect the repository and start the first bounded milestone toward the project goal. Implement and verify one meaningful task, not an entire multi-day project. Summarize changed files, commands run, and outstanding work.")
        self.event(pid, None, "project_added", f"Created project {name} with goal: {goal[:180]}")
        return pid

    def add_task(self, project_id, prompt, status="ready"):
        now = timestamp()
        cur = self.execute("INSERT INTO tasks(project_id,prompt,status,created_at,updated_at) VALUES(?,?,?,?,?)",
                           (project_id, prompt.strip(), status, now, now))
        return cur.lastrowid

    def set_task(self, task_id, state, error=""):
        self.execute("UPDATE tasks SET status=?,last_error=?,updated_at=? WHERE id=?", (state,error,timestamp(),task_id))

    def set_project(self, project_id, state):
        self.execute("UPDATE projects SET state=?, updated_at=? WHERE id=?", (state,timestamp(),project_id))
        self.event(project_id, None, "project_state", f"State: {state}")

    def incr_cycles(self, project_id):
        self.execute("UPDATE projects SET cycles=cycles+1,updated_at=? WHERE id=?", (timestamp(),project_id))

    def begin_run(self, pid, tid, phase):
        return self.execute("INSERT INTO runs(project_id,task_id,phase,started_at) VALUES(?,?,?,?)",
                            (pid,tid,phase,timestamp())).lastrowid

    def finish_run(self, rid, outcome, output, evidence=None):
        self.execute("UPDATE runs SET finished_at=?,outcome=?,output=?,evidence=? WHERE id=?",
                     (timestamp(),outcome,output[:20000],json.dumps(evidence or []),rid))

    def event(self, pid, tid, kind, message):
        self.execute("INSERT INTO events(project_id,task_id,kind,message,created_at) VALUES(?,?,?,?,?)",
                     (pid,tid,kind,str(message)[:2000],timestamp()))

    def add_manual(self, pid, tid, title, instructions):
        existing = self.conn.execute("SELECT id FROM manual_actions WHERE project_id=? AND title=? AND status='open'",
                                     (pid,title)).fetchone()
        if existing:
            return existing[0]
        return self.execute("INSERT INTO manual_actions(project_id,task_id,title,instructions,created_at) VALUES(?,?,?,?,?)",
                            (pid,tid,title,instructions,timestamp())).lastrowid

    def resolve_manual(self, action_id):
        item = self.conn.execute("SELECT * FROM manual_actions WHERE id=?", (action_id,)).fetchone()
        if not item:
            raise ValueError(f"Unknown manual action {action_id}")
        self.execute("UPDATE manual_actions SET status='resolved',resolved_at=? WHERE id=?", (timestamp(),action_id))
        self.event(item["project_id"],item["task_id"],"manual_resolved",f"Resolved manual action {action_id}")
        if item["task_id"]:
            task = self.task(item["task_id"])
            if task and task["status"] == "waiting_manual":
                self.set_task(item["task_id"],"ready")
        return dict(item)

    def recent_context(self, pid, limit=8):
        rows=self.conn.execute("SELECT phase,outcome,substr(output,1,1600) AS output FROM runs WHERE project_id=? AND finished_at IS NOT NULL ORDER BY id DESC LIMIT ?",(pid,limit)).fetchall()
        return "\n".join(f"- {r['phase']} ({r['outcome']}): {r['output']}" for r in reversed(rows))

    def recover_interrupted(self):
        """Recover from process crashes; never assume prior AI turn completed."""
        for task in self.conn.execute("SELECT id,project_id FROM tasks WHERE status='running'").fetchall():
            self.set_task(task["id"], "paused_interrupted", "Worker was interrupted; requires explicit retry.")
            self.event(task["project_id"],task["id"],"interrupted","Interrupted run requires explicit retry; will not duplicate unknown changes.")

    def runs(self, project_id=None, limit=20):
        if project_id:
            rows=self.conn.execute("SELECT * FROM runs WHERE project_id=? ORDER BY id DESC LIMIT ?",(project_id,limit))
        else:
            rows=self.conn.execute("SELECT * FROM runs ORDER BY id DESC LIMIT ?",(limit,))
        return [dict(r) for r in rows]