"""CSV log of packet-loss events.

Every failed probe is written to a plain CSV file with an exact local and UTC
timestamp, and each run of losses is closed with a ``recovered`` row giving the
outage duration and the RTT of the probe that re-established contact.  The file
is deliberately simple so it can be mailed to an ISP or opened in a
spreadsheet without any extra tooling.

Columns
-------
ts_local            probe time, local timezone (ISO 8601 with UTC offset)
ts_utc              probe time, UTC (ISO 8601)
event               ``loss`` for a failed probe, ``recovered`` when the host
                    answers again after one or more losses
agent               agent name (what the server calls this monitor)
host                probed host / IP
probe               icmp or tcp
seq                 probe sequence number from the probe loop
lost_streak         consecutive lost probes so far (``loss`` rows) or total
                    packets lost during the outage (``recovered`` rows)
loss_started_local  local time of the first lost probe in the current outage
outage_seconds      seconds elapsed since the outage began
rtt_ms              RTT of the probe that restored contact (``recovered`` only)
last_good_rtt_ms    RTT of the last successful probe before the outage

The log is append-only and rotated at ``max_bytes`` (default 5 MB) keeping
``backups`` older files (``<path>.1`` ... ``<path>.N``), so it can run
indefinitely on a monitoring endpoint.
"""

from __future__ import annotations

import csv
import os
import threading
from datetime import datetime, timezone
from typing import Optional

HEADER = [
    "ts_local", "ts_utc", "event", "agent", "host", "probe", "seq",
    "lost_streak", "loss_started_local", "outage_seconds", "rtt_ms",
    "last_good_rtt_ms", "reason",
]


def iso_local(ts: float) -> str:
    return datetime.fromtimestamp(ts).astimezone().isoformat(timespec="milliseconds")


def iso_utc(ts: float) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).isoformat(timespec="milliseconds")


class LossLog:
    """Appends one CSV row per lost probe (plus a recovery row) to a file."""

    def __init__(self, path: str, agent: str = "",
                 max_bytes: int = 5 * 1024 * 1024, backups: int = 3):
        self.path = os.path.expanduser(path)
        self.agent = agent
        self.max_bytes = max_bytes
        self.backups = backups
        self._lock = threading.Lock()
        self._state: dict[int, dict] = {}
        self._fh = None
        self._size = 0
        self._open()

    # ------------------------------------------------------------------ file
    def _open(self):
        os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
        new = not os.path.exists(self.path) or os.path.getsize(self.path) == 0
        self._fh = open(self.path, "a", newline="", encoding="utf-8")
        self._size = 0 if new else os.path.getsize(self.path)
        if new:
            self._write_rows([HEADER])

    def _rotate(self):
        self._fh.close()
        for i in range(self.backups, 0, -1):
            src = self.path if i == 1 else f"{self.path}.{i - 1}"
            dst = f"{self.path}.{i}"
            if os.path.exists(src):
                os.replace(src, dst)
        self._open()

    def _write_rows(self, rows):
        writer = csv.writer(self._fh, lineterminator="\n")
        writer.writerows(rows)
        self._fh.flush()
        self._size = os.path.getsize(self.path)
        if self._size >= self.max_bytes:
            self._rotate()

    def close(self):
        with self._lock:
            if self._fh:
                try:
                    self._fh.close()
                finally:
                    self._fh = None

    # --------------------------------------------------------------- recording
    def record(self, endpoint: dict, result) -> None:
        """Record one ProbeResult for an endpoint.

        ``result`` is a probes.ProbeResult (ts, seq, rtt_ms, lost).  A failed
        probe writes a ``loss`` row; the first success after one or more
        failures writes a ``recovered`` row summarising the outage.
        """
        eid = endpoint["id"]
        host = endpoint.get("host") or ""
        probe = endpoint.get("probe_type") or "icmp"
        with self._lock:
            st = self._state.setdefault(
                eid, {"streak": 0, "start": None, "last_rtt": None})
            rows = []
            if result.lost:
                st["streak"] += 1
                if st["start"] is None:
                    st["start"] = result.ts
                rows.append([
                    iso_local(result.ts), iso_utc(result.ts), "loss", self.agent,
                    host, probe, result.seq, st["streak"],
                    iso_local(st["start"]),
                    f"{result.ts - st['start']:.3f}",
                    "", "" if st["last_rtt"] is None else st["last_rtt"],
                    getattr(result, "reason", None) or "",
                ])
            else:
                if st["streak"] > 0:
                    rows.append([
                        iso_local(result.ts), iso_utc(result.ts), "recovered",
                        self.agent, host, probe, result.seq, st["streak"],
                        iso_local(st["start"]),
                        f"{result.ts - st['start']:.3f}",
                        ("" if result.rtt_ms is None
                         else round(result.rtt_ms, 2)),
                        "" if st["last_rtt"] is None else st["last_rtt"],
                        getattr(result, "reason", None) or "",
                    ])
                    st["streak"] = 0
                    st["start"] = None
                if result.rtt_ms is not None:
                    st["last_rtt"] = round(result.rtt_ms, 2)
            if rows:
                self._write_rows(rows)

    def reset(self, endpoint_id: Optional[int] = None):
        """Forget in-flight loss streaks (e.g. when an endpoint is removed)."""
        with self._lock:
            if endpoint_id is None:
                self._state.clear()
            else:
                self._state.pop(endpoint_id, None)