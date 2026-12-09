"""Tests for launcher.py — the all-in-one entry point.

Pure stdlib module; these tests drive it through its two documented seams:
  * `launcher.run`  — the single subprocess seam (monkeypatched here, same
    spirit as scripts/tests/firewall_test.sh but without PATH shims)
  * env hooks       — TABULATION_UFW_CONF (hermetic ufw.conf), 
    TABULATION_FIREWALL_TEST_ROOT=1 (skip the root check),
    TABULATION_FIREWALL_CIDR (explicit scope override)

No root, no network, no venv needed: `python manage.py test tabapp` runs them.
"""
import os
import socket
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import launcher  # noqa: E402


def cp(stdout="", rc=0):
    return subprocess.CompletedProcess(["stub"], rc, stdout=stdout, stderr="")


class EnvCase(unittest.TestCase):
    """Base that isolates the env hooks launcher.py reads."""

    HOOKS = ("TABULATION_UFW_CONF", "TABULATION_FIREWALL_TEST_ROOT",
             "TABULATION_FIREWALL_CIDR", "TABULATION_PORT")

    def setUp(self):
        saved = {k: os.environ.get(k) for k in self.HOOKS}
        self.addCleanup(self._restore, saved)
        # Firewall paths must not demand root inside tests.
        os.environ["TABULATION_FIREWALL_TEST_ROOT"] = "1"

    def _restore(self, saved):
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def make_run(responses):
    """Build a fake launcher.run dispatching on command prefix.

    responses: dict keyed by a tuple of leading tokens, e.g. ("ufw", "status").
    Records every call in .calls so assertions can check what WOULD run.
    """
    calls = []

    def fake(args, capture=False, env=None):
        cmd = [str(a) for a in args]
        calls.append(cmd)
        # Longest matching prefix wins, so ("ufw","status") doesn't shadow
        # ("ufw","status","numbered").
        for prefix in sorted(responses, key=len, reverse=True):
            if tuple(cmd[:len(prefix)]) == prefix:
                out = responses[prefix]
                return cp(out) if isinstance(out, str) else out
        return cp("")

    fake.calls = calls
    return fake


class VersionAndHashTests(EnvCase):
    def test_read_version_from_file(self):
        self.assertEqual(launcher.read_version(), (REPO_ROOT / "VERSION").read_text().strip())

    def test_req_hash_is_sha256_of_requirements(self):
        import hashlib
        expected = hashlib.sha256((REPO_ROOT / "requirements.txt").read_bytes()).hexdigest()
        self.assertEqual(launcher._req_hash(), expected)


class PortProbeTests(EnvCase):
    def test_detects_listening_port(self):
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
        try:
            self.assertTrue(launcher.port_in_use(port))
        finally:
            s.close()

    def test_free_port(self):
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
        s.close()
        self.assertFalse(launcher.port_in_use(port))


class UfwConfTests(EnvCase):
    def _write_conf(self, text):
        f = tempfile.NamedTemporaryFile("w", suffix=".conf", delete=False)
        f.write(text)
        f.close()
        self.addCleanup(os.unlink, f.name)
        os.environ["TABULATION_UFW_CONF"] = f.name

    def test_enabled_yes(self):
        self._write_conf("ENABLED=yes\n")
        self.assertEqual(launcher.ufw_conf_state(), "yes")

    def test_enabled_no(self):
        self._write_conf("ENABLED=no\n")
        self.assertEqual(launcher.ufw_conf_state(), "no")

    def test_missing_file_is_unknown(self):
        os.environ["TABULATION_UFW_CONF"] = "/nonexistent/ufw.conf"
        self.assertEqual(launcher.ufw_conf_state(), "unknown")


class CheckStateTests(EnvCase):
    def test_nofirewall(self):
        with mock.patch.object(launcher, "_have_ufw", return_value=False):
            self.assertEqual(launcher._fw_check_state(), "nofirewall")

    def test_inactive_conf(self):
        os.environ["TABULATION_UFW_CONF"] = "/nonexistent/ufw.conf"
        with mock.patch.object(launcher, "_have_ufw", return_value=True), \
             mock.patch.object(launcher, "ufw_conf_state", return_value="no"):
            self.assertEqual(launcher._fw_check_state(), "inactive")

    def test_needs_root(self):
        with mock.patch.object(launcher, "_have_ufw", return_value=True), \
             mock.patch.object(launcher, "ufw_conf_state", return_value="yes"):
            self.assertEqual(launcher._fw_check_state(), "needs-root")


class RuleParsingTests(EnvCase):
    def test_rule_source_plain(self):
        self.assertEqual(launcher.rule_source("2105 ALLOW IN Anywhere"), "Anywhere")

    def test_rule_source_v6_suffix(self):
        self.assertEqual(launcher.rule_source("2105 ALLOW IN 192.168.1.0/24 (v6)"),
                         "192.168.1.0/24")

    def test_covers_anywhere(self):
        with mock.patch.object(launcher, "host_ips", return_value=["192.168.1.5"]):
            self.assertTrue(launcher.line_covers_host("2105 ALLOW IN Anywhere"))

    def test_covers_host_cidr(self):
        with mock.patch.object(launcher, "host_ips", return_value=["192.168.1.5"]):
            self.assertTrue(launcher.line_covers_host("2105 ALLOW IN 192.168.1.0/24"))

    def test_stale_cidr_does_not_cover(self):
        with mock.patch.object(launcher, "host_ips", return_value=["192.168.1.5"]):
            self.assertFalse(launcher.line_covers_host("2105 ALLOW IN 192.168.0.0/24"))

    def test_interface_pinned_never_counts(self):
        with mock.patch.object(launcher, "host_ips", return_value=["192.168.1.5"]):
            self.assertFalse(launcher.line_covers_host("2105 ALLOW IN Anywhere on eth0"))

    def test_port_match_is_digit_boundaried(self):
        # 21050 must NOT match a probe for port 2105.
        run = make_run({("ufw", "status"): "Status: active\n21050 ALLOW IN Anywhere"})
        with mock.patch.object(launcher, "run", run):
            self.assertEqual(launcher.port_lines(), [])


class FwSetupTests(EnvCase):
    IP_OUT = "1: eth0 inet 192.168.1.5/24 scope global eth0\n"

    def _patch(self, responses):
        run = make_run(responses)
        return mock.patch.object(launcher, "run", run), run

    def test_noop_without_ufw(self):
        with mock.patch.object(launcher, "_have_ufw", return_value=False):
            self.assertEqual(launcher.fw_setup(), 0)

    def test_idempotent_when_anywhere_rule_covers(self):
        responses = {("ufw", "status"): "Status: active\n2105 ALLOW IN Anywhere"}
        patch, run = self._patch(responses)
        with mock.patch.object(launcher, "_have_ufw", return_value=True), \
             mock.patch.object(launcher, "ufw_conf_state", return_value="yes"), patch:
            self.assertEqual(launcher.fw_setup(), 0)
        self.assertFalse([c for c in run.calls if c[:2] != ["ufw", "status"]])

    def test_replaces_stale_rule_and_allows_host_subnet(self):
        responses = {
            ("ufw", "status"): "Status: active\n2105 ALLOW IN 192.168.0.0/24",
            ("ufw", "status", "numbered"): "[ 1] 2105 ALLOW IN 192.168.0.0/24",
            ("ip",): self.IP_OUT,
        }
        patch, run = self._patch(responses)
        with mock.patch.object(launcher, "_have_ufw", return_value=True), \
             mock.patch.object(launcher, "ufw_conf_state", return_value="yes"), patch:
            self.assertEqual(launcher.fw_setup(), 0)
        self.assertIn(["ufw", "--force", "delete", "1"], run.calls)
        self.assertIn(["ufw", "allow", "from", "192.168.1.0/24", "to", "any",
                       "port", str(launcher.PORT), "proto", "tcp"], run.calls)

    def test_cidr_override_wins(self):
        os.environ["TABULATION_FIREWALL_CIDR"] = "10.0.0.0/8"
        responses = {
            ("ufw", "status"): "Status: active\n2105 ALLOW IN 192.168.0.0/24",
            ("ufw", "status", "numbered"): "[ 1] 2105 ALLOW IN 192.168.0.0/24",
            ("ip",): self.IP_OUT,
        }
        patch, run = self._patch(responses)
        with mock.patch.object(launcher, "_have_ufw", return_value=True), \
             mock.patch.object(launcher, "ufw_conf_state", return_value="yes"), patch:
            self.assertEqual(launcher.fw_setup(), 0)
        self.assertIn(["ufw", "allow", "from", "10.0.0.0/8", "to", "any",
                       "port", str(launcher.PORT), "proto", "tcp"], run.calls)

    def test_dry_run_changes_nothing(self):
        responses = {
            ("ufw", "status"): "Status: active\n2105 ALLOW IN 192.168.0.0/24",
            ("ufw", "status", "numbered"): "[ 1] 2105 ALLOW IN 192.168.0.0/24",
            ("ip",): self.IP_OUT,
        }
        patch, run = self._patch(responses)
        with mock.patch.object(launcher, "_have_ufw", return_value=True), \
             mock.patch.object(launcher, "ufw_conf_state", return_value="yes"), patch:
            self.assertEqual(launcher.fw_setup(dry=True), 0)
        # Only reads allowed: 'ufw status', 'ufw status numbered', 'ip ...'
        mutating = [c for c in run.calls
                    if not (c[0] == "ip" or c[:2] == ["ufw", "status"])]
        self.assertEqual(mutating, [])


class FwCloseTests(EnvCase):
    def test_deletes_all_port_rules_highest_first(self):
        responses = {
            ("ufw", "status", "numbered"):
                "[ 1] 2105 ALLOW IN Anywhere\n[ 2] 2105 ALLOW IN 192.168.0.0/24 (v6)",
        }
        run = make_run(responses)
        with mock.patch.object(launcher, "run", run), \
             mock.patch.object(launcher, "_have_ufw", return_value=True), \
             mock.patch.object(launcher, "ufw_conf_state", return_value="yes"):
            self.assertEqual(launcher.fw_close(), 0)
        dels = [c for c in run.calls if c[:2] == ["ufw", "--force"]]
        self.assertEqual(dels, [["ufw", "--force", "delete", "2"],
                                ["ufw", "--force", "delete", "1"]])

    def test_nothing_to_close(self):
        run = make_run({("ufw", "status", "numbered"): "[ 1] 80 ALLOW IN Anywhere"})
        with mock.patch.object(launcher, "run", run), \
             mock.patch.object(launcher, "_have_ufw", return_value=True), \
             mock.patch.object(launcher, "ufw_conf_state", return_value="yes"):
            self.assertEqual(launcher.fw_close(), 0)
        self.assertEqual([c for c in run.calls if "--force" in c], [])


class NeedRootTests(EnvCase):
    def test_passes_with_test_hook(self):
        os.environ["TABULATION_FIREWALL_TEST_ROOT"] = "1"
        launcher._need_root("setup")  # must not raise

    def test_exits_without_root_and_without_hook(self):
        import io
        from contextlib import redirect_stderr
        os.environ.pop("TABULATION_FIREWALL_TEST_ROOT", None)
        with mock.patch.object(launcher, "is_admin", return_value=False), \
             redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as cm:
                launcher._need_root("setup")
        self.assertEqual(cm.exception.code, 1)


class DispatchTests(EnvCase):
    def test_unknown_command_returns_2(self):
        self.assertEqual(launcher.main(["bogus"]), 2)

    def test_help_returns_0(self):
        with mock.patch.object(sys.stdout, "write"):
            self.assertEqual(launcher.main(["--help"]), 0)

    def test_firewall_without_mode_returns_2(self):
        self.assertEqual(launcher.main(["firewall"]), 2)

    def test_routes_status(self):
        with mock.patch.object(launcher, "cmd_status", return_value=7):
            self.assertEqual(launcher.main(["status"]), 7)

    def test_routes_serve(self):
        with mock.patch.object(launcher, "serve", return_value=3):
            self.assertEqual(launcher.main(["serve"]), 3)

    def test_routes_install(self):
        with mock.patch.object(launcher, "install", return_value=0) as m:
            self.assertEqual(launcher.main(["install"]), 0)
            m.assert_called_once_with()

    def test_firewall_routes_dry_run(self):
        with mock.patch.object(launcher, "fw_setup", return_value=0) as m:
            self.assertEqual(launcher.main(["firewall", "setup", "--dry-run"]), 0)
            m.assert_called_once_with(dry=True)


if __name__ == "__main__":
    unittest.main()