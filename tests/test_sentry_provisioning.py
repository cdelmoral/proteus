"""Run real Sentry CLI Ansible tasks and launcher with isolated vendor artifacts."""
import functools
import hashlib
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import threading
import unittest

from test_enroll import ROOT


class QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


# Simulate only the vendor binary: `--version` and the embedded-skill installer.
VENDOR = """#!/bin/sh
set -eu
[ "$SENTRY_CLI_NO_UPDATE_CHECK" = 1 ] && [ "$SENTRY_CLI_NO_TELEMETRY" = 1 ] || exit 93
case "$*" in
  --version)
    # Provisioning's candidate check must not open the enrolled credential store.
    [ -n "${TEST_LAUNCHER:-}" ] || { [ -n "${SENTRY_CONFIG_DIR:-}" ] &&
      [ "$SENTRY_CONFIG_DIR" != "$HOME/.config/sentry" ]; } || exit 94
    BROKEN
    echo VERSION ;;
  'cli setup --no-modify-path --no-completions --quiet')
    for root in "$HOME/.agents" "$HOME/.claude"; do
      [ -d "$root" ] || continue
      mkdir -p "$root/skills/sentry-cli"
      echo VERSION > "$root/skills/sentry-cli/SKILL.md"
    done ;;
  *) exit 91 ;;
esac
"""


@unittest.skipUnless(shutil.which('ansible-playbook'), 'Ansible is required')
class SentryProvisioningTest(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.directory = Path(self.temporary.name)
        self.home = self.directory / 'guest'
        (self.home / '.claude').mkdir(parents=True)
        self.installed = self.home / '.local/share/proteus/sentry/sentry'
        self.state = {}
        for relative in ['.config/sentry/cli.db', '.agents/skills/custom/SKILL.md',
                         '.claude/skills/custom/SKILL.md', '.bashrc']:
            path = self.home / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text('preserve ' + relative)
            self.state[path] = path.read_bytes()
        self.server = ThreadingHTTPServer(('127.0.0.1', 0), functools.partial(
            QuietHandler, directory=str(self.directory)))
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.url = f'http://127.0.0.1:{self.server.server_port}'
        self.playbook = self.directory / 'playbook.json'
        self.playbook.write_text(json.dumps([{
            'name': 'Exercise Sentry CLI Provisioning', 'hosts': 'all', 'gather_facts': False,
            'vars_files': [str(ROOT / 'provisioning/group_vars/all.yml')],
            'tasks': [{'ansible.builtin.import_tasks': str(ROOT / 'provisioning/tasks/sentry.yml')}]}]))
        self.variables = {
            'ansible_facts': {'system': 'Linux', 'architecture': 'aarch64', 'user_dir': str(self.home)},
            'ansible_python_interpreter': os.sys.executable,
            'sentry_release_url': self.url + '/release.json',
        }

    def release(self, version, digest=None, broken=False):
        binary = self.directory / 'sentry-linux-arm64'
        binary.write_text(VENDOR.replace('VERSION', version)
                          .replace('BROKEN', 'exit 42' if broken else ':'))
        (self.directory / 'release.json').write_text(json.dumps({
            'tag_name': version, 'assets': [
                {'name': 'sentry-linux-arm64.gz', 'browser_download_url': self.url + '/missing.gz',
                 'digest': 'sha256:' + '1' * 64},
                {'name': 'sentry-linux-arm64', 'browser_download_url': self.url + '/sentry-linux-arm64',
                 'digest': digest or 'sha256:' + hashlib.sha256(binary.read_bytes()).hexdigest()}]}))

    def provision(self, **variables):
        return subprocess.run(['ansible-playbook', '-i', 'localhost,', '-c', 'local',
                               str(self.playbook), '-e', json.dumps({**self.variables, **variables})],
                              capture_output=True, text=True, timeout=60)

    def run_launcher(self, *arguments):
        return subprocess.run([str(ROOT / 'dotfiles/home/.local/bin/sentry'), *arguments],
                              env={'HOME': str(self.home), 'PATH': '/usr/bin:/bin', 'TEST_LAUNCHER': '1'},
                              capture_output=True, text=True, timeout=10)

    def assert_state(self):
        for path, content in self.state.items():
            self.assertEqual(path.read_bytes(), content)

    def test_installs_repeats_and_updates_preserving_state(self):
        for version in ['0.45.0', '0.45.0', '0.46.0']:
            self.release(version)
            result = self.provision()
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            launched = self.run_launcher('--version')
            self.assertEqual(launched.returncode, 0, launched.stderr)
            self.assertEqual(launched.stdout.strip(), version)
            # The official skills reach both agent roots.
            for root in ['.agents', '.claude']:
                skill = self.home / root / 'skills/sentry-cli/SKILL.md'
                self.assertEqual(skill.read_text().strip(), version)
            self.assert_state()

    def test_fresh_guest_creates_the_universal_skill_root(self):
        shutil.rmtree(self.home / '.agents')
        del self.state[self.home / '.agents/skills/custom/SKILL.md']
        self.release('0.45.0')
        result = self.provision()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue((self.home / '.agents/skills/sentry-cli/SKILL.md').exists())

    def test_failed_download_or_candidate_preserves_previous_installation(self):
        self.installed.parent.mkdir(parents=True)
        self.installed.write_bytes(b'previous standalone installation')
        for options in [{'digest': 'missing-digest'},
                        {'digest': 'sha256:' + '0' * 64}, {'broken': True}]:
            with self.subTest(options=options):
                self.release('0.46.0', **options)
                result = self.provision()
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(self.installed.read_bytes(), b'previous standalone installation')
                self.assert_state()

    def test_rejects_unsupported_platform(self):
        self.release('0.45.0')
        result = self.provision(ansible_facts={
            'system': 'Linux', 'architecture': 'x86_64', 'user_dir': str(self.home)})
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(self.installed.exists())


class SentryLauncherTest(unittest.TestCase):
    def test_disables_updates_and_telemetry_and_forwards_arguments_and_status(self):
        with tempfile.TemporaryDirectory() as directory:
            binary = Path(directory) / '.local/share/proteus/sentry/sentry'
            binary.parent.mkdir(parents=True)
            binary.write_text('#!/bin/sh\n'
                              'printf "%s\\n" "$SENTRY_CLI_NO_UPDATE_CHECK" "$SENTRY_CLI_NO_TELEMETRY" "$@"\n'
                              'exit 37\n')
            binary.chmod(0o755)
            result = subprocess.run([str(ROOT / 'dotfiles/home/.local/bin/sentry'),
                                     'argument with spaces', '', '--json'],
                                    env={'HOME': directory, 'PATH': '/usr/bin:/bin',
                                         'SENTRY_CLI_NO_UPDATE_CHECK': '0'},
                                    capture_output=True, text=True, timeout=10)
            self.assertEqual(result.returncode, 37, result.stderr)
            self.assertEqual(result.stdout.splitlines(),
                             ['1', '1', 'argument with spaces', '', '--json'])
