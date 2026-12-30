#!/usr/bin/python3
# SPDX-License-Identifier: GPL-2.0-only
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
    def setUp(self):
        # Keep unit tests hermetic: never merge with a factory config installed on the machine running the tests.
        patcher = mock.patch.object(
            action, "DEFAULT_CONFIG", "/nonexistent/factory.conf"
        )
        patcher.start()
        self.addCleanup(patcher.stop)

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
                "systemd",
                "systemd-libs*",
                "systemd-boot*",
                "systemd-udev*",
                "udev",
                "grub2*",
                "grubby*",
                "shim*",
                "mokutil*",
                "efibootmgr*",
                "fwupd*",
                "*-firmware*",
                "microcode_ctl*",
                "ucode-*",
            ),
        )


    def test_partial_override_merges_over_factory(self):
        factory = Path(__file__).resolve().parent.parent / "dnf5-action.conf"
        if not factory.exists():
            self.skipTest("factory config not available in build directory")
        with tempfile.TemporaryDirectory() as tmp:
            path = write_config(tmp, "[main]\nfail_on_error = true\n")
            config = action.Config.load(path, factory_path=str(factory))
        self.assertTrue(config.fail_on_error)
        self.assertTrue(config.enabled)
        self.assertEqual(config.snapper_config, "root")
        self.assertIn("kernel*", config.important_packages)

    def test_inline_comments_are_supported(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = write_config(
                tmp,
                VALID_CONFIG.replace(
                    "enabled = true", "enabled = true # keep snapshots on"
                ).replace(
                    "fail_on_error = false", "fail_on_error = false ; default"
                ),
            )
            config = action.Config.load(path)
        self.assertTrue(config.enabled)
        self.assertFalse(config.fail_on_error)

    def test_unknown_keys_warn_instead_of_failing(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = write_config(
                tmp, VALID_CONFIG + "fail_on_eror = true\n[other]\nx = 1\n"
            )
            config = action.Config.load(path, factory_path="/nonexistent/factory")
        self.assertFalse(config.fail_on_error)
        self.assertEqual(len(config.warnings), 2)
        self.assertIn("fail_on_eror", config.warnings[0])
        self.assertIn("[other]", config.warnings[1])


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
            '[{"name":"snapper_dnf5_pre_number","value":"42"}]}}\n'
        )
        output = io.StringIO()
        channel = action.ActionsChannel(io.StringIO(replies), output)
        channel.set_action_var(action.VAR_PRE_NUMBER, "42")
        self.assertEqual(channel.get_action_var(action.VAR_PRE_NUMBER), "42")
        self.assertIn('"op":"set"', output.getvalue())
        self.assertIn('"domain":"actions_vars"', output.getvalue())
        self.assertIn('"name":"snapper_dnf5_pre_number"', output.getvalue())

    def test_real_reply_format_for_get_set_and_log(self):
        # libdnf5 replies carry op=reply, requested_op and domain; the log reply has domain "log" and no return value.
        replies = (
            '{"op":"reply","requested_op":"set","domain":"actions_vars",'
            '"status":"OK","return":{}}\n'
            '{"op":"reply","requested_op":"get","domain":"actions_vars",'
            '"status":"OK","return":{"actions_vars":'
            '[{"name":"snapper_dnf5_pre_number","value":"42"}]}}\n'
            '{"op":"reply","requested_op":"log","domain":"log",'
            '"status":"OK"}\n'
        )
        output = io.StringIO()
        channel = action.ActionsChannel(io.StringIO(replies), output)
        channel.set_action_var(action.VAR_PRE_NUMBER, "42")
        self.assertEqual(channel.get_action_var(action.VAR_PRE_NUMBER), "42")
        channel.log("WARNING", "hello")
        self.assertIn('"op":"log"', output.getvalue())

    def test_mismatched_requested_op_raises_channel_error(self):
        reply = (
            '{"op":"reply","requested_op":"set","domain":"actions_vars",'
            '"status":"OK","return":{}}\n'
        )
        channel = action.ActionsChannel(io.StringIO(reply), io.StringIO())
        with self.assertRaises(action.ChannelError):
            channel.get_action_var(action.VAR_PRE_NUMBER)

    def test_malformed_actions_vars_raise_channel_error(self):
        for reply in (
            '{"status":"OK","return":{"actions_vars":42}}\n',
            '{"status":"OK","return":{"actions_vars":[42]}}\n',
            '{"status":"OK","return":{"actions_vars":'
            '[{"name":"snapper_dnf5_pre_number","value":42}]}}\n',
        ):
            channel = action.ActionsChannel(io.StringIO(reply), io.StringIO())
            with self.assertRaises(action.ChannelError):
                channel.get_action_var(action.VAR_PRE_NUMBER)

    def test_malformed_return_raises_channel_error(self):
        reply = '{"status":"OK","return":42}\n'
        channel = action.ActionsChannel(io.StringIO(reply), io.StringIO())
        with self.assertRaises(action.ChannelError):
            channel.transaction_packages()

    def test_malformed_trans_packages_raise_channel_error(self):
        reply = (
            '{"status":"OK","return":{"trans_packages":'
            '[{"action":"I","name":42,"direction":"IN"}]}}\n'
        )
        channel = action.ActionsChannel(io.StringIO(reply), io.StringIO())
        with self.assertRaises(action.ChannelError):
            channel.transaction_packages()


class SnapperClientTests(unittest.TestCase):
    def test_create_pre_parses_noisy_stdout(self):
        client = action.SnapperClient("/usr/bin/snapper")
        completed = subprocess.CompletedProcess(
            args=[], returncode=0, stdout="warning\n42\n", stderr=""
        )
        with mock.patch.object(action.subprocess, "run", return_value=completed) as run:
            number = client.create_pre("root", "number", "dnf5 install sl")
        self.assertEqual(number, 42)
        args = run.call_args[0][0]
        self.assertEqual(args[0], "/usr/bin/snapper")
        # Snapper must not inherit the JSON channel, output decoding is pinned, and every call is bounded by the generous timeout so a wedged snapperd cannot hang the package manager forever.
        self.assertEqual(run.call_args[1]["stdin"], subprocess.DEVNULL)
        self.assertEqual(run.call_args[1]["encoding"], "utf-8")
        self.assertEqual(run.call_args[1]["errors"], "replace")
        self.assertEqual(run.call_args[1]["timeout"], 150)
        self.assertEqual(action.SNAPPER_TIMEOUT, 150)
        self.assertIn("-p", args)
        # The pre is born unconfirmed and unimportant, marked unpaired in the same snapper create call; only a timely return lets confirm_pre upgrade it.
        self.assertIn("important=no,unconfirmed=yes,unpaired=yes", args)
        self.assertIn("dnf5 install sl", args)

    def test_confirm_pre_uses_modify(self):
        client = action.SnapperClient("/usr/bin/snapper")
        completed = subprocess.CompletedProcess(
            args=[], returncode=0, stdout="", stderr=""
        )
        with mock.patch.object(action.subprocess, "run", return_value=completed) as run:
            client.confirm_pre("root", 42, True)
        # Snapper merges the userdata over the existing one and an empty value deletes the key: unconfirmed goes away, the important flag is applied and unpaired stays.
        self.assertEqual(
            run.call_args[0][0],
            [
                "/usr/bin/snapper", "-c", "root", "modify", "-u",
                "unconfirmed=,important=yes", "42",
            ],
        )
        with mock.patch.object(action.subprocess, "run", return_value=completed) as run:
            client.confirm_pre("root", 42, False)
        self.assertIn("unconfirmed=,important=no", run.call_args[0][0])

    def test_create_pre_without_number_fails(self):
        client = action.SnapperClient("/usr/bin/snapper")
        completed = subprocess.CompletedProcess(
            args=[], returncode=0, stdout="snapper warning\n", stderr=""
        )
        with mock.patch.object(action.subprocess, "run", return_value=completed):
            with self.assertRaises(action.SnapperError):
                client.create_pre("root", "", "test")

    def test_create_command_failure_fails(self):
        client = action.SnapperClient("/usr/bin/snapper")
        completed = subprocess.CompletedProcess(
            args=[], returncode=1, stdout="", stderr="config not found"
        )
        with mock.patch.object(action.subprocess, "run", return_value=completed):
            with self.assertRaisesRegex(action.SnapperError, "config not found"):
                client.create_pre("root", "number", "test")

    def test_timeout_becomes_snapper_error(self):
        # Every snapper invocation is bounded by the same timeout and surfaces expiry as SnapperError: both creates and both confirmation modifies.
        client = action.SnapperClient("/usr/bin/snapper")
        expired = subprocess.TimeoutExpired(
            cmd=["/usr/bin/snapper"], timeout=150
        )
        calls = (
            lambda: client.create_pre("root", "number", "dnf5 install sl"),
            lambda: client.confirm_pre("root", 42, False),
            lambda: client.create_post("root", "number", "dnf5 install sl", 42),
            lambda: client.confirm_pair("root", 43, 42, False),
        )
        for call in calls:
            with mock.patch.object(
                action.subprocess, "run", side_effect=expired
            ) as run:
                with self.assertRaisesRegex(
                    action.SnapperError, "snapper timed out after 150s"
                ):
                    call()
            self.assertEqual(run.call_args[1]["timeout"], 150)

    def test_create_post_uses_pre_number(self):
        client = action.SnapperClient("/usr/bin/snapper")
        completed = subprocess.CompletedProcess(
            args=[], returncode=0, stdout="43\n", stderr=""
        )
        with mock.patch.object(action.subprocess, "run", return_value=completed) as run:
            number = client.create_post("root", "number", "dnf5 install sl", 42)
        self.assertEqual(number, 43)
        args = run.call_args[0][0]
        self.assertIn("-p", args)
        self.assertIn("--pre-number", args)
        self.assertIn("42", args)
        # The post is born unconfirmed and unimportant like the pre, but it is not marked unpaired.
        self.assertIn("important=no,unconfirmed=yes", args)
        self.assertNotIn("unpaired", " ".join(args))

    def test_create_post_without_number_fails(self):
        client = action.SnapperClient("/usr/bin/snapper")
        completed = subprocess.CompletedProcess(
            args=[], returncode=0, stdout="snapper warning\n", stderr=""
        )
        with mock.patch.object(action.subprocess, "run", return_value=completed):
            with self.assertRaises(action.SnapperError):
                client.create_post("root", "", "test", 42)

    def test_confirm_pair_uses_modify_post_first(self):
        client = action.SnapperClient("/usr/bin/snapper")
        completed = subprocess.CompletedProcess(
            args=[], returncode=0, stdout="", stderr=""
        )
        with mock.patch.object(action.subprocess, "run", return_value=completed) as run:
            client.confirm_pair("root", 43, 42, True)
        # One modify applies the same userdata to both snapshots, post first: snapper processes the numbers in order, so an interruption leaves unpaired=yes on the pre.
        self.assertEqual(
            run.call_args[0][0],
            [
                "/usr/bin/snapper", "-c", "root", "modify", "-u",
                "unconfirmed=,unpaired=,important=yes", "43", "42",
            ],
        )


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

    def test_important_patterns_match_outgoing_packages(self):
        # Removing a critical package counts too, like the zypp plugin.
        packages = [action.TransactionPackage("E", "kernel-core", "OUT")]
        self.assertTrue(action.is_important_transaction(packages, ("kernel*",)))


class FakeChannel:
    def __init__(
        self, packages=None, package_error=None, variables=None, fail_set=None
    ):
        self.packages = packages or []
        self.package_error = package_error
        self.fail_set = fail_set
        self.vars = dict(variables or {})
        self.logs = []
        self.stop_message = None
        self.cleared = 0
        self.set_order = []

    def clear_action_vars(self):
        # Like the real channel, only our namespaced variables are cleared.
        self.cleared += 1
        for name in action.MANAGED_VARS:
            self.vars.pop(name, None)

    def log(self, level, message):
        self.logs.append((level, message))

    def transaction_packages(self):
        if self.package_error:
            raise action.ChannelError(self.package_error)
        return self.packages

    def get_action_var(self, name):
        return self.vars.get(name)

    def set_action_var(self, name, value):
        if name == self.fail_set:
            raise action.ChannelError("channel broken")
        self.set_order.append(name)
        if value is None:
            self.vars.pop(name, None)
        else:
            self.vars[name] = str(value)

    def stop(self, message):
        self.stop_message = message


class FakeClient:
    def __init__(
        self,
        pre_number=42,
        post_number=43,
        error=None,
        confirm_error=None,
        pair_error=None,
    ):
        self.pre_number = pre_number
        self.post_number = post_number
        self.error = error
        self.confirm_error = confirm_error
        self.pair_error = pair_error
        self.calls = []

    def create_pre(self, snapper_config, cleanup_algorithm, description):
        self.calls.append(("pre", snapper_config, cleanup_algorithm, description))
        if self.error:
            raise action.SnapperError(self.error)
        return self.pre_number

    def confirm_pre(self, snapper_config, pre_number, important):
        self.calls.append(("confirm_pre", snapper_config, pre_number, important))
        if self.confirm_error:
            raise action.SnapperError(self.confirm_error)

    def create_post(self, snapper_config, cleanup_algorithm, description, pre_number):
        self.calls.append(
            ("post", snapper_config, cleanup_algorithm, description, pre_number)
        )
        if self.error:
            raise action.SnapperError(self.error)
        return self.post_number

    def confirm_pair(self, snapper_config, post_number, pre_number, important):
        self.calls.append(
            ("confirm_pair", snapper_config, post_number, pre_number, important)
        )
        if self.pair_error:
            raise action.SnapperError(self.pair_error)


class HandlerTests(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.object(
            action, "DEFAULT_CONFIG", "/nonexistent/factory.conf"
        )
        patcher.start()
        self.addCleanup(patcher.stop)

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
        self.assertEqual(
            client.calls,
            [
                ("pre", "root", "number", "dnf install kernel-core"),
                ("confirm_pre", "root", 42, True),
            ],
        )
        self.assertEqual(channel.vars[action.VAR_PRE_NUMBER], "42")
        self.assertEqual(
            channel.vars[action.VAR_DESCRIPTION], "dnf install kernel-core"
        )
        self.assertEqual(channel.vars[action.VAR_IMPORTANT], "yes")
        # pre_number is the commit marker: stored last.
        self.assertEqual(channel.set_order[-1], action.VAR_PRE_NUMBER)

    def test_pre_state_store_failure_logs_unpaired_pre_number(self):
        packages = [action.TransactionPackage("I", "sl", "IN")]
        channel = FakeChannel(packages=packages, fail_set=action.VAR_PRE_NUMBER)
        client = FakeClient(pre_number=42)
        with tempfile.TemporaryDirectory() as tmp:
            path = write_config(tmp, VALID_CONFIG)
            with mock.patch.object(
                action, "read_cmdline", return_value=["/usr/bin/dnf5", "install", "sl"]
            ):
                action.handle_pre(channel, client, 1234, config_path=path)
        # The pre was confirmed but its state was not stored, so post will not pair it; the transaction is not stopped and the log names the snapshot left unpaired.
        self.assertEqual(
            client.calls,
            [
                ("pre", "root", "number", "dnf install sl"),
                ("confirm_pre", "root", 42, False),
            ],
        )
        self.assertIsNone(channel.stop_message)
        self.assertNotIn(action.VAR_PRE_NUMBER, channel.vars)
        self.assertTrue(
            any(
                level == "ERROR" and "42" in message and "unpaired" in message
                for level, message in channel.logs
            )
        )

    def test_pre_degrades_when_package_query_fails(self):
        channel = FakeChannel(package_error="broken channel")
        client = FakeClient(pre_number=42)
        with tempfile.TemporaryDirectory() as tmp:
            path = write_config(tmp, VALID_CONFIG)
            action.handle_pre(channel, client, 1234, config_path=path)
        self.assertIn("WARNING", [level for level, _ in channel.logs])
        self.assertEqual(client.calls[0][3], "dnf5 transaction")
        self.assertFalse(client.calls[1][3])
        self.assertEqual(channel.vars[action.VAR_IMPORTANT], "no")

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

    def test_pre_skips_empty_transaction(self):
        channel = FakeChannel(packages=[])
        client = FakeClient()
        with tempfile.TemporaryDirectory() as tmp:
            path = write_config(tmp, VALID_CONFIG)
            action.handle_pre(channel, client, 1234, config_path=path)
        self.assertEqual(client.calls, [])
        self.assertTrue(any(level == "NOTICE" for level, _ in channel.logs))

    def test_pre_skips_reason_change_only_transaction(self):
        packages = [action.TransactionPackage("C", "sl", "OUT")]
        channel = FakeChannel(packages=packages)
        client = FakeClient()
        with tempfile.TemporaryDirectory() as tmp:
            path = write_config(tmp, VALID_CONFIG)
            action.handle_pre(channel, client, 1234, config_path=path)
        self.assertEqual(client.calls, [])
        self.assertTrue(any(level == "NOTICE" for level, _ in channel.logs))

    def test_pre_failure_is_not_fatal_by_default(self):
        packages = [action.TransactionPackage("I", "sl", "IN")]
        channel = FakeChannel(packages=packages)
        client = FakeClient(error="snapper timed out after 150s: create -t pre")
        with tempfile.TemporaryDirectory() as tmp:
            path = write_config(tmp, VALID_CONFIG)
            action.handle_pre(channel, client, 1234, config_path=path)
        self.assertIsNone(channel.stop_message)
        self.assertTrue(any(level == "ERROR" for level, _ in channel.logs))
        self.assertEqual(channel.vars, {})

    def test_pre_failure_stops_transaction_when_configured(self):
        packages = [action.TransactionPackage("I", "sl", "IN")]
        channel = FakeChannel(packages=packages)
        client = FakeClient(error="snapper timed out after 150s: create -t pre")
        with tempfile.TemporaryDirectory() as tmp:
            path = write_config(
                tmp, VALID_CONFIG.replace("fail_on_error = false", "fail_on_error = true")
            )
            action.handle_pre(channel, client, 1234, config_path=path)
        self.assertIn("snapper timed out after 150s", channel.stop_message)

    def test_confirm_pre_timeout_warns_and_continues_by_default(self):
        packages = [action.TransactionPackage("I", "sl", "IN")]
        channel = FakeChannel(packages=packages)
        client = FakeClient(
            confirm_error="snapper timed out after 150s: modify"
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = write_config(tmp, VALID_CONFIG)
            with mock.patch.object(
                action, "read_cmdline", return_value=["/usr/bin/dnf5", "install", "sl"]
            ):
                action.handle_pre(channel, client, 1234, config_path=path)
        # The pre stays unconfirmed for now, but the transaction continues and the state is stored so the pair confirmation after the post can still confirm it.
        self.assertIsNone(channel.stop_message)
        self.assertEqual(channel.vars[action.VAR_PRE_NUMBER], "42")
        self.assertTrue(
            any(
                level == "WARNING" and "cannot confirm pre snapshot 42" in message
                for level, message in channel.logs
            )
        )

    def test_confirm_pre_timeout_stops_transaction_when_configured(self):
        packages = [action.TransactionPackage("I", "sl", "IN")]
        channel = FakeChannel(packages=packages)
        client = FakeClient(
            confirm_error="snapper timed out after 150s: modify"
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = write_config(
                tmp, VALID_CONFIG.replace("fail_on_error = false", "fail_on_error = true")
            )
            with mock.patch.object(
                action, "read_cmdline", return_value=["/usr/bin/dnf5", "install", "sl"]
            ):
                action.handle_pre(channel, client, 1234, config_path=path)
        # Confirmation is part of creating the pre: with fail_on_error the transaction stops and no pairing state is stored.
        self.assertIn("cannot confirm pre snapshot 42", channel.stop_message)
        self.assertEqual(channel.vars, {})
        self.assertTrue(
            any(
                level == "ERROR" and "cannot confirm pre snapshot 42" in message
                for level, message in channel.logs
            )
        )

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
                action.VAR_PRE_NUMBER: "42",
                action.VAR_SNAPPER_CONFIG: "root",
                action.VAR_CLEANUP_ALGORITHM: "number",
                action.VAR_DESCRIPTION: "dnf5 install sl",
                action.VAR_IMPORTANT: "yes",
                "other_action_var": "keep me",
            }
        )
        client = FakeClient()
        action.handle_post(channel, client, 1234)
        # Pairing costs exactly one extra snapper call beyond the post create: the modify that confirms both snapshots and closes the pair.
        self.assertEqual(
            client.calls,
            [
                ("post", "root", "number", "dnf5 install sl", 42),
                ("confirm_pair", "root", 43, 42, True),
            ],
        )
        # Only our namespaced variables are cleared.
        self.assertEqual(channel.vars, {"other_action_var": "keep me"})

    def test_post_rejects_invalid_state(self):
        base = {
            action.VAR_PRE_NUMBER: "42",
            action.VAR_SNAPPER_CONFIG: "root",
            action.VAR_CLEANUP_ALGORITHM: "number",
            action.VAR_DESCRIPTION: "dnf5 install sl",
            action.VAR_IMPORTANT: "yes",
        }
        for key, value in (
            (action.VAR_PRE_NUMBER, "not-a-number"),
            (action.VAR_PRE_NUMBER, "0"),
            (action.VAR_SNAPPER_CONFIG, "../etc"),
            (action.VAR_CLEANUP_ALGORITHM, "bogus"),
            (action.VAR_IMPORTANT, "maybe"),
        ):
            variables = dict(base)
            variables[key] = value
            channel = FakeChannel(variables=variables)
            client = FakeClient()
            action.handle_post(channel, client, 1234)
            self.assertEqual(client.calls, [], (key, value))
            self.assertIsNone(channel.stop_message)
            self.assertTrue(
                any(level == "WARNING" for level, _ in channel.logs), (key, value)
            )
            self.assertEqual(channel.vars, {}, (key, value))

    def test_post_without_pre_state_is_noop(self):
        channel = FakeChannel()
        client = FakeClient()
        action.handle_post(channel, client, 1234)
        self.assertEqual(client.calls, [])
        self.assertEqual(channel.logs, [])

    def test_post_failure_warns_and_never_stops(self):
        channel = FakeChannel(
            variables={
                action.VAR_PRE_NUMBER: "42",
                action.VAR_SNAPPER_CONFIG: "root",
                action.VAR_CLEANUP_ALGORITHM: "",
                action.VAR_DESCRIPTION: "dnf5 install sl",
                action.VAR_IMPORTANT: "no",
            }
        )
        client = FakeClient(error="snapper locked")
        action.handle_post(channel, client, 1234)
        self.assertIsNone(channel.stop_message)
        # The unpaired mark from creation stays on the pre and no confirmation follows; the log names it.
        self.assertEqual(
            client.calls,
            [("post", "root", "", "dnf5 install sl", 42)],
        )
        self.assertTrue(
            any(
                level == "WARNING" and "42" in message and "unpaired" in message
                for level, message in channel.logs
            )
        )
        self.assertEqual(channel.vars, {})

    def test_post_confirm_pair_timeout_warns_and_never_stops(self):
        channel = FakeChannel(
            variables={
                action.VAR_PRE_NUMBER: "42",
                action.VAR_SNAPPER_CONFIG: "root",
                action.VAR_CLEANUP_ALGORITHM: "",
                action.VAR_DESCRIPTION: "dnf5 install sl",
                action.VAR_IMPORTANT: "no",
            }
        )
        client = FakeClient(
            pair_error="snapper timed out after 150s: modify"
        )
        action.handle_post(channel, client, 1234)
        # The pair was created but not closed; the failure is logged with both numbers and never stops the transaction.
        self.assertIsNone(channel.stop_message)
        self.assertEqual(
            [call[0] for call in client.calls], ["post", "confirm_pair"]
        )
        self.assertTrue(
            any(
                level == "WARNING"
                and "cannot confirm post snapshot 43" in message
                and "pre snapshot 42" in message
                for level, message in channel.logs
            )
        )
        self.assertEqual(channel.vars, {})

if __name__ == "__main__":
    unittest.main()
