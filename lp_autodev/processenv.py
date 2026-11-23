"""Remove supervisor-only notification credentials from untrusted child processes.

This reduces accidental leaks but is NOT an OS security boundary: a local coding
agent may still be able to inspect files accessible to the current Windows user.
"""
import os


def worker_environment():
    """Make a copy for subprocesses without the supervisor's email credentials."""
    return {name: value for name, value in os.environ.items()
            if not name.upper().startswith("LP_SMTP_")
            and name.upper() != "LP_AUTODEV_NOTIFY_CONFIG"}
