"""Refresh the Windows agent bundle with the current agent code.

The bundle (``dist/netplot-agent-win-x64.zip``) embeds a Windows Python 3.12
runtime plus the ``netplot`` package and the launcher scripts.  The runtime is
not reproducible from this repo, so this script rewrites the existing zip in
place: it replaces every ``netplot/**`` entry with the current source tree and
the launcher files (``packaging/win_bundle/*``) with their templates, keeping
the runtime entries untouched.

Usage:
    python3 packaging/update_bundle.py [path/to/bundle.zip]
"""

from __future__ import annotations

import os
import sys
import time
import zipfile

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_ZIP = os.path.join(REPO, "dist", "netplot-agent-win-x64.zip")
WIN_BUNDLE = os.path.join(REPO, "packaging", "win_bundle")
LAUNCHERS = ["config.txt", "run-agent.bat", "install-service.bat",
             "run-agent-hidden.vbs", "README.txt"]


def collect_replacements() -> dict[str, bytes]:
    out: dict[str, bytes] = {}
    pkg = os.path.join(REPO, "netplot")
    for root, dirs, files in os.walk(pkg):
        dirs[:] = [d for d in dirs if d != "__pycache__"]
        for name in files:
            if not (name.endswith(".py") or name.endswith(".html")):
                continue
            full = os.path.join(root, name)
            arc = os.path.relpath(full, REPO).replace(os.sep, "/")
            with open(full, "rb") as fh:
                out[arc] = fh.read()
    for name in LAUNCHERS:
        src = os.path.join(WIN_BUNDLE, name)
        if os.path.exists(src):
            with open(src, "rb") as fh:
                out[name] = fh.read()
    return out


def main(argv):
    zip_path = os.path.abspath(argv[1]) if len(argv) > 1 else DEFAULT_ZIP
    if not os.path.exists(zip_path):
        print(f"bundle not found: {zip_path}")
        return 1
    repl = collect_replacements()
    tmp = zip_path + ".tmp"
    now = time.localtime()[:6]
    written = []
    with zipfile.ZipFile(zip_path) as zin, \
            zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zout:
        seen = set()
        for info in zin.infolist():
            name = info.filename
            if name in repl:
                data = repl[name]
                written.append(name)
            else:
                data = zin.read(name)
            zi = zipfile.ZipInfo(name, date_time=now)
            zi.compress_type = zipfile.ZIP_DEFLATED
            zi.external_attr = info.external_attr
            zout.writestr(zi, data)
            seen.add(name)
        for name, data in repl.items():
            if name in seen:
                continue
            zi = zipfile.ZipInfo(name, date_time=now)
            zi.compress_type = zipfile.ZIP_DEFLATED
            zi.external_attr = 0o100644 << 16
            zout.writestr(zi, data)
            written.append(name)
    os.replace(tmp, zip_path)
    print(f"updated {len(written)} entries in {zip_path}")
    for name in sorted(written):
        print("  ", name)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))