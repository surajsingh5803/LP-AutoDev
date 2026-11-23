import os
import unittest
from unittest.mock import patch
from lp_autodev.processenv import worker_environment
from lp_autodev.engine import verify_commands
from unittest.mock import Mock

class ProcessEnvironmentTests(unittest.TestCase):
    def test_mail_password_and_settings_not_inherited_by_ai(self):
        with patch.dict(os.environ, {
            'LP_SMTP_PASSWORD': 'private-secret',
            'LP_SMTP_USER': 'private-user',
            'LP_AUTODEV_NOTIFY_CONFIG': '/private/notifications.json',
            'SAFE_VARIABLE': 'preserved',
        }):
            child = worker_environment()
        self.assertNotIn('LP_SMTP_PASSWORD', child)
        self.assertNotIn('LP_SMTP_USER', child)
        self.assertNotIn('LP_AUTODEV_NOTIFY_CONFIG', child)
        self.assertEqual(child['SAFE_VARIABLE'], 'preserved')

    def test_verification_subprocess_does_not_receive_notification_secrets(self):
        with patch.dict(os.environ, {"LP_SMTP_PASSWORD":"private-secret"}):
            with patch("lp_autodev.engine.subprocess.run") as runner:
                runner.return_value = Mock(returncode=0, stdout="ok", stderr="")
                result = verify_commands(".", [["python", "--version"]])
        self.assertTrue(result[0]["passed"])
        self.assertNotIn("LP_SMTP_PASSWORD", runner.call_args.kwargs["env"])
