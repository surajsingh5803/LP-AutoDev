"""Official Codex CLI execution. Does not scrape the ChatGPT website."""
from __future__ import annotations
import json
import os
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable
from .processenv import worker_environment


@dataclass
class RunResult:
    completed: bool
    exit_code: int
    text: str
    events: list
    error: str = ""


DECISION_SCHEMA = {
    "type": "object",
    "properties": {
        "decision": {"type": "string", "enum": ["continue", "fix", "manual", "complete", "blocked"]},
        "summary": {"type": "string"},
        "next_prompt": {"type": "string"},
        "manual_title": {"type": "string"},
        "manual_instructions": {"type": "string"},
        "evidence": {"type": "array", "items": {"type": "string"}},
        "risks": {"type": "array", "items": {"type": "string"}}
    },
    "required": ["decision", "summary", "next_prompt", "manual_title", "manual_instructions", "evidence", "risks"],
    "additionalProperties": False
}


class CodexEngine:
    def __init__(self, bin_path: str | None = None, on_event: Callable[[dict],None] | None = None):
        self.binary = bin_path or shutil.which("codex")
        self.on_event = on_event
        if not self.binary:
            raise RuntimeError("Codex CLI is not installed or not on PATH. Install: npm i -g @openai/codex; then run: codex login")

    def call(self, repo_path: str, prompt: str, writable=False, structured=False, timeout: int=5400):
        """Completion requires successful process exit AND turn.completed in JSONL."""
        with tempfile.TemporaryDirectory(prefix="lp_autodev_") as tmp:
            output_file = Path(tmp) / "last-message.json" if structured else Path(tmp) / "last-message.txt"
            cmd = [self.binary, "exec", "--json", "--sandbox", "workspace-write" if writable else "read-only",
                   "-C", repo_path, "--output-last-message", str(output_file)]
            if structured:
                schema_path = Path(tmp) / "schema.json"
                schema_path.write_text(json.dumps(DECISION_SCHEMA), encoding="utf-8")
                cmd.extend(["--output-schema", str(schema_path)])
            cmd.append(prompt)
            events, stderr_chunks, complete = [], [], False
            try:
                # shell=False prevents shell injection even with untrusted model-proposed prompts.
                process = subprocess.Popen(cmd, cwd=repo_path, stdout=subprocess.PIPE,
                                           stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace",
                                           env=worker_environment())
            except OSError as exc:
                return RunResult(False, -1, "", [], f"Cannot start Codex: {exc}")
            # stderr is read on a separate thread to avoid blocked subprocess pipes.
            # A watchdog enforces the deadline even when Codex emits no stdout at all.
            import threading
            timed_out = threading.Event()
            def enforce_deadline():
                if not stop_watchdog.wait(timeout):
                    timed_out.set()
                    try:
                        process.kill()
                    except OSError:
                        pass
            stop_watchdog = threading.Event()
            watchdog = threading.Thread(target=enforce_deadline, daemon=True)
            watchdog.start()
            def read_stderr():
                for line in process.stderr:
                    stderr_chunks.append(line)
            thread=threading.Thread(target=read_stderr,daemon=True)
            thread.start()
            try:
                for line in process.stdout:
                    try:
                        ev=json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    events.append(ev)
                    if len(events)>2000:
                        events=events[-1500:]
                    if ev.get("type")=="turn.completed":
                        complete=True
                    if self.on_event:
                        self.on_event(ev)
                code=process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                code=process.wait()
            finally:
                stop_watchdog.set()
                watchdog.join(timeout=2)
                thread.join(timeout=2)
                if process.stdout:
                    process.stdout.close()
                if process.stderr:
                    process.stderr.close()
            result_text=output_file.read_text(encoding="utf-8") if output_file.exists() else ""
            if not result_text:
                messages=[x.get("item",{}).get("text","") for x in events if x.get("type")=="item.completed" and x.get("item",{}).get("type")=="agent_message"]
                result_text=messages[-1] if messages else ""
            error="" if code==0 and complete and not timed_out.is_set() else (("Codex timed out. " if timed_out.is_set() else "Codex did not emit turn.completed or returned a nonzero exit code. ") + "".join(stderr_chunks)[-1500:])
            return RunResult(complete and code==0 and not timed_out.is_set(),code,result_text,events,error)

    def execute(self, repo_path, prompt):
        return self.call(repo_path,prompt,writable=True)

    def review(self, repo_path, prompt):
        return self.call(repo_path,prompt,writable=False,structured=True)


class DemoEngine:
    """Offline integration demo. Never claims any real code was changed."""
    def __init__(self):
        self.n = 0

    def execute(self, repo_path, prompt):
        self.n+=1
        return RunResult(True,0,"DEMO ONLY: simulated task completion; no repository files changed.",[{"type":"turn.completed"}])

    def review(self, repo_path, prompt):
        return RunResult(True,0,json.dumps({"decision":"manual","summary":"Demo cannot verify real implementation.","next_prompt":"","manual_title":"Connect official Codex CLI","manual_instructions":"Install the Codex CLI, sign in, and restart without --demo.","evidence":[],"risks":["No real code changes occurred"]}),[{"type":"turn.completed"}])


def verify_commands(repo_path, checks, timeout=300):
    """Only execute commands explicitly configured by the project owner."""
    result=[]
    for args in checks:
        try:
            p=subprocess.run(args, cwd=repo_path, capture_output=True, text=True,
                             timeout=timeout, shell=False, encoding="utf-8", errors="replace",
                             env=worker_environment())
            result.append({"command":args,"passed":p.returncode==0,
                           "returncode":p.returncode,"output":(p.stdout+p.stderr)[-4000:]})
        except (OSError, subprocess.TimeoutExpired) as exc:
            result.append({"command":args,"passed":False,"returncode":None,"output":str(exc)})
    return result


def parse_decision(result: RunResult):
    if not result.completed:
        raise ValueError(result.error or "Reviewer did not finish")
    data=json.loads(result.text)
    if not isinstance(data,dict):
        raise ValueError("Reviewer output must be a JSON object")
    if data.get("decision") not in {"continue","fix","manual","complete","blocked"}:
        raise ValueError("Reviewer decision is invalid")
    for field in ("summary","next_prompt","manual_title","manual_instructions"):
        if not isinstance(data.get(field),str):
            raise ValueError(f"Invalid {field}")
    for field in ("evidence", "risks"):
        if not isinstance(data.get(field), list) or any(not isinstance(item, str) for item in data[field]):
            raise ValueError(f"Invalid {field}; expected a list of strings")
    if data["decision"] == "complete" and not data["evidence"]:
        raise ValueError("Goal completion requires explicit review evidence")
    return data


class ClaudeEngine:
    """Official Claude Code print-mode worker; requires separately authenticated CLI.

    Nothing in this adapter scrapes claude.ai or takes over browser chat tabs.
    Write mode permits file edits within the chosen local checkout. It deliberately
    does not grant unattended Bash or unrestricted permission bypasses.
    Configured verification commands are executed by the supervisor instead.
    """
    def __init__(self, bin_path: str | None = None):
        self.binary = bin_path or shutil.which("claude")
        if not self.binary:
            raise RuntimeError("Claude Code CLI missing. Install Claude Code and run 'claude auth login'; or select Codex.")

    def call(self, repo_path: str, prompt: str, writable=False, structured=False, timeout=5400):
        cmd = [self.binary, "--print", "--output-format", "json",
               "--permission-mode", "acceptEdits" if writable else "plan",
               "--tools", "Read,Glob,Grep,Edit,Write" if writable else "Read,Glob,Grep"]
        if structured:
            cmd.extend(["--json-schema", json.dumps(DECISION_SCHEMA, separators=(",", ":"))])
        # Passing prompt via stdin avoids Windows command-line-length limitations.
        # The static positional instruction makes use of piped input explicit.
        cmd.append("Follow the complete task details provided via stdin. Finish one bounded task.")
        try:
            result = subprocess.run(cmd, cwd=repo_path, input=prompt,
                                    capture_output=True, text=True, timeout=timeout,
                                    shell=False, encoding="utf-8", errors="replace",
                                    env=worker_environment())
        except (OSError, subprocess.TimeoutExpired) as exc:
            return RunResult(False, -1, "", [], f"Claude Code did not finish: {exc}")
        if result.returncode != 0:
            return RunResult(False, result.returncode, "", [],
                             "Claude Code failed: " + result.stderr[-1800:])
        try:
            event = json.loads(result.stdout)
            if not isinstance(event, dict) or event.get("is_error") is True or event.get("type") not in (None, "result"):
                raise ValueError("Claude did not return a successful result envelope")
            output = event.get("structured_output") if structured else event.get("result", "")
            if structured and output is None:
                output = event.get("result", "")
            if isinstance(output, (dict, list)):
                output = json.dumps(output)
            if not isinstance(output, str) or not output.strip():
                raise ValueError("Claude returned an empty result")
            return RunResult(True, 0, output, [{"type": "turn.completed", "provider": "claude"}])
        except (ValueError, json.JSONDecodeError) as exc:
            return RunResult(False, result.returncode, "", [],
                             f"Claude output could not be validated: {exc}. " + result.stdout[-400:])

    def execute(self, repo_path, prompt):
        return self.call(repo_path, prompt, writable=True)

    def review(self, repo_path, prompt):
        return self.call(repo_path, prompt, writable=False, structured=True)
