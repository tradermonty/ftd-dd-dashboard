"""Thin wrapper over the vendored production `ibd_monitor` (pinned in vendor/VENDOR.lock).

`analyze` runs production `ibd_monitor.analyze_index` exactly as `ibd_monitor.main` does
(as_of=None, the vendored config/default.yaml) and returns its counts, risk level and DD
records in the shape the replay and the research code read. `build_rule`,
`build_thresholds` and `compute_market_below_ma` call the production helpers, with an
optional config override (research variants change `min_decline_pct` this way).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from engine import loader

# Values of vendor/ibd_dd/config/default.yaml (tested against the vendored file)
DEFAULT_RULE_CONFIG = {
    "min_decline_pct": -0.002,
    "expiration_sessions": 25,
    "invalidation_gain_pct": 0.05,
    "invalidation_price_source": "high",
}
DEFAULT_RISK_CONFIG = {
    "caution": {"d25_count": 3},
    "high": {"d25_count": 5, "d15_count": 3, "d5_count": 2},
    "severe": {"d25_count": 6, "d15_count": 4, "severe_ma_d25": 5},
}
DEFAULT_MA_CONFIG = {"enabled": True, "ema_periods": [21], "sma_periods": [50]}


@dataclass
class DDDay:
    d5: int
    d15: int
    d25: int
    today_is_dd: bool
    records: list[Any] = field(default_factory=list)
    skipped: list[dict] = field(default_factory=list)
    risk_level: str = "NORMAL"
    market_below_ma: bool | None = None
    # set when an early close made the skill compare today's volume with an older full
    # session instead of the previous day (#892)
    volume_reference_date: str | None = None


def _monitor():
    return loader.load_dd_modules().monitor


def config() -> dict:
    """The vendored production configuration (config/default.yaml)."""
    return loader.load_dd_modules().config


def build_thresholds(risk_cfg: dict | None = None):
    """Production ibd_monitor._build_thresholds on the default or the given thresholds."""
    cfg = risk_cfg if risk_cfg is not None else config().get("risk_thresholds")
    return _monitor()._build_thresholds({"risk_thresholds": cfg})


def build_rule(rule_cfg: dict | None = None):
    """Production ibd_monitor._build_rule on the default or the given rule config."""
    cfg = rule_cfg if rule_cfg is not None else config().get("distribution_day_rule")
    return _monitor()._build_rule({"distribution_day_rule": cfg})


def compute_market_below_ma(effective_history: list[dict], ma_cfg: dict | None = None):
    """`market_below_21ema_or_50ma` of production ibd_monitor._compute_ma_filters.

    `effective_history` is newest-first; True only when the close is below BOTH the 21EMA
    and the 50SMA, None when either cannot be computed or the filter is disabled.
    """
    cfg = ma_cfg if ma_cfg is not None else config().get("moving_average_filters") or {}
    filters, _ = _monitor()._compute_ma_filters(effective_history, cfg)
    return filters["market_below_21ema_or_50ma"]


def analyze(history_newest_first: list[dict], rule=None, thresholds=None) -> DDDay:
    """One production analyze_index call, as ibd_monitor.main runs it (as_of=None).

    analyze_index normalizes its input in place, so it gets a copy of each bar.
    """
    dd = loader.load_dd_modules()
    rule = rule if rule is not None else build_rule()
    thresholds = thresholds if thresholds is not None else build_thresholds()
    hist = [dict(b) for b in history_newest_first]
    res, _ = dd.monitor.analyze_index("X", "X", hist, dd.config, rule, thresholds, None)
    records = [
        dd.models.DDRecord(**r)
        for r in res.active_distribution_days + res.removed_distribution_days
    ]
    records.sort(key=lambda r: r.dd_index)
    return DDDay(
        d5=res.d5_count,
        d15=res.d15_count,
        d25=res.d25_count,
        today_is_dd=res.is_distribution_day_today,
        records=records,
        skipped=list(res.skipped_sessions),
        risk_level=res.risk_level,
        market_below_ma=res.trend_filters.get("market_below_21ema_or_50ma"),
        volume_reference_date=res.today.get("volume_reference_date"),
    )
