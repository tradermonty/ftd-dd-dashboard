"""Replay the vendored skills (vendor/, VENDOR.lock) day by day on the local FMP cache.

Each session since 2000-01-03 is judged from the 500 bars that end on it, the way the skill
runs in production. Writes one row per session to <out csv>.

usage: python pages/replay.py <out csv>
"""

import csv
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from engine import loader  # noqa: E402
from engine.events import distribution_days  # noqa: E402

WINDOW = 500
START = "2000-01-03"


def load_skill():
    """ftd-detector's rally_tracker from vendor/ (engine.loader caches the calendar lookups)."""
    return loader.load_ftd_modules().rally_tracker


def load_dd():
    """The production ibd_monitor of vendor/ibd_dd with its default config."""
    mods = loader.load_dd_modules()
    mon, config = mods.monitor, mods.config
    return mon, config, mon._build_rule(config), mon._build_thresholds(config)


def dd_day(dd, window_newest_first):
    """One production analyze_index call, as ibd_monitor.main runs it (as_of=None)."""
    mon, config, rule, thresholds = dd
    hist = [dict(b) for b in window_newest_first]
    res, _ = mon.analyze_index("X", "X", hist, config, rule, thresholds, None)
    recs = res.active_distribution_days + res.removed_distribution_days
    return res, [
        {
            "date": r["date"],
            "dd_index": r["dd_index"],
            "status": r["status"],
            "removal_reason": r["removal_reason"],
            "pct_change": r["pct_change"],
            "volume_change_pct": r["volume_change_pct"],
        }
        for r in recs
    ]


def bars(prefix: str) -> list[dict]:
    out = {}
    for p in sorted((ROOT / "data/raw").glob(f"{prefix}_*.json")):
        for b in json.loads(p.read_text()):
            out[b["date"]] = b
    return [out[d] for d in sorted(out)]


def main(out: Path) -> None:
    rt = load_skill()
    dd = load_dd()
    dd_window = int(dd[1].get("lookback_days", 80)) + 5  # what ibd_monitor.main fetches
    sp, nq = bars("GSPC"), bars("IXIC")
    dates = [b["date"] for b in sp]
    if dates != [b["date"] for b in nq]:
        raise SystemExit("S&P 500 and Nasdaq bars are not on the same sessions")
    first = next(i for i, d in enumerate(dates) if d >= START)
    if first + 1 < WINDOW:  # production judges every day on 500 bars
        raise SystemExit(f"only {first + 1} bars up to {START}; fetch from an earlier date")
    rows, dd_rows, t0 = [], [], time.time()
    for i, d in enumerate(dates):
        if d < START:
            continue
        lo = max(0, i - WINDOW + 1)
        s = rt.get_market_state(sp[lo : i + 1][::-1], nq[lo : i + 1][::-1])
        dlo = max(0, i - dd_window + 1)
        dd_res = {}
        for sym, k, series in (("^GSPC", "sp500", sp), ("^IXIC", "nasdaq", nq)):
            res, recs = dd_day(dd, series[dlo : i + 1][::-1])
            dd_res[k] = res
            dd_rows.append({"index": sym, "date": d, "_dd": recs})
        row = {
            "date": d,
            "combined_status": s.get("market_status"),
            "combined_state": s["combined_state"],
        }
        for k in ("sp500", "nasdaq"):
            a = s[k]
            ra = a.get("rally_attempt") or {}
            cyc = a.get("cycle") or {}
            f = a.get("ftd") or {}
            row.update(
                {
                    f"{k}_state": a["state"],
                    f"{k}_status": a.get("market_status"),
                    f"{k}_day1": ra.get("day1_date"),
                    f"{k}_day": ra.get("current_day_count"),
                    f"{k}_ref_low_date": ra.get("reference_low_date"),
                    f"{k}_ftd": f.get("ftd_date") if f.get("ftd_detected") else None,
                    f"{k}_pressure": "|".join(cyc.get("pressure_reasons") or []),
                    f"{k}_active_dd": cyc.get("active_distribution_days"),
                    f"{k}_is_dd": dd_res[k].is_distribution_day_today,
                    f"{k}_d5": dd_res[k].d5_count,
                    f"{k}_d15": dd_res[k].d15_count,
                    f"{k}_d25": dd_res[k].d25_count,
                    f"{k}_risk": dd_res[k].risk_level,
                    # set when an early close made the skill compare volume with an older
                    # full session instead of the previous day
                    f"{k}_vref": dd_res[k].today.get("volume_reference_date") or "",
                }
            )
        rows.append(row)
        if len(rows) % 1000 == 0:
            print(f"  {len(rows)} sessions, {time.time() - t0:.0f}s", flush=True)
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(".tmp")
    with tmp.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    # one row per DD, expiry and invalidation as the research build derives them
    dd_out = out.with_name("dd_days.csv")
    events = distribution_days(dd_rows, dates)
    with dd_out.with_suffix(".tmp").open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=["index", "date", "expires_on", "invalidated_on"])
        w.writeheader()
        w.writerows({k: e[k] or "" for k in w.fieldnames} for e in events)
    dd_out.with_suffix(".tmp").replace(dd_out)
    tmp.replace(out)  # the replay CSV last: both files move only once both are written
    print(f"wrote {dd_out} ({len(events)} distribution days)")
    print(f"wrote {out} ({len(rows)} sessions, last {rows[-1]['date']}, {time.time() - t0:.0f}s)")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
