#!/usr/bin/env python3
"""Vendor the FTD / DD decision modules from a claude-trading-skills checkout.

Files are read with `git show <ref>:<path>` (committed blobs only, never the working
tree) and written byte-for-byte. VENDOR.lock records the source ref and SHA-256s.

Usage:
    python scripts/sync_vendor.py --src <checkout> --ref <git sha>
"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# source path in claude-trading-skills -> path under vendor/
FTD_SRC = "skills/ftd-detector/scripts"
DD_SRC = "skills/ibd-distribution-day-monitor"
FTD_FILES = (
    "_market_calendar.py",
    "_price_bars.py",
    "ftd_lifecycle.py",
    "post_ftd_monitor.py",
    "rally_tracker.py",
)
DD_FILES = (
    "_fmp_compat.py",
    "_market_calendar.py",
    "data_loader.py",
    "distribution_day_tracker.py",
    "exposure_policy.py",
    "fmp_client.py",
    "history_utils.py",
    "ibd_monitor.py",
    "math_utils.py",
    "models.py",
    "report_generator.py",
    "risk_classifier.py",
)
FILE_MAP: dict[str, str] = {
    **{f"{FTD_SRC}/{f}": f"ftd_detector/{f}" for f in FTD_FILES},
    **{f"{DD_SRC}/scripts/{f}": f"ibd_dd/scripts/{f}" for f in DD_FILES},
    # ibd_monitor.load_config(None) reads ../config/default.yaml next to its scripts/
    f"{DD_SRC}/config/default.yaml": "ibd_dd/config/default.yaml",
}


def _git(src: Path, *args: str) -> bytes:
    return subprocess.run(["git", "-C", str(src), *args], check=True, capture_output=True).stdout


def sync(src: Path, ref: str, dest_root: Path = ROOT) -> dict:
    src = Path(src)
    full_ref = _git(src, "rev-parse", "--verify", f"{ref}^{{commit}}").decode().strip()
    remote = ""
    try:
        remote = _git(src, "config", "--get", "remote.origin.url").decode().strip()
    except subprocess.CalledProcessError:
        pass

    files = []
    for srcpath, rel in FILE_MAP.items():
        blob = _git(src, "show", f"{full_ref}:{srcpath}")
        out = dest_root / "vendor" / rel
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(blob)
        files.append(
            {
                "source": srcpath,
                "dest": f"vendor/{rel}",
                "sha256": hashlib.sha256(blob).hexdigest(),
            }
        )
    lock = {"source_repo": remote or "claude-trading-skills", "ref": full_ref, "files": files}
    (dest_root / "vendor" / "VENDOR.lock").write_text(
        json.dumps(lock, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    return lock


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--src", required=True, type=Path, help="claude-trading-skills checkout")
    ap.add_argument("--ref", required=True, help="git commit SHA to vendor from")
    args = ap.parse_args(argv)
    lock = sync(args.src, args.ref)
    print(f"vendored {len(lock['files'])} files from {lock['ref']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
