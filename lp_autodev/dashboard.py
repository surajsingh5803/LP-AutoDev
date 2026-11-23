"""Interactive, loopback-only operator console for LP AutoDev.

Mutating routes require a per-server random CSRF token, same-origin requests,
JSON content type and a loopback Host header. Never publish this HTTP server.
"""
from __future__ import annotations

import hmac
import json
import re
import secrets
import shutil
import subprocess
import threading
import time
import uuid
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

from .storage import Store
from .connections import github_clone_url, validate_chat_url
from .gitops import prepare_feature_branch
from .supervisor import Supervisor
from .notifications import retry_unsent_notifications
from .mailconfig import delivery_status

MAX_REQUEST_BYTES = 64000


class WorkerController:
    """At most one locally managed supervisor thread per dashboard process."""

    def __init__(self, store_path):
        self.store_path = str(store_path)
        self._mutex = threading.Lock()
        self._thread = None
        self._wake = threading.Event()
        self.last_error = ""
        self.last_finished = ""

    def is_running(self):
        with self._mutex:
            return bool(self._thread and self._thread.is_alive())

    def info(self):
        return {"running": self.is_running(), "last_error": self.last_error,
                "last_finished": self.last_finished}

    def start(self):
        with self._mutex:
            if self._thread and self._thread.is_alive():
                self._wake.set()
                return "Worker already running; new tasks will be picked up after the current turn."
            self.last_error = ""
            self._wake.clear()
            self._thread = threading.Thread(target=self._run, daemon=True, name="lp-autodev-worker")
            self._thread.start()
            return "Worker started. The next instruction will begin when the queue is ready."

    def _run(self):
        store = Store(self.store_path)
        try:
            supervisor = Supervisor(store, None)
            while True:
                supervisor.run(interval=1)
                # Catch work created just as a completed worker was leaving.
                self._wake.clear()
                self._wake.wait(timeout=0.6)
                actionable = any(p["state"] == "active" and
                                 any(t["status"] == "ready" for t in store.tasks(p["id"]))
                                 for p in store.projects())
                if not actionable:
                    break
        except Exception as exc:
            self.last_error = f"{type(exc).__name__}: {exc}"
            try:
                store.event(None, None, "worker_error", self.last_error)
            except Exception:
                pass
        finally:
            self.last_finished = datetime.now(timezone.utc).isoformat(timespec="seconds")
            store.close()


def create_workspace(name, remote_url=""):
    """Create a private *local* Git workspace when no repo is supplied."""
    if not shutil.which("git"):
        raise ValueError("Git is missing. Install Git for Windows, then restart this dashboard.")
    base = Path.home() / "Documents" / "LP-AutoDev-Workspaces"
    base.mkdir(parents=True, exist_ok=True)
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:35] or "project"
    folder = base / f"{slug}-{uuid.uuid4().hex[:10]}"
    folder.mkdir(mode=0o700)
    try:
        if remote_url:
            remote = github_clone_url(remote_url)
            # Authenticate privately with Git Credential Manager / GitHub CLI on this PC.
            # Never embed a GitHub token in a URL or a goal.
            proc = subprocess.run(["git", "clone", "--", remote, str(folder)],
                                  capture_output=True, text=True, timeout=180, check=False)
            if proc.returncode != 0:
                raise ValueError(f"GitHub clone failed. Sign in using GitHub Desktop or Git Credential Manager: {proc.stderr[-350:]}")
            return str(folder)
        proc = subprocess.run(["git", "init", "-q", str(folder)],
                              capture_output=True, text=True, timeout=30, check=False)
        if proc.returncode != 0:
            raise ValueError(f"Git could not initialise the workspace: {proc.stderr[-300:]}")
        (folder / "README.md").write_text(
            f"# {name}\n\nLocally generated LP AutoDev development workspace.\n"
            "No GitHub remote is configured automatically.\n", encoding="utf-8")
        (folder / ".gitignore").write_text(".env\n.env.*\n!.env.example\n__pycache__/\nnode_modules/\n", encoding="utf-8")
        return str(folder)
    except Exception:
        # Avoid deleting a directory that may contain user data in unexpected conditions.
        raise


PAGE = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>LP AutoDev | Mission Control</title>
<style>
:root{color-scheme:dark;font-family:Inter,'Segoe UI',system-ui,sans-serif;background:#080c15;color:#edf3ff}
*{box-sizing:border-box}body{margin:0;min-height:100vh}button,input,textarea,select{font:inherit}
main{max-width:1320px;margin:auto;padding:32px 24px 72px}header,.between{display:flex;align-items:center;justify-content:space-between;gap:16px}
h1{font-size:31px;letter-spacing:-1.2px;margin:0}h2{font-size:19px;letter-spacing:-.3px;margin:0 0 15px}
h3{font-size:17px;margin:0 0 9px}.sub,.muted,.hint{color:#9aabc8}.sub{margin-top:7px;font-size:14px}.hint{font-size:12px;line-height:1.5}
.tag{font-size:12px;border:1px solid #384765;border-radius:99px;padding:9px 14px;color:#bbcae7;white-space:nowrap}
.live{color:#8eecc8;border-color:#2b8b70}.hero,.card,.stat{background:#111a2b;border:1px solid #273451;border-radius:17px}
.hero{padding:24px;margin:28px 0}.herohead{display:flex;justify-content:space-between;align-items:center;gap:14px;margin-bottom:15px}
textarea,input,select{width:100%;background:#0a1120;border:1px solid #364563;border-radius:10px;padding:12px 14px;color:#eff6ff;outline:none}
textarea:focus,input:focus{border-color:#9aabff;box-shadow:0 0 0 3px #6a7dff22}textarea{min-height:130px;resize:vertical;line-height:1.6}
label{display:block;color:#d9e5fb;font-size:13px;font-weight:600;margin-bottom:8px}label small{font-weight:400;color:#8ba0c5}
.field{margin-bottom:14px}.pair{display:grid;grid-template-columns:1fr 1fr;gap:14px}.row{display:flex;gap:10px;align-items:center;flex-wrap:wrap}
button{border:1px solid #405174;background:#1a2740;color:#eaf2ff;border-radius:10px;padding:10px 15px;cursor:pointer;font-weight:600}
button:hover{background:#293857}button:focus-visible{outline:3px solid #8f9fff;outline-offset:2px}button:disabled{opacity:.5;cursor:not-allowed}
.primary{background:#7c8cff;color:#071020;border-color:#9ba7ff}.primary:hover{background:#a0acff}
.critical{border-color:#825364;color:#ffbcbf}.critical:hover{background:#3c2230}.smallbtn{padding:8px 11px;font-size:12px}
.advanced{margin:16px 0;padding:14px;border:1px dashed #39496a;border-radius:11px}summary{cursor:pointer;font-size:13px;font-weight:600;color:#b6c8ef}
.stats{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:14px;margin:24px 0 34px}
.stat{padding:18px}.stat strong{font-size:28px;display:block;margin-top:7px}.stat span{color:#a6b8d7;font-size:13px}
.section{margin-top:34px}.projects{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:14px}.card{padding:19px}
.card-head{display:flex;justify-content:space-between;align-items:start;gap:12px}.desc{font-size:13px;line-height:1.55;color:#c0cce0;white-space:pre-wrap;overflow-wrap:anywhere}
.pill{display:inline-block;background:#223553;color:#a7d5ff;border-radius:99px;padding:5px 10px;font-size:11px}
.pill.completed{background:#163e33;color:#8ce4bc}.pill.paused{background:#41311f;color:#f7ca83}.pill.needs_review{background:#563a26;color:#f4c18a}
.project-meta{font-size:12px;color:#94a8cb;line-height:1.6;margin:12px 0;overflow-wrap:anywhere}
hr{border:0;border-top:1px solid #2a3650;margin:16px 0}.empty{color:#8498ba;font-size:14px}
.notice{margin-top:16px;padding:13px 15px;border-radius:10px;background:#142b29;border:1px solid #26574d;color:#b4f4df;font-size:13px}
.notice.error{background:#371e28;border-color:#763a50;color:#ffbcbc}
.tablewrap{overflow:auto;border:1px solid #273451;border-radius:15px;background:#10192a}
table{width:100%;border-collapse:collapse;text-align:left;font-size:12px}th,td{padding:11px 14px;border-bottom:1px solid #293550;vertical-align:top;max-width:480px;overflow-wrap:anywhere}
th{color:#a5b7d9;font-weight:600}td{color:#d7e2f7}tr:last-child td{border-bottom:0}
pre{white-space:pre-wrap;overflow-wrap:anywhere;font-size:12px;color:#b6c7e2}#busy{font-size:12px;color:#8de6d1}
dialog{background:#111a2b;border:1px solid #3c4d70;border-radius:16px;color:#edf3ff;padding:26px;width:min(690px,92vw);box-shadow:0 30px 80px #000a}dialog::backdrop{background:#000a}dialog textarea{min-height:210px}footer{margin-top:40px;font-size:12px;color:#8ea0bf;line-height:1.6}code{background:#202c43;padding:2px 5px;border-radius:4px}
@media(max-width:780px){.stats,.projects,.pair{grid-template-columns:1fr 1fr}.herohead{align-items:flex-start}main{padding:18px}}
@media(max-width:560px){.stats,.projects,.pair{grid-template-columns:1fr}header,.herohead{display:block}.tag{display:inline-block;margin-top:14px}h1{font-size:26px}}
</style></head><body><main>
<header><div><h1>LP AutoDev <span style="color:#97a3ff">/ Mission Control</span></h1>
<div class="sub">Give a goal. Supervise one completed AI task at a time. Intervene only when necessary.</div></div>
<div class="tag" id="status">Checking worker…</div></header>

<section class="hero"><div class="herohead"><div><h2>Give AutoDev a goal</h2>
<div class="sub">The supervisor will break your goal into milestones and review each completed worker turn before proceeding.</div></div>
<span class="pill">LOCAL DEVELOPMENT</span></div>
<form id="newProject"><div class="field"><label for="name">Project name</label>
<input id="name" maxlength="120" required placeholder="e.g. LP Forms Universal"></div>
<div class="field"><label for="goal">Your plan / overall goal</label>
<textarea id="goal" maxlength="16000" required placeholder="Describe exactly what to build, how it should work, restrictions, acceptance criteria, and what counts as finished..."></textarea></div>
<div class="pair"><div class="field"><label for="provider">AI development worker</label>
<select id="provider"><option value="codex">OpenAI Codex CLI (existing sign-in)</option><option value="claude">Claude Code CLI (separate sign-in required)</option></select>
<div class="hint">Uses official CLI integrations, not browser tab automation.</div></div>
<div class="field"><label for="chat_url">Existing ChatGPT / Claude chat link (reference only)</label>
<input id="chat_url" type="url" placeholder="https://chatgpt.com/c/... or https://claude.ai/chat/...">
<div class="hint">A chat link does not grant API access to that conversation or its connected apps.</div></div></div>
<details class="advanced"><summary>Advanced settings (optional)</summary><div style="height:16px"></div>
<div class="field"><label for="repo">Existing local Git repository folder <small>— leave blank to create a new local workspace</small></label>
<input id="repo" placeholder="C:\Projects\my-project"></div>
<div class="field"><label for="remote">Or clone a GitHub repository URL (when the local folder is blank)</label>
<input id="remote" type="url" placeholder="https://github.com/surajsingh5803/LP-AutoDev">
<div class="hint">Requires Git authentication on this PC.</div></div>
<div class="field"><label><input type="checkbox" id="auto_publish" style="width:auto;margin-right:8px"> Auto-publish verified code to a dedicated feature branch (opt-in)</label>
<div class="hint">Only for a fresh GitHub clone above. Automatically commits allowlisted files, pushes a feature branch, never merges or force-pushes.</div></div>
<div class="pair"><div class="field"><label for="checks">Verification command arguments (JSON array)</label>
<input id="checks" value="[]" placeholder='[["python","-m","unittest","discover","-s","tests"]]'>
<div class="hint">Checks are optional to begin. Completion requires at least one configured passing verification check. Do not enter shell commands.</div></div>
<div class="field"><label for="cycles">Maximum AI work/review cycles</label><input id="cycles" type="number" min="1" max="100" value="15"></div></div>
</details>
<div class="row"><button class="primary" id="createStart" type="submit">Create project &amp; start AI</button>
<button type="button" id="createDraft">Save project without starting</button>
<span class="hint">Runs locally using your selected CLI login. Does not connect to this ChatGPT tab or automatically push to GitHub.</span></div>
</form></section>

<div class="notice" id="message" style="display:none" role="status"></div>
<div class="stats"><div class="stat"><span>Projects</span><strong id="projectsCount">0</strong></div>
<div class="stat"><span>Tasks ready</span><strong id="readyCount">0</strong></div>
<div class="stat"><span>Manual actions</span><strong id="manualCount">0</strong></div>
<div class="stat"><span>Tasks completed</span><strong id="doneCount">0</strong></div></div>

<section class="section"><div class="between"><h2>Projects &amp; controls</h2><button class="smallbtn" id="refresh">Refresh now</button></div>
<div class="projects" id="projects"><p class="empty">No projects yet. Enter a goal above.</p></div></section>
<section class="section card" aria-label="Email notifications"><div class="between"><div><h2>Email notifications</h2><p id="emailStatus" class="muted">Checking local SMTP configuration…</p>
<p class="hint">Credentials are never entered in the dashboard. Configure SMTP once in PowerShell with <code>lp-autodev email-setup</code> and <code>lp-autodev email-password</code>, then run <code>lp-autodev email-test</code>.</p></div>
<button id="retryEmail" type="button">Retry unsent alerts</button></div></section>
<section class="section"><h2>Manual actions waiting for you</h2><div id="manual"><p class="empty">No manual actions.</p></div></section>
<section class="section"><h2>Current task queue</h2><div id="tasks" class="tablewrap"></div></section>
<section class="section"><h2>AI execution &amp; review reports</h2><div id="runs" class="tablewrap"></div></section>
<section class="section"><h2>Recent activity</h2><div id="events" class="tablewrap"></div></section>
<dialog id="editor"><h2 id="editTitle">Update project</h2><p class="hint" id="editHelp"></p>
<form id="editForm"><textarea id="editText" maxlength="16000" required></textarea>
<div class="row" style="margin-top:14px"><button class="primary" type="submit">Save change</button>
<button type="button" id="cancelEdit">Cancel</button></div></form></dialog>
<footer>This local dashboard does not inherit this ChatGPT conversation's apps or permissions. Clicking Pause prevents further tasks after the current AI turn finishes; it does not interrupt an active turn. Keep the PowerShell dashboard window running and your PC awake for continuous execution. Never enter secrets in goals or instructions.</footer>
</main><script>
const TOKEN=__LP_TOKEN__;
let current=null, requestBusy=false, editing=null;
function esc(s){let d=document.createElement('div');d.textContent=String(s??'');return d.innerHTML}
function note(text,bad=false){const el=document.getElementById('message');el.style.display='block';el.className='notice'+(bad?' error':'');el.textContent=text;el.scrollIntoView({block:'nearest',behavior:'smooth'});}
async function api(path,method='GET',data){const opts={method,headers:{}};if(method!=='GET'){opts.headers['Content-Type']='application/json';opts.headers['X-LP-Token']=TOKEN;opts.body=JSON.stringify(data||{});}
const r=await fetch(path,opts);let out;try{out=await r.json()}catch{throw new Error('Invalid response from local server')}
if(!r.ok)throw new Error(out.error||('HTTP '+r.status));return out}
async function act(path,data={}){if(requestBusy)return;requestBusy=true;try{const r=await api(path,'POST',data);note(r.message||'Saved successfully');await refresh();}catch(e){note(e.message,true)}finally{requestBusy=false}}
async function create(auto){if(requestBusy)return;const name=document.getElementById('name').value.trim(),goal=document.getElementById('goal').value.trim();
if(!name||!goal){note('Please enter both a project name and your overall goal.',true);return}
let checks;try{checks=JSON.parse(document.getElementById('checks').value||'[]')}catch{note('Verification commands must be a valid JSON array.',true);return}
const cycles=Number(document.getElementById('cycles').value);
requestBusy=true;const btn=document.getElementById('createStart');btn.disabled=true;
try{const r=await api('/api/projects','POST',{name,goal,repo_path:document.getElementById('repo').value.trim(),remote_url:document.getElementById('remote').value.trim(),provider:document.getElementById('provider').value,chat_url:document.getElementById('chat_url').value.trim(),auto_publish:document.getElementById('auto_publish').checked,checks,max_cycles:cycles,auto_start:auto});
note(r.message);document.getElementById('newProject').reset();document.getElementById('checks').value='[]';await refresh();}
catch(e){note(e.message,true)}finally{requestBusy=false;btn.disabled=false}}
document.getElementById('newProject').addEventListener('submit',e=>{e.preventDefault();create(true)});
document.getElementById('createDraft').addEventListener('click',()=>create(false));
document.getElementById('refresh').addEventListener('click',()=>refresh());
document.getElementById('retryEmail').addEventListener('click',()=>act('/api/email/retry'));
async function onProject(id,what){if(['instruction','goal','checks'].includes(what)){openEditor(id,what);return}
if(what==='pause'){await act('/api/projects/'+id+'/pause');return}
if(what==='budget'){const n=Number(window.prompt('New TOTAL maximum cycle budget (not additional cycles, up to 300):'));if(Number.isInteger(n)&&n>0)await act('/api/projects/'+id+'/budget',{max_cycles:n});return}
if(what==='start'){await act('/api/projects/'+id+'/start');return}}
function openEditor(id,mode){const p=(current?.projects||[]).find(x=>x.id===id);if(!p)return;
editing={id,mode};const titles={instruction:'Give the supervisor another instruction',goal:'Edit overall project goal',checks:'Configure verification checks'};
const help={instruction:'This instruction is queued. It will not interrupt the AI task currently in progress.',goal:'Changes take effect on subsequent AI turns, not an already-running turn.',checks:'Enter an array of argv arrays, e.g. [["python","-m","unittest","discover","-s","tests"]]. No shell command strings.'};
document.getElementById('editTitle').textContent=titles[mode];document.getElementById('editHelp').textContent=help[mode];
document.getElementById('editText').value=mode==='goal'?p.goal:mode==='checks'?JSON.stringify(JSON.parse(p.verify_json),null,2):'';
document.getElementById('editor').showModal();}
document.getElementById('cancelEdit').addEventListener('click',()=>document.getElementById('editor').close());
document.getElementById('editForm').addEventListener('submit',async e=>{e.preventDefault();if(!editing||requestBusy)return;
const {id,mode}=editing;let value=document.getElementById('editText').value.trim();let data={};
if(mode==='checks'){try{data.checks=JSON.parse(value)}catch{note('Verification checks must be valid JSON.',true);return}}
else data[mode==='goal'?'goal':'prompt']=value;
document.getElementById('editor').close();await act('/api/projects/'+id+'/'+(mode==='instruction'?'instruction':mode),data);});
async function resolveAction(id){if(confirm('Confirm that you completed manual action #'+id+' yourself? Do not enter secret values here.'))await act('/api/manual/'+id+'/resolve')}
async function retryTask(id){if(confirm('Review the repository changes before retrying. Re-running may repeat partially completed edits. Retry task #'+id+'?'))await act('/api/tasks/'+id+'/retry')}
function render(x){current=x;const ps=x.projects||[],ts=x.tasks||[],manual=x.manual_actions||[],events=x.events||[],runs=x.runs||[];
document.getElementById('projectsCount').textContent=ps.length;
document.getElementById('readyCount').textContent=ts.filter(t=>t.status==='ready').length;
document.getElementById('manualCount').textContent=manual.filter(t=>t.status==='open').length;
document.getElementById('doneCount').textContent=ts.filter(t=>t.status==='done').length;
const mail=x.email||{};document.getElementById('emailStatus').textContent=(mail.ready?'SMTP configured (delivery must still be tested)':'Not ready: '+(mail.missing||[]).join(', '))+' · '+manual.filter(m=>m.status==='open'&&!m.emailed).length+' unsent manual alert(s)';
const busy=(x.worker||{}).running;document.getElementById('status').className='tag'+(busy?' live':'');
document.getElementById('status').textContent=busy?'● AI worker running':'○ AI worker idle';
if(x.worker&&x.worker.last_error&&!document.getElementById('message').textContent)note('Worker error: '+x.worker.last_error,true);
document.getElementById('projects').innerHTML=ps.length?ps.map(p=>{
const pr=ts.filter(t=>t.project_id===p.id),running=pr.find(t=>t.status==='running');
return `<article class="card"><div class="card-head"><h3>${esc(p.name)}</h3><span class="pill ${esc(p.state)}">${esc(p.state)}</span></div>
<div class="desc">${esc(p.goal)}</div><div class="project-meta"><strong>Project #${p.id}</strong> · AI cycles: ${p.cycles}/${p.max_cycles}<br>Worker: ${esc(p.provider||'codex')}<br>${p.publish_branch?'Auto-publish branch: '+esc(p.publish_branch)+'<br>':''}Workspace: ${esc(p.repo_path)}<br>${p.chat_url?`Chat link: <a href="${esc(p.chat_url)}" target="_blank" rel="noopener noreferrer">Open reference (not connected)</a><br>`:''}${running?'Current task #'+running.id+': '+esc(running.prompt.slice(0,140)):'Ready tasks: '+pr.filter(t=>t.status==='ready').length}</div>
<div class="row">${p.state==='active'?`<button class="smallbtn critical" data-p="${p.id}" data-a="pause">Pause after current task</button>`:
`<button class="smallbtn primary" data-p="${p.id}" data-a="start">Start / Resume</button>`}
<button class="smallbtn" data-p="${p.id}" data-a="instruction">Add instruction</button><button class="smallbtn" data-p="${p.id}" data-a="goal">Edit goal</button><button class="smallbtn" data-p="${p.id}" data-a="checks">Verification checks</button>${p.cycles>=p.max_cycles?`<button class="smallbtn" data-p="${p.id}" data-a="budget">Increase cycle budget</button>`:''}</div></article>`}).join(''):'<p class="empty">No projects yet. Enter a goal above to create your first autonomous project.</p>';
const pending=manual.filter(m=>m.status==='open');
document.getElementById('manual').innerHTML=pending.length?pending.map(m=>`<article class="card" style="margin:12px 0"><div class="between"><h3>#${m.id} — ${esc(m.title)}</h3><span class="pill paused">Manual action</span></div>
<div class="desc">${esc(m.instructions)}</div><p class="project-meta">Project #${m.project_id} · Email ${m.emailed?'sent':'not sent (SMTP may not be configured)'}</p>
<button class="smallbtn primary" data-m="${m.id}">I completed this action</button></article>`).join(''):'<p class="empty">Nothing waiting on you.</p>';
const allTasks=ts.slice().reverse().slice(0,45);
document.getElementById('tasks').innerHTML=allTasks.length?`<table><thead><tr><th>Project / task</th><th>Status</th><th>Instruction</th><th>Action</th></tr></thead><tbody>${allTasks.map(t=>`<tr><td>#${t.project_id} / #${t.id}</td><td>${esc(t.status)}</td><td>${esc(t.prompt.slice(0,500))}${t.last_error?'<pre>'+esc(t.last_error.slice(0,400))+'</pre>':''}</td><td>${t.status==='paused_interrupted'?`<button class="smallbtn" data-r="${t.id}">Retry</button>`:''}</td></tr>`).join('')}</tbody></table>`:'<div class="card"><p class="empty">No tasks queued.</p></div>';
document.getElementById('runs').innerHTML=runs.length?`<table><thead><tr><th>Project / task</th><th>Phase</th><th>Result</th><th>AI report (excerpt)</th></tr></thead><tbody>${runs.slice(0,16).map(r=>`<tr><td>#${r.project_id} / #${r.task_id}</td><td>${esc(r.phase)}</td><td>${esc(r.outcome)}</td><td>${esc(r.output.slice(0,2200))}</td></tr>`).join('')}</tbody></table>`:'<div class="card"><p class="empty">No AI reports yet. Start a project to see its results here.</p></div>';
document.getElementById('events').innerHTML=events.length?`<table><thead><tr><th>Time (UTC)</th><th>Project</th><th>Event</th><th>Detail</th></tr></thead><tbody>${events.slice(0,40).map(ev=>`<tr><td>${esc(ev.created_at)}</td><td>${ev.project_id??'—'}</td><td>${esc(ev.kind)}</td><td>${esc(ev.message)}</td></tr>`).join('')}</tbody></table>`:'<div class="card"><p class="empty">No events yet.</p></div>';
// Event delegation means buttons work after refresh replaces project cards.
}
document.addEventListener('click',e=>{const b=e.target.closest('button');if(!b)return;
if(b.dataset.p)onProject(Number(b.dataset.p),b.dataset.a);
if(b.dataset.m)resolveAction(Number(b.dataset.m));
if(b.dataset.r)retryTask(Number(b.dataset.r));});
async function refresh(){try{render(await api('/api/state'))}catch(e){document.getElementById('status').textContent='Dashboard unavailable';}}
refresh();setInterval(refresh,5000);
</script></body></html>"""


def serve(store_path, host="127.0.0.1", port=8765):
    if host not in ("127.0.0.1", "localhost", "::1"):
        raise ValueError("The operator console must bind to localhost only.")
    token = secrets.token_urlsafe(32)
    html = PAGE.replace("__LP_TOKEN__", json.dumps(token)).encode("utf-8")
    worker = WorkerController(store_path)

    class Handler(BaseHTTPRequestHandler):
        def send_payload(self, status, payload):
            blob = json.dumps(payload).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(blob)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("X-Frame-Options", "DENY")
            self.end_headers()
            self.wfile.write(blob)

        def safe_host(self):
            # Prevent Host-header/DNS-rebinding attacks against an action-enabled local server.
            return self.headers.get("Host", "") in {
                f"127.0.0.1:{port}", f"localhost:{port}", f"[::1]:{port}"}

        def do_GET(self):
            if not self.safe_host():
                self.send_payload(403, {"error": "Invalid host"})
                return
            path = urlparse(self.path).path
            if path == "/":
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(html)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("Referrer-Policy", "no-referrer")
                self.send_header("X-Frame-Options", "DENY")
                self.send_header("Content-Security-Policy", "default-src 'self' 'unsafe-inline'; connect-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
                self.end_headers()
                self.wfile.write(html)
                return
            if path == "/api/state":
                s = Store(store_path)
                try:
                    state = {"projects": s.projects(), "tasks": s.tasks(),
                             "manual_actions": s.manual_actions(), "events": s.events(limit=60),
                             "runs": [{**r, "output": r["output"][-2500:]} for r in s.runs(limit=20)],
                             "worker": worker.info(), "email": delivery_status()}
                finally:
                    s.close()
                self.send_payload(200, state)
                return
            self.send_payload(404, {"error": "Not found"})

        def do_POST(self):
            if not self.safe_host():
                self.send_payload(403, {"error": "Invalid host"})
                return
            host_value = self.headers.get("Host", "")
            origin = self.headers.get("Origin", "")
            if origin != f"http://{host_value}":
                self.send_payload(403, {"error": "Cross-origin request blocked"})
                return
            if not hmac.compare_digest(self.headers.get("X-LP-Token", ""), token):
                self.send_payload(403, {"error": "Invalid local session token. Refresh the page."})
                return
            if self.headers.get("Content-Type", "").split(";")[0].lower() != "application/json":
                self.send_payload(415, {"error": "JSON required"})
                return
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if size < 0 or size > MAX_REQUEST_BYTES:
                    self.send_payload(413, {"error": "Request is too large"})
                    return
                data = json.loads(self.rfile.read(size).decode("utf-8"))
                if not isinstance(data, dict):
                    raise ValueError("Expected a JSON object")
                message = self.dispatch(urlparse(self.path).path, data)
                self.send_payload(200, {"message": message})
            except (ValueError, OSError, subprocess.TimeoutExpired) as exc:
                self.send_payload(400, {"error": str(exc)[:500]})
            except Exception as exc:
                self.send_payload(500, {"error": f"Unexpected server error: {type(exc).__name__}"})

        def dispatch(self, path, data):
            if path == "/api/email/retry":
                if not delivery_status()["ready"]:
                    raise ValueError("Configure email delivery and test it in PowerShell before retrying pending alerts")
                s = Store(store_path)
                try:
                    result = retry_unsent_notifications(s)
                finally:
                    s.close()
                return f"Unsent alerts: {result['sent']} delivered, {result['failed']} failed. Check Recent activity for details."
            if path == "/api/projects":
                name = str(data.get("name", "")).strip()
                goal = str(data.get("goal", "")).strip()
                if not name or len(name) > 120 or not goal or len(goal) > 16000:
                    raise ValueError("Enter a project name (up to 120 characters) and goal (up to 16,000 characters).")
                raw_repo = str(data.get("repo_path", "")).strip()
                if len(raw_repo) > 1024:
                    raise ValueError("Repository path is too long")
                checks = data.get("checks", [])
                if not isinstance(checks, list):
                    raise ValueError("Verification checks must be a JSON array")
                cycles = data.get("max_cycles", 15)
                if not isinstance(cycles, int) or not 1 <= cycles <= 100:
                    raise ValueError("Maximum cycles must be between 1 and 100")
                provider = str(data.get("provider", "codex"))
                if provider not in ("codex", "claude"):
                    raise ValueError("Choose Codex or Claude Code")
                chat_url = validate_chat_url(data.get("chat_url", ""))
                remote = str(data.get("remote_url", "")).strip()
                if raw_repo and remote:
                    raise ValueError("Use either a local Git checkout or a GitHub URL, not both")
                auto_start = data.get("auto_start") is True
                auto_publish = data.get("auto_publish") is True
                if auto_publish and (raw_repo or not remote):
                    raise ValueError("Auto-publish requires cloning a GitHub repository into a fresh isolated workspace")
                repo = raw_repo or create_workspace(name, remote)
                branch = prepare_feature_branch(repo) if auto_publish else ""
                s = Store(store_path)
                try:
                    pid = s.add_project(name, repo, goal, checks, cycles, provider, chat_url, branch)
                    if not auto_start:
                        s.set_project(pid, "paused")
                finally:
                    s.close()
                if auto_start:
                    return f"Project #{pid} created in {repo}. {worker.start()}"
                return f"Project #{pid} saved in {repo}. Click Start / Resume when ready."
            match = re.fullmatch(r"/api/projects/(\d+)/(start|pause|instruction|goal|checks|budget)", path)
            if match:
                pid = int(match.group(1))
                action = match.group(2)
                s = Store(store_path)
                try:
                    p = s.project(pid)
                    if not p:
                        raise ValueError("Project not found")
                    if action == "goal":
                        goal = str(data.get("goal", "")).strip()
                        if not goal or len(goal) > 16000:
                            raise ValueError("Goal must be 1 to 16,000 characters")
                        s.execute("UPDATE projects SET goal=?,updated_at=datetime('now') WHERE id=?", (goal, pid))
                        s.event(pid, None, "goal_updated", "Owner updated the overall goal")
                        return "Goal updated. The change applies to the next AI turn, not a task already in progress."
                    if action == "checks":
                        checks = data.get("checks")
                        if not isinstance(checks, list) or any(not isinstance(c, list) or not c or any(not isinstance(a, str) or not a for a in c) for c in checks):
                            raise ValueError("Checks must be JSON arrays of command arguments")
                        s.execute("UPDATE projects SET verify_json=?,updated_at=datetime('now') WHERE id=?", (json.dumps(checks), pid))
                        s.event(pid, None, "checks_updated", "Owner updated verification commands")
                        return "Verification checks saved. The supervisor will run them during the next review."
                    if action == "budget":
                        cycles = data.get("max_cycles")
                        if not isinstance(cycles, int) or not p["cycles"] < cycles <= 300:
                            raise ValueError("New maximum must exceed cycles already used, and be at most 300")
                        s.execute("UPDATE projects SET max_cycles=?,updated_at=datetime('now') WHERE id=?", (cycles, pid))
                        s.event(pid, None, "budget_changed", f"Owner increased cycle budget to {cycles}")
                        return "Cycle budget updated. Click Start / Resume to continue."
                    if action == "instruction":
                        prompt = str(data.get("prompt", "")).strip()
                        if not prompt or len(prompt) > 16000:
                            raise ValueError("Instruction must be between 1 and 16,000 characters")
                        tid = s.add_task(pid, prompt)
                        s.event(pid, tid, "instruction_added", "Owner queued an additional instruction")
                        return f"Instruction queued as task #{tid}. It will not interrupt any task currently running."
                    if action == "pause":
                        s.set_project(pid, "paused")
                        return "Project paused for new tasks. A currently running AI turn will finish first."
                    if p["state"] == "completed":
                        raise ValueError("Completed project cannot be automatically restarted; create a new project or queue a separate goal.")
                    if p["cycles"] >= p["max_cycles"]:
                        raise ValueError("Cycle budget exhausted. Review the project before increasing its budget.")
                    s.set_project(pid, "active")
                finally:
                    s.close()
                return worker.start()
            match = re.fullmatch(r"/api/manual/(\d+)/resolve", path)
            if match:
                s = Store(store_path)
                try:
                    aid = int(match.group(1))
                    row = next((x for x in s.manual_actions() if x["id"] == aid), None)
                    if not row or row["status"] != "open":
                        raise ValueError("Manual action is already resolved or does not exist")
                    s.resolve_manual(aid)
                finally:
                    s.close()
                return f"Manual action #{aid} recorded as resolved. Resume the project to verify the result."
            match = re.fullmatch(r"/api/tasks/(\d+)/retry", path)
            if match:
                s = Store(store_path)
                try:
                    tid = int(match.group(1))
                    task = s.task(tid)
                    if not task or task["status"] != "paused_interrupted":
                        raise ValueError("Only interrupted tasks can be retried")
                    s.set_task(tid, "ready")
                    s.event(task["project_id"], tid, "owner_retry", "Retry explicitly approved")
                finally:
                    s.close()
                return f"Task #{tid} returned to the queue. Resume the project to execute."
            raise ValueError("Unsupported action")

        def log_message(self, fmt, *args):
            pass

    server = ThreadingHTTPServer((host, port), Handler)
    print(f"LP AutoDev Mission Control: http://{host}:{port}", flush=True)
    print("Local-only. Keep this terminal open while autonomous work is running.", flush=True)
    try:
        server.serve_forever()
    finally:
        server.server_close()
