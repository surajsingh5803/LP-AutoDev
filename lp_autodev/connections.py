"""Only documented worker integrations. A web chat URL is reference-only."""
from __future__ import annotations
import re
from urllib.parse import urlparse

VALID_PROVIDERS = ("codex", "claude")


def validate_chat_url(raw: str) -> str:
    url = str(raw or "").strip()
    if not url:
        return ""
    if len(url) > 1200:
        raise ValueError("Chat reference URL is too long")
    parsed = urlparse(url)
    if parsed.scheme != "https" or parsed.hostname not in {"chatgpt.com", "chat.openai.com", "claude.ai"}:
        raise ValueError("Chat reference must be an HTTPS ChatGPT or Claude URL")
    if parsed.username or parsed.password or parsed.port not in (None, 443):
        raise ValueError("Chat reference contains unsupported credentials or port")
    if not re.match(r"^/[A-Za-z0-9_./%?=&+~-]*$", parsed.path) or parsed.fragment:
        raise ValueError("Chat URL contains unsupported path or fragment")
    return url


def github_clone_url(raw: str) -> str:
    """Only standard GitHub HTTPS repository URL; no credentials/options/other schemes."""
    url = str(raw or "").strip().rstrip("/")
    match = re.fullmatch(r"https://github\.com/([A-Za-z0-9][A-Za-z0-9-]{0,38})/([A-Za-z0-9_.-]{1,100})(?:\.git)?", url)
    if not match:
        raise ValueError("Enter a standard GitHub URL, e.g. https://github.com/owner/repo (no tokens)")
    owner, repo = match.groups()
    repo = repo.removesuffix(".git")
    if repo in {".", ".."}:
        raise ValueError("Invalid GitHub repository")
    return f"https://github.com/{owner}/{repo}.git"