import os
import unittest
from types import SimpleNamespace
from unittest import mock

from plugins.port import (
    PortInfo,
    PortPlugin,
    list_ports,
    parse_lsof_output,
    parse_ss_output,
)
from utils.plugin_manager import PluginResult, SubprocessTimeoutError

SS_OUTPUT = "\n".join(
    [
        "Netid State Recv-Q Send-Q Local Address:Port Peer Address:Port Process",
        "udp UNCONN 0 0 0.0.0.0:5353 0.0.0.0:*",
        "udp UNCONN 0 0 [fe80::1]%wlan0:546 [::]:*",
        'tcp LISTEN 0 511 127.0.0.1:3000 0.0.0.0:* users:(("node",pid=123,fd=20))',
        'tcp LISTEN 0 4096 [::]:3000 [::]:* users:(("node",pid=123,fd=21),'
        '("worker",pid=456,fd=9))',
        'tcp LISTEN 0 128 127.0.0.1:8080 0.0.0.0:* users:(("nginx",pid=789,fd=4))',
        "malformed",
        "tcp LISTEN 0 1 127.0.0.1:nope 0.0.0.0:*",
    ]
)

LSOF_OUTPUT = """\
COMMAND     PID   USER FD   TYPE DEVICE SIZE/OFF NODE NAME
node        123 devina 20u  IPv4  12345      0t0  TCP 127.0.0.1:3000 (LISTEN)
worker      456 devina  9u  IPv4  12346      0t0  TCP *:3000 (LISTEN)
mDNSRespo   789 devina  5u  IPv4  12347      0t0  UDP *:5353
malformed
"""


class ParsePortTest(unittest.TestCase):
    """Socket output parsing."""

    def test_ss_lists_tcp_udp_addresses_and_all_processes(self):
        rows = parse_ss_output(SS_OUTPUT)
        self.assertIn(
            PortInfo("tcp", "127.0.0.1", 3000, 123, "node"),
            rows,
        )
        self.assertIn(PortInfo("tcp", "::", 3000, 123, "node"), rows)
        self.assertIn(PortInfo("tcp", "::", 3000, 456, "worker"), rows)
        self.assertIn(PortInfo("udp", "0.0.0.0", 5353, None, ""), rows)
        self.assertIn(PortInfo("udp", "fe80::1%wlan0", 546, None, ""), rows)
        self.assertFalse(any(row.port == 8080 and row.process == "" for row in rows))
        self.assertTrue(
            any(row.port == 8080 and row.process == "nginx" for row in rows)
        )
        self.assertFalse(any(row.port == 0 for row in rows))

    def test_lsof_lists_tcp_and_udp(self):
        rows = parse_lsof_output(LSOF_OUTPUT)
        self.assertIn(PortInfo("tcp", "127.0.0.1", 3000, 123, "node"), rows)
        self.assertIn(PortInfo("tcp", "*", 3000, 456, "worker"), rows)
        self.assertIn(PortInfo("udp", "*", 5353, 789, "mDNSRespo"), rows)
        self.assertFalse(any(row.port == 0 for row in rows))

    def test_empty_and_malformed_output_is_empty(self):
        self.assertEqual(parse_ss_output(""), [])
        self.assertEqual(parse_ss_output("garbage\nmore garbage"), [])
        self.assertEqual(parse_lsof_output(""), [])
        self.assertEqual(parse_lsof_output("garbage\nmore garbage"), [])


class ListPortsTest(unittest.TestCase):
    """Subprocess acquisition."""

    def test_ss_is_used_with_listening_tcp_udp_and_process_flags(self):
        calls = []

        def runner(args, **kwargs):
            calls.append((args, kwargs))
            return SimpleNamespace(returncode=0, stdout=SS_OUTPUT, stderr="")

        with mock.patch("plugins.port.find_executable", side_effect=lambda name: name):
            rows = list_ports(runner=runner)

        self.assertTrue(rows)
        args, kwargs = calls[0]
        self.assertEqual(args, ["ss", "-tulpn"])
        self.assertEqual(kwargs["timeout"], 5)
        self.assertTrue(kwargs["capture_output"])
        self.assertTrue(kwargs["text"])
        self.assertEqual(len(calls), 1)

    def test_lsof_fallback_only_when_ss_is_unavailable_or_fails(self):
        def lsof_result(args, **kwargs):
            if args[0] == "ss":
                return SimpleNamespace(returncode=1, stdout="", stderr="denied")
            return SimpleNamespace(returncode=0, stdout=LSOF_OUTPUT, stderr="")

        with mock.patch("plugins.port.find_executable", side_effect=lambda name: name):
            rows = list_ports(runner=lsof_result)
        self.assertTrue(rows)

        with mock.patch("plugins.port.find_executable", side_effect=lambda name: name):
            empty = list_ports(
                runner=lambda *_args, **_kwargs: SimpleNamespace(
                    returncode=0, stdout="", stderr=""
                )
            )
        self.assertEqual(empty, [])

    def test_ss_failure_and_timeout_fall_back_to_lsof(self):
        for ss_error in (
            OSError("no ss"),
            SubprocessTimeoutError(["ss"], 5),
            ValueError,
        ):

            def runner(args, _error=ss_error, **_kwargs):
                if args[0] == "ss":
                    if isinstance(_error, type):
                        raise _error()
                    raise _error
                return SimpleNamespace(returncode=0, stdout=LSOF_OUTPUT, stderr="")

            with (
                mock.patch(
                    "plugins.port.find_executable", side_effect=lambda name: name
                ),
                self.subTest(error=ss_error),
            ):
                self.assertTrue(list_ports(runner=runner))

    def test_no_tools_or_lsof_failure_is_empty(self):
        with mock.patch("plugins.port.find_executable", return_value=None):
            self.assertEqual(list_ports(runner=lambda *_args, **_kwargs: None), [])

        with mock.patch("plugins.port.find_executable", side_effect=lambda name: name):
            result = list_ports(
                runner=lambda *_args, **_kwargs: SimpleNamespace(
                    returncode=1, stdout="", stderr="no"
                )
            )
        self.assertEqual(result, [])


class PortPluginTest(unittest.TestCase):
    """Launcher behavior."""

    def test_plugin_registration_shape(self):
        plugin = PortPlugin()
        self.assertEqual(plugin.name, "port")
        self.assertEqual(plugin.description, "List ports used by processes")
        self.assertGreaterEqual(plugin.debounce_ms or 0, 400)
        self.assertIn("port", [*PortPlugin.aliases, plugin.name])

    def test_blank_query_lists_all_and_text_query_filters(self):
        rows = [
            PortInfo("tcp", "127.0.0.1", 3000, 123, "node"),
            PortInfo("tcp", "127.0.0.1", 8080, 456, "nginx"),
            PortInfo("udp", "0.0.0.0", 5353, 789, "avahi"),
        ]
        plugin = PortPlugin()
        with mock.patch("plugins.port.list_ports", return_value=rows):
            all_results = plugin.handle("")
            filtered = plugin.handle("nginx")
            port_filtered = plugin.handle("3000")

        self.assertEqual(len(all_results), 3)
        self.assertEqual(
            [result.title for result in filtered], [":8080  TCP  127.0.0.1"]
        )
        self.assertEqual(filtered[0].subtitle, "nginx (PID 456)")
        self.assertEqual(len(port_filtered), 1)
        self.assertEqual(port_filtered[0].title, ":3000  TCP  127.0.0.1")
        self.assertTrue(all(isinstance(result, PluginResult) for result in all_results))
        self.assertTrue(
            all("launcher-port-row" in result.style_classes for result in all_results)
        )

    def test_kill_sends_sigterm_to_listed_process(self):
        info = PortInfo("tcp", "127.0.0.1", 3000, 123, "node")
        plugin = PortPlugin()
        with mock.patch("plugins.port.list_ports", return_value=[info]):
            result = plugin.handle("")[0]
        with mock.patch("plugins.port.kill_process", return_value=None) as kill:
            self.assertTrue(plugin.kill(result))
            kill.assert_called_once_with(123)

    def test_kill_refuses_protected_or_unknown_pids(self):
        plugin = PortPlugin()
        for pid in (None, 1, os.getpid()):
            result = PluginResult(
                ":3000",
                data=PortInfo("tcp", "127.0.0.1", 3000, pid, "node"),
            )
            with mock.patch("plugins.port.kill_process") as kill:
                self.assertFalse(plugin.kill(result))
                kill.assert_not_called()

    def test_kill_reports_permission_or_missing_process(self):
        result = PluginResult(
            ":3000", data=PortInfo("tcp", "127.0.0.1", 3000, 123, "node")
        )
        plugin = PortPlugin()
        with mock.patch("plugins.port.kill_process", return_value="permission denied"):
            self.assertFalse(plugin.kill(result))

    def test_no_results_and_cancelled(self):
        plugin = PortPlugin()
        with mock.patch("plugins.port.list_ports", return_value=[]):
            result = plugin.handle("missing")
        self.assertEqual(len(result), 1)
        self.assertIn("No listening ports", result[0].title)

        plugin.cancel()
        with mock.patch("plugins.port.list_ports") as list_ports:
            self.assertEqual(plugin.handle(""), [])
            list_ports.assert_not_called()


if __name__ == "__main__":
    unittest.main()
