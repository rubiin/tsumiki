"""Launcher slash command: /port — list ports used by processes."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from typing import ClassVar

from fabric.utils import logger

from plugins.kill import kill_process
from utils.functions import find_executable
from utils.plugin_manager import (
    LauncherPlugin,
    PluginResult,
    SubprocessTimeoutError,
    run_subprocess,
)

_PORT_TIMEOUT_SECONDS = 5
_SS_HEADER_RE = re.compile(r"^\s*Netid\b")
_SS_PROCESS_RE = re.compile(r'\("([^"]+)",pid=(\d+)')


@dataclass(frozen=True)
class PortInfo:
    """One listening socket, optionally attributed to one owning process."""

    protocol: str
    address: str
    port: int
    pid: int | None
    process: str


def _split_address_port(value: str) -> tuple[str, int] | None:
    value = value.strip()
    match = re.fullmatch(r"\[([^\]]+)\](%[^:]+)?(?::(\d+))?", value)
    if match and match.group(3):
        address = match.group(1) + (match.group(2) or "")
        return address, int(match.group(3))
    # Bracketed IPv6 with port uses ``[::1]:8080``.
    match = re.fullmatch(r"\[([^\]]+)\]:(\d+)", value)
    if match:
        return match.group(1), int(match.group(2))
    address, separator, port = value.rpartition(":")
    if not separator or not port.isdigit():
        return None
    if address.startswith("[") and address.endswith("]"):
        address = address[1:-1]
    return address, int(port)


def _finalize(rows: list[PortInfo]) -> list[PortInfo]:
    unique = sorted(
        set(rows),
        key=lambda row: (
            row.port,
            row.protocol,
            row.address,
            row.process,
            row.pid or 0,
        ),
    )
    return unique


def parse_ss_output(output: str) -> list[PortInfo]:
    """Parse listening sockets from ``ss -tulpn`` output."""
    rows: list[PortInfo] = []
    for line in output.splitlines():
        if not line.strip() or _SS_HEADER_RE.match(line):
            continue
        fields = line.split()
        if len(fields) < 5:
            continue
        address_port = _split_address_port(fields[4])
        if address_port is None:
            continue
        address, port = address_port
        protocol = fields[0].lower()
        process_field = " ".join(fields[5:])
        processes = _SS_PROCESS_RE.findall(process_field)
        if not processes:
            rows.append(PortInfo(protocol, address, port, None, ""))
        else:
            rows.extend(
                PortInfo(protocol, address, port, int(pid), name)
                for name, pid in processes
            )
    return _finalize(rows)


def parse_lsof_output(output: str) -> list[PortInfo]:
    """Parse ``lsof -nP`` TCP-listening + UDP output."""
    rows: list[PortInfo] = []
    for line in output.splitlines():
        if not line.strip() or line.startswith("COMMAND "):
            continue
        fields = line.split(maxsplit=8)
        if len(fields) < 9 or fields[7].lower() not in ("tcp", "udp"):
            continue
        name_field = fields[8].split()[0] if fields[8].split() else ""
        local_name = name_field.split("->", 1)[0]
        address_port = _split_address_port(local_name)
        if address_port is None:
            continue
        address, port = address_port
        try:
            pid: int | None = int(fields[1])
        except ValueError:
            pid = None
        rows.append(
            PortInfo(
                protocol=fields[7].lower(),
                address=address,
                port=port,
                pid=pid,
                process=fields[0],
            )
        )
    return _finalize(rows)


def list_ports(runner=None) -> list[PortInfo]:
    """Return listening TCP + UDP ports, preferring ``ss`` then ``lsof``."""
    run = runner or run_subprocess
    ss = find_executable("ss")
    if ss is not None:
        try:
            result = run(
                [ss, "-tulpn"],
                capture_output=True,
                text=True,
                timeout=_PORT_TIMEOUT_SECONDS,
            )
            if result.returncode == 0:
                return parse_ss_output(result.stdout)
        except (OSError, SubprocessTimeoutError, ValueError):
            pass

    lsof = find_executable("lsof")
    if lsof is not None:
        try:
            result = run(
                [
                    lsof,
                    "-nP",
                    "-iTCP",
                    "-sTCP:LISTEN",
                    "-iUDP",
                ],
                capture_output=True,
                text=True,
                timeout=_PORT_TIMEOUT_SECONDS,
            )
            if result.returncode == 0:
                return parse_lsof_output(result.stdout)
        except (OSError, SubprocessTimeoutError, ValueError):
            pass
    return []


def _result(info: PortInfo) -> PluginResult:
    process = info.process or ""
    if process and info.pid is not None:
        detail = f"{process} (PID {info.pid})"
    else:
        detail = process or "—"
    return PluginResult(
        title=f":{info.port}  {info.protocol.upper()}  {info.address}",
        subtitle=detail,
        icon="",
        data=info,
        style_classes=["launcher-port-row"],
    )


def _matches(info: PortInfo, query: str) -> bool:
    query = query.strip().casefold()
    if not query:
        return True
    result = _result(info)
    haystack = [
        info.protocol,
        info.address,
        str(info.port),
        info.process,
        str(info.pid or ""),
        result.title,
        result.subtitle,
    ]
    return any(query in value.casefold() for value in haystack)


class PortPlugin(LauncherPlugin):
    """Slash command: /port — show listening ports and owning processes."""

    name = "port"
    description = "List ports used by processes"
    icon = "network-server-symbolic"
    aliases: ClassVar[list[str]] = []
    debounce_ms = 400

    def handle(self, args: str) -> list[PluginResult]:
        if self.is_cancelled():
            return []
        query = args.strip()
        ports = list_ports(runner=self.run_subprocess)
        if self.is_cancelled():
            return []
        matches = [info for info in ports if _matches(info, query)]
        if not matches:
            detail = f" matching '{query}'" if query else ""
            return [
                PluginResult(
                    f"No listening ports{detail}",
                    subtitle="Listening TCP + UDP sockets",
                    icon="dialog-info-symbolic",
                )
            ]
        return [_result(info) for info in matches]

    def kill(self, result: PluginResult | None = None) -> bool:
        """Send SIGTERM to a listed process; protect init and this bar."""
        info = result.data if result is not None else None
        pid = getattr(info, "pid", None)
        if pid is None or pid <= 1 or pid == os.getpid():
            return False
        error = kill_process(pid)
        if error is not None:
            logger.warning(f"[Launcher] /port kill {pid} failed: {error}")
            return False
        return True

    def execute(self, result: PluginResult | None = None) -> bool:
        return False
