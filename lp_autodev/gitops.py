"""Opt-in publishing to feature branches only; never force-push or merge."""
from __future__ import annotations
import re
import subprocess
import uuid
from pathlib import Path
from .processenv import worker_environment

ALLOWED_EXTENSIONS = {
    '.py', '.js', '.jsx', '.ts', '.tsx', '.html', '.css', '.scss', '.json',
    '.md', '.txt', '.yaml', '.yml', '.toml', '.sh', '.ps1', '.sql', '.xml',
    '.svg', '.vue', '.go', '.rs', '.java', '.kt', '.rb', '.php', '.lock'
}
ALLOWED_NAMES = {'.gitignore', '.env.example', 'LICENSE', 'Dockerfile', 'Makefile'}
BLOCKED_SEGMENTS = {'node_modules', '.git', '.venv', '__pycache__', 'secrets',
                    'credentials', '.ssh', '.aws', '.config', 'private'}
BLOCKED_PATTERNS = ('id_rsa', 'id_ed25519', 'token', 'secret', 'password', 'credential')
SENSITIVE_CONTENT = re.compile(r'-----BEGIN [A-Z ]*PRIVATE KEY-----|github_pat_|ghp_[A-Za-z0-9]{30}|sk-proj-|sk-ant-', re.I)


def run_git(repo: str, *args: str, timeout=90):
    proc = subprocess.run(['git', '-C', str(repo), *args], capture_output=True,
                          encoding='utf-8', errors='replace', timeout=timeout, shell=False, env=worker_environment())
    if proc.returncode:
        raise RuntimeError(f"Git {' '.join(args[:3])} failed: {(proc.stderr or proc.stdout)[-400:]}")
    return proc.stdout


def prepare_feature_branch(repo: str) -> str:
    """Only call this after cloning into a new, isolated checkout."""
    if run_git(repo, 'status', '--porcelain').strip():
        raise ValueError('Git checkout is not clean. Feature branch creation stopped.')
    branch = 'lp-autodev/' + uuid.uuid4().hex[:12]
    run_git(repo, 'switch', '-c', branch)
    return branch


def safe_source_path(raw: str) -> bool:
    p = Path(raw.replace('\\', '/'))
    name = p.name
    parts = {part.lower() for part in p.parts}
    if not name or any(part in BLOCKED_SEGMENTS for part in parts):
        return False
    if name.lower().startswith('.env') and name != '.env.example':
        return False
    if any(x in name.lower() for x in BLOCKED_PATTERNS):
        return False
    return name in ALLOWED_NAMES or p.suffix.lower() in ALLOWED_EXTENSIONS


def publish_verified(repo: str, branch: str, task_id: int) -> str:
    """Commit allowlisted file changes and push this previously created feature branch.

    This is a best-effort safeguard, not a comprehensive secrets scanner. It
    refuses to publish files with high-risk patterns and never merges to main.
    """
    if not re.fullmatch(r'lp-autodev/[0-9a-f]{12}', branch):
        raise ValueError('Only LP AutoDev feature branches are publishable')
    current = run_git(repo, 'branch', '--show-current').strip()
    if current != branch:
        raise RuntimeError(f'Current branch {current!r} is not the project feature branch')
    if not run_git(repo, 'remote', 'get-url', 'origin').strip():
        raise RuntimeError('No origin remote configured')
    paths = set()
    for args in [('ls-files', '-m', '-z'), ('ls-files', '-d', '-z'),
                 ('ls-files', '--others', '--exclude-standard', '-z')]:
        paths.update(x for x in run_git(repo, *args).split('\0') if x)
    selected = sorted(p for p in paths if safe_source_path(p))
    if not selected:
        return 'No allowlisted source changes to publish'
    for relative in selected:
        path = Path(repo) / relative
        if path.is_symlink():
            raise RuntimeError('Symlink requires human review: ' + relative)
        if path.is_file():
            if path.stat().st_size > 2_000_000:
                raise RuntimeError('Large file requires human review: ' + relative)
            try:
                body = path.read_text(encoding='utf-8')
            except UnicodeError as exc:
                raise RuntimeError('Binary file requires human review: ' + relative) from exc
            if SENSITIVE_CONTENT.search(body):
                raise RuntimeError('Potential secret detected; manual review required: ' + relative)
    run_git(repo, 'add', '--', *selected)
    staged = [p for p in run_git(repo, 'diff', '--cached', '--name-only', '-z').split('\0') if p]
    if not staged:
        return 'No staged changes'
    # The AI worker or another application may have pre-staged other files.
    # Never accidentally commit such files via the generic git commit command.
    if any(not safe_source_path(p) or p not in selected for p in staged):
        raise RuntimeError('Unexpected or sensitive staged file detected; manual review required')
    # Respect the operator's Git identity instead of inventing an author.
    if not run_git(repo, 'config', '--get', 'user.email').strip():
        raise RuntimeError('Configure your Git user.email locally before auto-publish')
    run_git(repo, 'commit', '-m', f'LP AutoDev: verified task #{task_id}')
    run_git(repo, 'push', '--set-upstream', 'origin', branch, timeout=180)
    return f'Pushed verified task #{task_id} to origin/{branch}'
