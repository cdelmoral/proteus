"""Exercise Sentry enrollment with the real helper and a simulated vendor CLI."""

import json
from pathlib import Path
import shutil

from test_enroll import EnrollmentHarness, ROOT


class SentryEnrollmentTest(EnrollmentHarness):
    def setUp(self):
        super().setUp()
        helper = ".local/bin/proteus-enroll-sentry"
        shutil.copy2(ROOT / "dotfiles/home" / helper, self.guest / helper)
        self.binary = self.guest / ".local/share/proteus/sentry/sentry"
        self.binary.parent.mkdir(parents=True)
        self.binary.write_text("provisioned vendor binary")
        self.binary.chmod(0o755)
        self.cli_log = self.directory / "sentry-calls.jsonl"
        self.environment["TEST_SENTRY_LOG"] = str(self.cli_log)
        self.credential = self.guest / ".config/sentry/cli.db"
        # The launcher's place in the guest; the simulated CLI stands in for both.
        self.write_command(self.guest / ".local/bin/sentry", """
import json, os, pathlib, sys
args = sys.argv[1:]
with open(os.environ['TEST_SENTRY_LOG'], 'a') as log:
    log.write(json.dumps(args) + '\\n')
credential = pathlib.Path.home() / '.config/sentry/cli.db'
if args == ['auth', 'whoami']:
    # The real CLI starts an interactive login on auth errors when stdin is a TTY.
    assert not os.isatty(0)
    if not credential.exists() or credential.read_text() == 'revoked' or os.environ.get('TEST_WHOAMI_FAIL'):
        print('Error: Not authenticated', file=sys.stderr)
        sys.exit(10)
    print('user@example.test')
elif args == ['auth', 'login', '--force']:
    assert os.isatty(0) and os.isatty(1)
    print('URL:  https://sentry.example.test/oauth/device/?user_code=ABCD-EFGH')
    if os.environ.get('TEST_LOGIN_FAIL'):
        sys.exit(51)
    credential.parent.mkdir(parents=True, exist_ok=True)
    credential.write_text('guest-oauth-session')
else:
    sys.exit(91)  # No product probes, defaults, or scope changes.
""")

    def cli_calls(self):
        return [json.loads(line) for line in self.cli_log.read_text().splitlines()] if self.cli_log.exists() else []

    def test_fresh_enrollment_authorizes_guest(self):
        status, output = self.run_enroll("sentry", "custom-instance")
        self.assertEqual(status, 0, output)
        self.assertIn("macOS browser", output)
        self.assertIn("https://sentry.example.test/oauth/device/", output)
        self.assertIn("Enrolled Sentry in Lima instance 'custom-instance'", output)
        self.assertNotIn("guest-oauth-session", output)
        self.assertTrue(self.credential.exists())
        self.assertFalse((Path(self.environment["HOME"]) / ".config/sentry").exists())
        self.assertEqual(self.cli_calls(), [
            ["auth", "whoami"], ["auth", "login", "--force"], ["auth", "whoami"]])
        for call in self.calls():
            self.assertIn(call[0], ("list", "shell"))
            self.assertIn("custom-instance", call)
            if call[0] == "shell":
                self.assertIn("--start=false", call)

    def test_repeat_enrollment_preserves_healthy_authorization(self):
        self.credential.parent.mkdir(parents=True)
        self.credential.write_text("existing-oauth-session")
        status, output = self.run_enroll("sentry")
        self.assertEqual(status, 0, output)
        self.assertNotIn("macOS browser", output)
        self.assertEqual(self.credential.read_text(), "existing-oauth-session")
        self.assertEqual(self.cli_calls(), [["auth", "whoami"]])

    def test_rejected_authorization_is_replaced(self):
        self.credential.parent.mkdir(parents=True)
        self.credential.write_text("revoked")
        status, output = self.run_enroll("sentry")
        self.assertEqual(status, 0, output)
        self.assertEqual(self.credential.read_text(), "guest-oauth-session")
        self.assertIn(["auth", "login", "--force"], self.cli_calls())

    def test_failures_never_report_success(self):
        for failure in ("TEST_LOGIN_FAIL", "TEST_WHOAMI_FAIL"):
            with self.subTest(failure=failure):
                self.credential.unlink(missing_ok=True)
                status, output = self.run_enroll("sentry", **{failure: "1"})
                self.assertEqual(status, 1, output)
                self.assertNotIn("Enrolled Sentry", output)
                self.assertIn("Sentry Enrollment failed for Lima instance 'proteus'", output)
        self.assertIn("sentry auth whoami", output)

    def test_missing_terminal_or_vm_never_starts_login(self):
        status, output = self.run_enroll("sentry", terminal=False)
        self.assertEqual(status, 1, output)
        self.assertIn("interactive terminal", output)
        self.assertEqual(self.calls(), [])
        for vm_status in ("", "Stopped"):
            with self.subTest(vm_status=vm_status):
                status, output = self.run_enroll("sentry", TEST_VM_STATUS=vm_status)
                self.assertEqual(status, 1, output)
                self.assertTrue(all(call[0] == "list" for call in self.calls()))
        self.assertEqual(self.cli_calls(), [])

    def test_missing_cli_or_helper_requires_provisioning(self):
        for path in (self.guest / ".local/bin/sentry", self.binary,
                     self.guest / ".local/bin/proteus-enroll-sentry"):
            with self.subTest(path=path.name):
                missing = path.with_suffix(".missing")
                path.rename(missing)
                try:
                    status, output = self.run_enroll("sentry")
                    self.assertEqual(status, 1, output)
                    self.assertIn("Run ./provision first", output)
                    self.assertEqual(self.cli_calls(), [])
                finally:
                    missing.rename(path)
