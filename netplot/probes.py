"""Probe implementations: continuous ICMP ping and raw TCP connect.

Auto-detects the operating system and picks the right ``ping`` invocation and
output parser (Linux/macOS iputils ``ping`` vs Windows ``ping.exe``). The TCP
probe uses stdlib asyncio sockets and is fully cross-platform.

Each probe is a coroutine that calls ``emit(ProbeResult)`` for every completed
probe tick.  ``stop`` is an asyncio.Event the owning loop sets for shutdown.
"""

from __future__ import annotations

import asyncio
import errno
import os
import re
import socket
import time
from dataclasses import dataclass
from typing import Callable, Optional

IS_WINDOWS = os.name == "nt"


@dataclass
class ProbeResult:
    ts: float
    seq: int
    rtt_ms: Optional[float] = None
    lost: bool = False
    # why the probe failed: "timeout" (no reply at all), "unreachable:<src>",
    # "ttl_expired:<src>", "transmit_failed", "general_failure",
    # "connection_refused", "dns_failed", "host_unreachable",
    # "network_unreachable", "error:<name>"
    reason: Optional[str] = None


# Linux/macOS iputils ping lines:
#   "... icmp_seq=12 ... time=34.5 ms"   and   "no answer yet for icmp_seq=12"
_REPLY_RE = re.compile(r"icmp_seq=(\d+).*?time=([0-9.]+)")
_OSS_RE = re.compile(r"no answer yet for icmp_seq=(\d+)")
# "From 192.168.1.1 icmp_seq=7 Destination Host Unreachable"
_POSIX_UNREACH_RE = re.compile(
    r"From ([^\s]+) icmp_seq=(\d+)\s+(.*(?:[Uu]nreachable|[Ee]xceeded).*)")

# Windows ping.exe replies:
#   "Reply from 1.1.1.1: bytes=32 time=30ms TTL=59"  (time= or time<)
_WIN_REPLY_RE = re.compile(r"Reply from .*?time[=<]([\d.]+)\s*ms")
# "Reply from 192.168.1.1: Destination host unreachable." (no time= field)
_WIN_ERR_RE = re.compile(r"Reply from ([^\s:]+):\s*(.+)")


def _classify_error(src: str, text: str) -> str:
    low = text.lower()
    if "unreachable" in low:
        return f"unreachable:{src}"
    if "expired in transit" in low or "time to live" in low:
        return f"ttl_expired:{src}"
    return f"error:{src}:{text.strip()[:60]}"


def _terminate(proc: asyncio.subprocess.Process):
    if proc.returncode is None:
        try:
            proc.terminate()
        except ProcessLookupError:
            pass


async def icmp_loop(host, interval, emit, stop):
    """ICMP ping with OS-specific command and parser."""
    if IS_WINDOWS:
        await _icmp_windows_loop(host, interval, emit, stop)
    else:
        await _icmp_posix_loop(host, interval, emit, stop)


async def _icmp_posix_loop(host, interval, emit, stop):
    wait = max(2.0, interval)  # how long ping waits before declaring loss
    # A "no answer yet" marker is provisional: ping prints it before the probe
    # has actually failed, and an ICMP error ("Destination Host Unreachable")
    # or a late reply for the same seq can still arrive afterwards (after the
    # ARP timeout, typically a few seconds).  Hold each unanswered seq back for
    # ``grace`` seconds so the real reason wins instead of logging both a
    # timeout and an unreachable for the same packet.  The grace has to cover
    # the kernel's ARP resolution timeout (~3-5 s) before the ICMP error shows.
    grace = wait + 4.0
    while not stop.is_set():
        cmd = ["ping", "-n", "-O", "-i", str(interval), "-W", str(wait), host]
        try:
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL,
            )
        except (OSError, ValueError):
            await asyncio.sleep(max(interval, 1.0))
            continue

        try:
            pending: dict[int, float] = {}   # seq -> time first seen unanswered
            resolved: set[int] = set()       # seqs with a reply or an ICMP error

            def flush(force: bool = False):
                now = time.time()
                for seq_no in list(pending):
                    seen = pending[seq_no]
                    if force or now - seen >= grace:
                        pending.pop(seq_no, None)
                        resolved.add(seq_no)
                        emit(ProbeResult(seen, seq_no, lost=True,
                                         reason="timeout"))

            async for raw in proc.stdout:
                line = raw.decode(errors="replace").strip()
                m = _REPLY_RE.search(line)
                if m:
                    seq_no = int(m.group(1))
                    pending.pop(seq_no, None)
                    resolved.add(seq_no)
                    emit(ProbeResult(time.time(), seq_no,
                                     rtt_ms=float(m.group(2))))
                    flush()
                    continue
                m3 = _POSIX_UNREACH_RE.search(line)
                if m3:
                    seq_no = int(m3.group(2))
                    pending.pop(seq_no, None)
                    resolved.add(seq_no)
                    emit(ProbeResult(time.time(), seq_no, lost=True,
                                     reason=_classify_error(m3.group(1),
                                                            m3.group(3))))
                    flush()
                    continue
                m2 = _OSS_RE.search(line)
                if m2:
                    seq_no = int(m2.group(1))
                    if seq_no not in resolved and seq_no not in pending:
                        pending[seq_no] = time.time()
                flush()
            flush(force=True)
            await proc.wait()
        except asyncio.CancelledError:
            _terminate(proc)
            raise
        _terminate(proc)
        await asyncio.sleep(max(interval, 1.0))


async def _icmp_windows_loop(host, interval, emit, stop):
    """Windows ping -t never stops on its own; it paces itself (~1/sec).

    -w bounds how long ping waits for one reply.  Without it Windows waits
    4 s before printing "Request timed out", so a single lost probe makes a
    ~5 s hole in the record and outage durations are overstated by ~4 s.
    Setting -w to the probe interval keeps the cadence near 1 probe/s even
    while probes are failing, and lets a lost row be stamped with its send
    time (print time minus the wait).
    """
    wait_s = max(interval or 1.0, 0.25)
    wait_ms = int(round(wait_s * 1000))
    args = ["ping", "-t", "-w", str(wait_ms), host]
    while not stop.is_set():
        try:
            proc = await asyncio.create_subprocess_exec(
                *args,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL,
            )
        except OSError:
            await asyncio.sleep(1.0)
            continue

        seq = 0
        try:
            async for raw in proc.stdout:
                line = raw.decode(errors="replace").strip()
                m = _WIN_REPLY_RE.search(line)
                if m:
                    seq += 1
                    emit(ProbeResult(time.time(), seq, rtt_ms=float(m.group(1))))
                    continue
                low = line.lower()
                if "timed out" in low or "no reply" in low:
                    seq += 1
                    # ping prints this after waiting -w; the probe was sent
                    # wait_s earlier, so stamp the failure at its send time.
                    emit(ProbeResult(time.time() - wait_s, seq, lost=True,
                                     reason="timeout"))
                    continue
                me = _WIN_ERR_RE.search(line)
                if me and ("unreachable" in low or "expired" in low
                           or "time to live" in low):
                    seq += 1
                    emit(ProbeResult(time.time(), seq, lost=True,
                                     reason=_classify_error(me.group(1),
                                                            me.group(2))))
                    continue
                if "transmit failed" in low or "general failure" in low:
                    seq += 1
                    emit(ProbeResult(
                        time.time(), seq, lost=True,
                        reason=("transmit_failed" if "transmit failed" in low
                                else "general_failure")))
            await proc.wait()
        except asyncio.CancelledError:
            _terminate(proc)
            raise
        _terminate(proc)
        await asyncio.sleep(1.0)


async def tcp_loop(host, port, interval, timeout, emit, stop):
    """Probe a TCP endpoint by timing a connect() to ``host:port``."""
    ip = host
    try:
        infos = await asyncio.get_event_loop().getaddrinfo(
            host, port, type=socket.SOCK_STREAM)
        if infos:
            ip = infos[0][4][0]
    except OSError:
        pass

    seq = 0
    while not stop.is_set():
        seq += 1
        start = time.monotonic()
        successful = False
        rtt = None
        reason = None
        try:
            reader, writer = await asyncio.wait_for(
                asyncio.open_connection(ip, port), timeout=timeout)
            rtt = (time.monotonic() - start) * 1000.0
            successful = True
            try:
                writer.close()
                await writer.wait_closed()
            except Exception:
                pass
        except asyncio.TimeoutError:
            reason = "timeout"
        except ConnectionRefusedError:
            reason = "connection_refused"
        except socket.gaierror:
            reason = "dns_failed"
        except OSError as exc:
            if exc.errno == errno.EHOSTUNREACH:
                reason = "host_unreachable"
            elif exc.errno == errno.ENETUNREACH:
                reason = "network_unreachable"
            else:
                reason = f"error:{type(exc).__name__}"

        if stop.is_set():
            break
        emit(ProbeResult(time.time(), seq, rtt_ms=rtt, lost=not successful,
                         reason=None if successful else (reason or "timeout")))
        await asyncio.sleep(max(interval, 0.0))
