"""CSV export of recorded probe samples.

One row per probe, oldest first, with exact local and UTC timestamps so a
window of data can be handed to an ISP or opened in a spreadsheet.  Shared by
the ``/api/export`` HTTP endpoint and the ``netplot export`` CLI subcommand.
"""

from __future__ import annotations

import csv
from typing import Iterable, TextIO

from .losslog import iso_local, iso_utc

HEADER = ["ts_local", "ts_utc", "agent", "host", "probe", "seq", "rtt_ms",
          "lost", "reason"]


def write_samples_csv(rows: Iterable[dict], fh: TextIO) -> int:
    """Write sample dicts (from Store.export_rows) to ``fh``; return row count."""
    writer = csv.writer(fh, lineterminator="\n")
    writer.writerow(HEADER)
    n = 0
    for r in rows:
        rtt = r.get("rtt_ms")
        writer.writerow([
            iso_local(r["ts"]),
            iso_utc(r["ts"]),
            r.get("agent") or "",
            r.get("host") or "",
            r.get("probe_type") or "",
            r.get("seq", ""),
            "" if rtt is None else round(float(rtt), 2),
            "yes" if r.get("lost") else "no",
            r.get("reason") or "",
        ])
        n += 1
    return n