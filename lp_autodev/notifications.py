"""SMTP notification transport: optional, no external Python libraries."""
import os
import smtplib
from email.message import EmailMessage


def send_manual_email(project_name, title, instructions, action_id):
    """Reads SMTP config only from environment. Never sends credentials in email."""
    keys=("LP_SMTP_HOST","LP_SMTP_FROM","LP_SMTP_TO")
    if any(not os.getenv(k) for k in keys):
        return False, "SMTP not configured; manual action saved locally."
    host=os.environ["LP_SMTP_HOST"]
    port=int(os.getenv("LP_SMTP_PORT","587"))
    msg=EmailMessage()
    msg["Subject"]=f"[LP AutoDev] Manual action #{action_id} — {project_name}"
    msg["From"]=os.environ["LP_SMTP_FROM"]
    msg["To"]=os.environ["LP_SMTP_TO"]
    msg.set_content(f"Project: {project_name}\n\nManual action: {title}\n\n{instructions}\n\n"+
                    f"When complete, open a terminal and run: lp-autodev resolve {action_id}\n\n"+
                    "Do not email passwords, tokens, secret keys or private environment-variable values.\n")
    user=os.getenv("LP_SMTP_USER")
    password=os.getenv("LP_SMTP_PASSWORD")
    try:
        # STARTTLS only; no credential transmission on plaintext channel.
        with smtplib.SMTP(host, port, timeout=20) as server:
            server.ehlo()
            server.starttls()
            server.ehlo()
            if user:
                if not password:
                    return False,"LP_SMTP_USER set without LP_SMTP_PASSWORD"
                server.login(user,password)
            server.send_message(msg)
        return True, "Sent"
    except (OSError,smtplib.SMTPException) as exc:
        return False, f"SMTP delivery failed: {type(exc).__name__}: {exc}"