"""Optional owner notifications via TLS-protected SMTP."""
import smtplib
from email.message import EmailMessage

from .mailconfig import delivery_status, settings, smtp_password


def _send(subject: str, body: str):
    status = delivery_status()
    if not status["ready"]:
        return False, "SMTP not configured: " + ", ".join(status["missing"])
    cfg = settings()
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = cfg["sender"]
    msg["To"] = cfg["recipient"]
    msg.set_content(body)
    try:
        # Always request STARTTLS before attempting authentication or delivery.
        with smtplib.SMTP(cfg["host"], cfg["port"], timeout=20) as server:
            server.ehlo()
            server.starttls()
            server.ehlo()
            if cfg["username"]:
                server.login(cfg["username"], smtp_password(cfg["username"]))
            server.send_message(msg)
        return True, "Email sent securely using STARTTLS"
    except (OSError, smtplib.SMTPException, ValueError) as exc:
        return False, f"SMTP delivery failed: {type(exc).__name__}: {exc}"


def send_manual_email(project_name, title, instructions, action_id):
    body = (f"Project: {project_name}\n\nManual action: {title}\n\n{instructions}\n\n"
            f"When finished, open Mission Control and confirm action #{action_id}, then resume the project.\n\n"
            "Never reply with passwords, API tokens, secret keys or environment-variable values.\n")
    return _send(f"[LP AutoDev] Manual action #{action_id} — {project_name}", body)


def send_test_email():
    return _send("[LP AutoDev] SMTP delivery test", "This is a test of LP AutoDev notifications. No action is required.")


def retry_unsent_notifications(store, mailer=send_manual_email):
    """Explicit owner-initiated retry, not a periodic email-spamming loop."""
    sent = failed = 0
    for action in store.manual_actions():
        if action["status"] != "open" or action["emailed"]:
            continue
        project = store.project(action["project_id"])
        if not project:
            continue
        success, detail = mailer(project["name"], action["title"], action["instructions"], action["id"])
        store.event(action["project_id"], action["task_id"], "notification_retry", detail)
        if success:
            store.execute("UPDATE manual_actions SET emailed=1 WHERE id=?", (action["id"],))
            sent += 1
        else:
            failed += 1
    return {"sent": sent, "failed": failed}
