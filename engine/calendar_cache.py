"""Cache the exchange-calendar lookups of a vendored `_market_calendar` module.

The skills ask the exchange calendar about each bar on every call (about 0.1 s each), which
makes a 26-year day-by-day replay take hours. A session's calendar entry never changes, so
the answers are read once for 1990-2035 and served from memory. The skill's own logic is
untouched; the shortcut is spot-checked against the module's original answers on recent
sessions and the latest known early closes, so a calendar change cannot silently diverge.
"""

from __future__ import annotations

import functools
from datetime import date
from types import ModuleType

VENUES = ("XNYS",)  # anything else goes to the skill unchanged
SPAN = (date(1990, 1, 1), date(2035, 12, 31))


@functools.cache
def early_closes() -> frozenset:
    import pandas_market_calendars as pmc

    nyse = pmc.get_calendar("NYSE")
    sched = nyse.schedule(start_date=SPAN[0].isoformat(), end_date=SPAN[1].isoformat())
    return frozenset(ts.date() for ts in nyse.early_closes(sched).index)


def install(cal: ModuleType) -> None:
    """Replace cal.is_early_close and cal.session_for_date with cached equivalents."""
    if getattr(cal, "_ftd_dd_cached", False):
        return
    original_early = cal.is_early_close
    original_session = cal.session_for_date
    early = early_closes()
    probe = sorted(early)[-12:] + [date(2026, 11, 25), date(2026, 11, 30), date(2025, 7, 7)]
    for d in probe:
        if original_early("XNYS", d) != (d in early):
            raise RuntimeError(f"early-close shortcut disagrees with the skill on {d}")

    def _cached(venue, session_date) -> bool:
        return venue in VENUES and type(session_date) is date and SPAN[0] <= session_date <= SPAN[1]

    def is_early_close(venue, session_date):
        if not _cached(venue, session_date):
            return original_early(venue, session_date)
        return session_date in early

    norm, tz, sched = cal._schedule("XNYS", *SPAN)
    rows = {ts.date(): row for ts, row in sched.iterrows()}

    @functools.cache
    def session_for_date(venue, session_date):
        if not _cached(venue, session_date):
            return original_session(venue, session_date)
        row = rows.get(session_date)
        return None if row is None else cal._session_from_row(norm, tz, session_date, row)

    for d in probe + [date(2026, 11, 26), date(2026, 11, 28)]:
        if original_session("XNYS", d) != session_for_date("XNYS", d):
            raise RuntimeError(f"session shortcut disagrees with the skill on {d}")
    cal.is_early_close = is_early_close
    cal.session_for_date = session_for_date
    cal._ftd_dd_cached = True
