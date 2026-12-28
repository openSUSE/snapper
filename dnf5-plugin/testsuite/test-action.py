#!/usr/bin/python3
# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (c) 2026 JMarcosHP
"""Unit tests for snapper-dnf5-action."""

import importlib.machinery
import importlib.util
import io
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SCRIPT = os.environ.get(
    "SNAPPER_DNF5_ACTION",
    str(Path(__file__).resolve().parent.parent / "snapper-dnf5-action"),
)
loader = importlib.machinery.SourceFileLoader("snapper_dnf5_action", SCRIPT)
spec = importlib.util.spec_from_loader(loader.name, loader)
action = importlib.util.module_from_spec(spec)
loader.exec_module(action)


def write_config(directory, text):
    path = Path(directory) / "dnf5-action.conf"
    path.write_text(text, encoding="utf-8")
    return str(path)


VALID_CONFIG = """\
[main]
enabled = true
snapper_config = root
cleanup_algorithm = number
fail_on_error = false
important_packages =
    kernel*
    glibc*
"""


class ConfigTests(unittest.TestCase):
    def test_valid_config(self):
        with tempfile.TemporaryDirectory() as tmp:
            config = action.Config.load(write_config(tmp, VALID_CONFIG))
        self.assertTrue(config.enabled)
        self.assertEqual(config.snapper_config, "root")
        self.assertEqual(config.cleanup_algorithm, "number")
        self.assertFalse(config.fail_on_error)
        self.assertEqual(config.important_packages, ("kernel*", "glibc*"))

    def test_blank_cleanup_algorithm(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = write_config(tmp, VALID_CONFIG.replace("number", ""))
            self.assertEqual(action.Config.load(path).cleanup_algorithm, "")

    def test_bracketed_important_packages(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = write_config(
                tmp,
                VALID_CONFIG.replace(
                    "important_packages =\n    kernel*\n    glibc*\n",
                    "important_packages = [\n    kernel*,\n    glibc*,\n    ]\n",
                ),
            )
            config = action.Config.load(path)
        self.assertEqual(config.important_packages, ("kernel*", "glibc*"))

    def test_empty_bracketed_important_packages(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = write_config(
                tmp,
                VALID_CONFIG.replace(
                    "important_packages =\n    kernel*\n    glibc*\n",
                    "important_packages = []\n",
                ),
            )
            config = action.Config.load(path)
        self.assertEqual(config.important_packages, ())

    def test_unclosed_important_packages_list(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = write_config(
                tmp,
                VALID_CONFIG.replace(
                    "important_packages =\n    kernel*\n    glibc*\n",
                    "important_packages = [\n    kernel*,\n    glibc*,\n",
                ),
            )
            with self.assertRaises(action.ConfigError):
                action.Config.load(path)

    def test_plain_comma_important_packages(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = write_config(
                tmp,
                VALID_CONFIG.replace(
                    "important_packages =\n    kernel*\n    glibc*\n",
                    "important_packages = kernel*, glibc*\n",
                ),
            )
            config = action.Config.load(path)
        self.assertEqual(config.important_packages, ("kernel*", "glibc*"))

    def test_rejects_empty_cleanup_word(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = write_config(tmp, VALID_CONFIG.replace("number", "empty"))
            with self.assertRaises(action.ConfigError):
                action.Config.load(path)

    def test_rejects_invalid_boolean(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = write_config(tmp, VALID_CONFIG.replace("false", "maybe"))
            with self.assertRaises(action.ConfigError):
                action.Config.load(path)

    def test_rejects_missing_section(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(action.ConfigError):
                action.Config.load(write_config(tmp, "enabled = true\n"))

    def test_loads_factory_config(self):
        factory = Path(__file__).resolve().parent.parent / "dnf5-action.conf"
        if not factory.exists():
            self.skipTest("factory config not available in build directory")
        config = action.Config.load(str(factory))
        self.assertTrue(config.enabled)
        self.assertFalse(config.fail_on_error)
        self.assertEqual(
            config.important_packages,
            (
                "kernel*",
                "dracut*",
                "glibc*",
                "systemd*",
                "udev*",
                "grub2*",
                "shim*",
                "linux-firmware*",
                "kernel-firmware*",
                "microcode_ctl*",
                "ucode-*",
            ),
        )


class ChannelTests(unittest.TestCase):
    def test_transaction_packages(self):
        reply = (
            '{"status":"OK","return":{"trans_packages":['
            '{"action":"I","name":"sl","direction":"IN"}]}}\n'
        )
        output = io.StringIO()
        channel = action.ActionsChannel(io.StringIO(reply), output)
        packages = channel.transaction_packages()
        self.assertEqual(
            packages,
            [action.TransactionPackage(action="I", name="sl", direction="IN")],
        )
        self.assertIn('"domain":"trans_packages"', output.getvalue())

    def test_error_reply_raises(self):
        reply = '{"status":"ERROR","message":"query failed"}\n'
        channel = action.ActionsChannel(io.StringIO(reply), io.StringIO())
        with self.assertRaisesRegex(action.ChannelError, "query failed"):
            channel.transaction_packages()

    def test_stop_writes_request_without_waiting_for_reply(self):
        output = io.StringIO()
        channel = action.ActionsChannel(io.StringIO(""), output)
        channel.stop("pre snapshot failed")
        self.assertIn('"op":"stop"', output.getvalue())
        self.assertIn("pre snapshot failed", output.getvalue())

    def test_action_vars_roundtrip(self):
        replies = (
            '{"status":"OK","return":{}}\n'
            '{"status":"OK","return":{"actions_vars":'
            '[{"name":"pre_number","value":"42"}]}}\n'
        )
        output = io.StringIO()
        channel = action.ActionsChannel(io.StringIO(replies), output)
        channel.set_action_var("pre_number", "42")
        self.assertEqual(channel.get_action_var("pre_number"), "42")
        self.assertIn('"op":"set"', output.getvalue())
        self.assertIn('"domain":"actions_vars"', output.getvalue())


class SnapperClientTests(unittest.TestCase):
    def test_create_pre_parses_noisy_stdout(self):
        client = action.SnapperClient("/usr/bin/snapper")
        completed = subprocess.CompletedProcess(
            args=[], returncode=0, stdout="warning\n42\n", stderr=""
        )
        with mock.patch.object(action.subprocess, "run", return_value=completed) as run:
            number = client.create_pre("root", "number", "dnf5 install sl", True)
        self.assertEqual(number, 42)
        args = run.call_args[0][0]
        self.assertEqual(args[0], "/usr/bin/snapper")
        self.assertIn("-p", args)
        self.assertIn("important=yes", args)
        self.assertIn("dnf5 install sl", args)

    def test_create_pre_without_number_fails(self):
        client = action.SnapperClient("/usr/bin/snapper")
        completed = subprocess.CompletedProcess(
            args=[], returncode=0, stdout="snapper warning\n", stderr=""
        )
        with mock.patch.object(action.subprocess, "run", return_value=completed):
            with self.assertRaises(action.SnapperError):
                client.create_pre("root", "", "test", False)

    def test_create_command_failure_fails(self):
        client = action.SnapperClient("/usr/bin/snapper")
        completed = subprocess.CompletedProcess(
            args=[], returncode=1, stdout="", stderr="config not found"
        )
        with mock.patch.object(action.subprocess, "run", return_value=completed):
            with self.assertRaisesRegex(action.SnapperError, "config not found"):
                client.create_pre("root", "number", "test", False)

    def test_create_post_uses_pre_number(self):
        client = action.SnapperClient("/usr/bin/snapper")
        completed = subprocess.CompletedProcess(args=[], returncode=0, stdout="", stderr="")
        with mock.patch.object(action.subprocess, "run", return_value=completed) as run:
            client.create_post("root", "number", "dnf5 install sl", True, 42)
        args = run.call_args[0][0]
        self.assertIn("--pre-number", args)
        self.assertIn("42", args)
        self.assertIn("important=yes", args)


class DescriptionTests(unittest.TestCase):
    def describe(self, cmdline, packages):
        with mock.patch.object(action, "read_cmdline", return_value=cmdline):
            return action.describe_transaction(1, packages)

    def test_cli_single_package(self):
        packages = [action.TransactionPackage("I", "sl", "IN")]
        self.assertEqual(
            self.describe(["/usr/bin/dnf5", "install", "sl"], packages),
            "dnf install sl",
        )

    def test_cli_multiple_updates(self):
        packages = [
            action.TransactionPackage("U", "kernel", "IN"),
            action.TransactionPackage("U", "glibc", "IN"),
        ]
        self.assertEqual(
            self.describe(["/usr/bin/dnf5", "update"], packages),
            "dnf update 2 packages (kernel +1)",
        )

    def test_cli_remove(self):
        packages = [
            action.TransactionPackage("E", "tree", "OUT"),
            action.TransactionPackage("E", "cowsay", "OUT"),
        ]
        self.assertEqual(
            self.describe(["/usr/bin/dnf5", "remove"], packages),
            "dnf remove 2 packages (tree +1)",
        )

    def test_gui_install(self):
        packages = [action.TransactionPackage("I", "sl", "IN")]
        self.assertEqual(
            self.describe(["/usr/libexec/packagekitd"], packages),
            "GUI install sl",
        )

    def test_gui_update(self):
        packages = [
            action.TransactionPackage("U", "kernel", "IN"),
            action.TransactionPackage("U", "glibc", "IN"),
        ]
        self.assertEqual(
            self.describe(["/usr/bin/dnf5daemon-server"], packages),
            "GUI update 2 packages (kernel +1)",
        )

    def test_gui_remove(self):
        packages = [
            action.TransactionPackage("E", "tree", "OUT"),
            action.TransactionPackage("E", "cowsay", "OUT"),
        ]
        self.assertEqual(
            self.describe(["/usr/libexec/packagekitd"], packages),
            "GUI remove 2 packages (tree +1)",
        )

    def test_offline_install(self):
        packages = [action.TransactionPackage("I", "sl", "IN")]
        self.assertEqual(
            self.describe(["/usr/bin/dnf5", "offline", "_execute"], packages),
            "dnf offline install sl",
        )

    def test_gui_empty_transaction(self):
        self.assertEqual(
            self.describe(["/usr/libexec/packagekitd"], []),
            "GUI transaction",
        )

    def test_important_patterns_match_package_names(self):
        packages = [action.TransactionPackage("I", "kernel-core", "IN")]
        self.assertTrue(action.is_important_transaction(packages, ("kernel*",)))
        self.assertFalse(action.is_important_transaction(packages, ("glibc*",)))


class FakeChannel:
    def __init__(self, packages=None, package_error=None, variables=None):
        self.packages = packages or []
        self.package_error = package_error
        self.vars = dict(variables or {})
        self.logs = []
        self.stop_message = None
        self.cleared = 0

    def clear_action_vars(self):
        self.cleared += 1
        self.vars.clear()

    def log(self, level, message):
        self.logs.append((level, message))

    def transaction_packages(self):
        if self.package_error:
            raise action.ChannelError(self.package_error)
        return self.packages

    def get_action_var(self, name):
        return self.vars.get(name)

    def set_action_var(self, name, value):
        if value is None:
            self.vars.pop(name, None)
        else:
            self.vars[name] = str(value)

    def stop(self, message):
        self.stop_message = message


class FakeClient:
    def __init__(self, pre_number=42, error=None):
        self.pre_number = pre_number
        self.error = error
        self.calls = []

    def create_pre(self, snapper_config, cleanup_algorithm, description, important):
        self.calls.append(
            ("pre", snapper_config, cleanup_algorithm, description, important)
        )
        if self.error:
            raise action.SnapperError(self.error)
        return self.pre_number

    def create_post(
        self, snapper_config, cleanup_algorithm, description, important, pre_number
    ):
        self.calls.append(
            ("post", snapper_config, cleanup_algorithm, description, important, pre_number)
        )
        if self.error:
            raise action.SnapperError(self.error)


class HandlerTests(unittest.TestCase):
    def test_pre_success_stores_state(self):
        packages = [action.TransactionPackage("I", "kernel-core", "IN")]
        channel = FakeChannel(packages=packages)
        client = FakeClient(pre_number=42)
        with tempfile.TemporaryDirectory() as tmp:
            path = write_config(tmp, VALID_CONFIG)
            with mock.patch.object(
                action,
                "read_cmdline",
                return_value=["/usr/bin/dnf5", "install", "kernel-core"],
            ):
                action.handle_pre(channel, client, 1234, config_path=path)
        self.assertEqual(channel.cleared, 1)
        self.assertEqual(client.calls[0][0], "pre")
        self.assertTrue(client.calls[0][4])
        self.assertEqual(channel.vars["pre_number"], "42")
        self.assertEqual(channel.vars["description"], "dnf install kernel-core")
        self.assertEqual(channel.vars["important"], "yes")

    def test_pre_degrades_when_package_query_fails(self):
        channel = FakeChannel(package_error="broken channel")
        client = FakeClient(pre_number=42)
        with tempfile.TemporaryDirectory() as tmp:
            path = write_config(tmp, VALID_CONFIG)
            action.handle_pre(channel, client, 1234, config_path=path)
        self.assertIn("WARNING", [level for level, _ in channel.logs])
        self.assertEqual(client.calls[0][3], "dnf5 transaction")
        self.assertFalse(client.calls[0][4])
        self.assertEqual(channel.vars["important"], "no")

    def test_pre_skips_when_removing_action_package(self):
        packages = [
            action.TransactionPackage("E", "snapper-dnf5-action", "OUT")
        ]
        channel = FakeChannel(packages=packages)
        client = FakeClient()
        with tempfile.TemporaryDirectory() as tmp:
            path = write_config(tmp, VALID_CONFIG)
            action.handle_pre(channel, client, 1234, config_path=path)
        self.assertEqual(client.calls, [])
        self.assertTrue(any(level == "NOTICE" for level, _ in channel.logs))

    def test_pre_failure_is_not_fatal_by_default(self):
        channel = FakeChannel(packages=[])
        client = FakeClient(error="snapper failed")
        with tempfile.TemporaryDirectory() as tmp:
            path = write_config(tmp, VALID_CONFIG)
            action.handle_pre(channel, client, 1234, config_path=path)
        self.assertIsNone(channel.stop_message)
        self.assertTrue(any(level == "ERROR" for level, _ in channel.logs))
        self.assertEqual(channel.vars, {})

    def test_pre_failure_stops_transaction_when_configured(self):
        channel = FakeChannel(packages=[])
        client = FakeClient(error="snapper failed")
        with tempfile.TemporaryDirectory() as tmp:
            path = write_config(
                tmp, VALID_CONFIG.replace("fail_on_error = false", "fail_on_error = true")
            )
            action.handle_pre(channel, client, 1234, config_path=path)
        self.assertIn("snapper failed", channel.stop_message)

    def test_pre_config_error_warns_and_skips(self):
        channel = FakeChannel()
        client = FakeClient()
        action.handle_pre(channel, client, 1234, config_path="/nonexistent/config")
        self.assertEqual(client.calls, [])
        self.assertIsNone(channel.stop_message)
        self.assertTrue(any(level == "WARNING" for level, _ in channel.logs))

    def test_pre_disabled_skips(self):
        channel = FakeChannel()
        client = FakeClient()
        with tempfile.TemporaryDirectory() as tmp:
            path = write_config(tmp, VALID_CONFIG.replace("enabled = true", "enabled = false"))
            action.handle_pre(channel, client, 1234, config_path=path)
        self.assertEqual(client.calls, [])
        self.assertEqual(channel.logs, [])

    def test_post_success_pairs_snapshot_and_clears_state(self):
        channel = FakeChannel(
            variables={
                "pre_number": "42",
                "snapper_config": "root",
                "cleanup_algorithm": "number",
                "description": "dnf5 install sl",
                "important": "yes",
            }
        )
        client = FakeClient()
        action.handle_post(channel, client, 1234)
        self.assertEqual(
            client.calls,
            [("post", "root", "number", "dnf5 install sl", True, 42)],
        )
        self.assertEqual(channel.vars, {})

    def test_post_without_pre_state_is_noop(self):
        channel = FakeChannel()
        client = FakeClient()
        action.handle_post(channel, client, 1234)
        self.assertEqual(client.calls, [])
        self.assertEqual(channel.logs, [])

    def test_post_failure_warns_and_never_stops(self):
        channel = FakeChannel(
            variables={
                "pre_number": "42",
                "snapper_config": "root",
                "cleanup_algorithm": "",
                "description": "dnf5 install sl",
                "important": "no",
            }
        )
        client = FakeClient(error="snapper locked")
        action.handle_post(channel, client, 1234)
        self.assertIsNone(channel.stop_message)
        self.assertTrue(any(level == "WARNING" for level, _ in channel.logs))
        self.assertEqual(channel.vars, {})


if __name__ == "__main__":
    unittest.main()
