import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from lp_autodev.mailconfig import save_email_settings, settings, delivery_status, smtp_password
from lp_autodev.notifications import send_test_email, retry_unsent_notifications
from lp_autodev.storage import Store


class EmailSetupTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "notifications.json"
        self.env = patch.dict(os.environ, {"LP_AUTODEV_NOTIFY_CONFIG": str(self.path)}, clear=True)
        self.env.start()

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()

    def test_nonsecret_settings_are_persisted_without_password(self):
        save_email_settings("smtp.gmail.com", 587, "account@example.com",
                            "account@example.com", "owner@example.com")
        content = self.path.read_text(encoding="utf-8")
        self.assertNotIn("password", content)
        self.assertEqual(settings()["recipient"], "owner@example.com")
        with patch("lp_autodev.mailconfig.smtp_password", return_value=""):
            result = delivery_status()
        self.assertFalse(result["ready"])
        self.assertIn("SMTP password", result["missing"][0])

    def test_rejects_invalid_addresses_and_host(self):
        for host, sender in [("evil/host", "sender@example.com"),
                             ("smtp.example.com", "invalid\nHeader: bad")]:
            with self.assertRaises(ValueError):
                save_email_settings(host, 587, "", sender, "owner@example.com")

    def test_env_override_and_secret_not_stored(self):
        save_email_settings("smtp.example.com", 587, "", "from@example.com", "to@example.com")
        with patch.dict(os.environ, {"LP_SMTP_TO": "override@example.com", "LP_SMTP_PASSWORD": "test-only-secret"}):
            self.assertEqual(settings()["recipient"], "override@example.com")
            self.assertEqual(smtp_password("user@example.com"), "test-only-secret")
        self.assertNotIn("test-only-secret", self.path.read_text(encoding="utf-8"))

    def test_secure_test_message_uses_starttls(self):
        save_email_settings("smtp.example.com", 587, "account@example.com",
                            "account@example.com", "owner@example.com")
        with patch.dict(os.environ, {"LP_SMTP_PASSWORD": "fake-app-password"}):
            with patch("lp_autodev.notifications.smtplib.SMTP") as smtp:
                result = send_test_email()
        self.assertTrue(result[0])
        server = smtp.return_value.__enter__.return_value
        server.starttls.assert_called_once()
        server.login.assert_called_once_with("account@example.com", "fake-app-password")
        message = server.send_message.call_args.args[0]
        self.assertEqual(message["To"], "owner@example.com")
        self.assertNotIn("fake-app-password", message.as_string())

    def test_retry_unsent_only_open_actions(self):
        repo = Path(self.tmp.name) / 'repo'
        repo.mkdir()
        (repo / '.git').mkdir()
        store = Store(Path(self.tmp.name) / 'state.sqlite3')
        try:
            pid = store.add_project("Demo", str(repo), "Software goal")
            tid = store.tasks(pid)[0]["id"]
            aid = store.add_manual(pid, tid, "Configure mail", "Open account settings")
            mailer = Mock(return_value=(True, "Sent"))
            self.assertEqual(retry_unsent_notifications(store, mailer), {"sent": 1, "failed": 0})
            self.assertEqual(retry_unsent_notifications(store, mailer), {"sent": 0, "failed": 0})
            self.assertEqual(mailer.call_count, 1)
            self.assertEqual(store.manual_actions()[0]["emailed"], 1)
        finally:
            store.close()


if __name__ == '__main__':
    unittest.main()
