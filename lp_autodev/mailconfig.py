"""Local SMTP settings. The password is kept out of the repository and config file.

Use the optional system keyring (Windows Credential Manager) or a process
LP_SMTP_PASSWORD environment variable. We never write passwords to disk.
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

SERVICE = "LP-AutoDev-SMTP"
FIELDS = {"host": "LP_SMTP_HOST", "port": "LP_SMTP_PORT", "username": "LP_SMTP_USER",
          "sender": "LP_SMTP_FROM", "recipient": "LP_SMTP_TO"}


def config_path() -> Path:
    return Path(os.getenv("LP_AUTODEV_NOTIFY_CONFIG", str(Path.home() / ".lp-autodev" / "notifications.json"))).expanduser()


def _email(value: str) -> bool:
    return bool(re.fullmatch(r"[^\s@<>]+@[^\s@<>]+\.[^\s@<>]+", value or ""))


def save_email_settings(host: str, port: int, username: str, sender: str, recipient: str) -> Path:
    host = host.strip()
    username = username.strip()
    sender = sender.strip()
    recipient = recipient.strip()
    if not re.fullmatch(r"[A-Za-z0-9.-]{1,253}", host) or host.startswith("-"):
        raise ValueError("Enter a valid SMTP host name")
    if not isinstance(port, int) or not 1 <= port <= 65535:
        raise ValueError("SMTP port must be between 1 and 65535")
    if not _email(sender) or not _email(recipient) or (username and not _email(username)):
        raise ValueError("Enter valid sender, recipient, and optional login email addresses")
    target = config_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = {"host": host, "port": port, "username": username,
               "sender": sender, "recipient": recipient}
    tmp = target.with_name(target.name + ".tmp")
    fd = os.open(tmp, os.O_CREAT | os.O_TRUNC | os.O_WRONLY, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, indent=2)
        handle.write("\n")
    os.replace(tmp, target)
    # Non-Windows platforms honor restrictive owner-only permissions.
    if os.name != "nt":
        target.chmod(0o600)
    return target


def settings() -> dict:
    data = {}
    target = config_path()
    if target.exists():
        raw = json.loads(target.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            raise ValueError("Notification configuration must be a JSON object")
        data = {key: raw.get(key) for key in FIELDS}
    resolved = {}
    for key, env_key in FIELDS.items():
        resolved[key] = os.getenv(env_key) or data.get(key) or (587 if key == "port" else "")
    resolved["port"] = int(resolved["port"])
    return resolved


def smtp_password(username: str) -> str:
    env_password = os.getenv("LP_SMTP_PASSWORD", "")
    if env_password:
        return env_password
    if not username:
        return ""
    try:
        import keyring  # Optional; installed with: python -m pip install keyring
        return keyring.get_password(SERVICE, username) or ""
    except Exception:
        # Missing backend, locked credential store or unavailable keyring.
        return ""


def save_password_to_keyring(username: str, password: str) -> None:
    if not username or not _email(username):
        raise ValueError("Configure a valid SMTP username before storing the password")
    if not password:
        raise ValueError("Cannot store an empty password")
    try:
        import keyring
    except ImportError as exc:
        raise RuntimeError("Install free Windows Credential Manager support: python -m pip install keyring") from exc
    keyring.set_password(SERVICE, username, password)


def delivery_status() -> dict:
    try:
        cfg = settings()
    except (ValueError, OSError, json.JSONDecodeError):
        return {"ready": False, "missing": ["valid local notification settings"], "mode": "SMTP STARTTLS"}
    missing = [key for key in ("host", "sender", "recipient") if not cfg[key]]
    if cfg["username"] and not smtp_password(cfg["username"]):
        missing.append("SMTP password in Windows Credential Manager or LP_SMTP_PASSWORD")
    return {"ready": not missing, "missing": missing, "mode": "SMTP STARTTLS",
            "sender": cfg["sender"], "recipient": cfg["recipient"]}
