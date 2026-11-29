"""Load vendored decision modules without leaking module names or sys.path entries.

The skill scripts import each other by bare name (`from models import ...`,
`from _market_calendar import ...`) and ibd_monitor.py inserts its own folder into
sys.path at import. Each vendored file is executed as a fresh module under a private name;
while it executes, the modules it imports are registered under their bare names, and
afterwards sys.modules and sys.path are restored exactly.

- Both skills ship a byte-identical `_market_calendar.py` (checked); one instance is shared
  and its exchange-calendar lookups are cached (engine.calendar_cache) for speed.
- `load_rally_tracker(min_correction_pct=..., ftd_gain_minimum=...)` returns an independent
  rally_tracker instance whose MIN_CORRECTION_PCT / FTD_GAIN_MINIMUM globals are overridden
  (the vendored file stays byte-identical).
- rally_tracker reads its correction parameters from FTD_* environment variables; loading
  refuses to run when one is set, so every run uses the skill defaults.
"""

from __future__ import annotations

import importlib.util
import itertools
import os
import sys
from contextlib import contextmanager
from functools import cache
from pathlib import Path
from types import ModuleType, SimpleNamespace

VENDOR = Path(__file__).resolve().parents[1] / "vendor"
FTD_DIR = VENDOR / "ftd_detector"
DD_ROOT = VENDOR / "ibd_dd"
DD_DIR = DD_ROOT / "scripts"

# dependency order: every module is executed after the modules it imports
FTD_ORDER = ("_price_bars", "ftd_lifecycle", "rally_tracker", "post_ftd_monitor")
DD_ORDER = (
    "_fmp_compat",
    "fmp_client",
    "data_loader",
    "models",
    "math_utils",
    "history_utils",
    "distribution_day_tracker",
    "risk_classifier",
    "exposure_policy",
    "report_generator",
    "ibd_monitor",
)
# rally_tracker.resolve_parameters() reads these; the research uses the skill defaults only
FTD_ENV = ("FTD_RESUME_NEW_HIGH", "FTD_CORRECTION_DD_COUNT", "FTD_CORRECTION_MIN_DRAWDOWN_PCT")

_counter = itertools.count()


@contextmanager
def _bare_names(deps: dict[str, ModuleType]):
    """Register `deps` under their bare names; restore sys.modules and sys.path after."""
    sentinel = object()
    previous = {name: sys.modules.get(name, sentinel) for name in deps}
    path = list(sys.path)
    sys.modules.update(deps)
    try:
        yield
    finally:
        sys.path[:] = path
        for name, prev in previous.items():
            if prev is sentinel:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = prev


def _exec_module(path: Path, deps: dict[str, ModuleType] | None = None) -> ModuleType:
    """Execute `path` as a fresh module with `deps` importable by bare name."""
    register_as = f"_ftd_dd_vendor_{path.stem}_{next(_counter)}"
    spec = importlib.util.spec_from_file_location(register_as, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    with _bare_names({**(deps or {}), register_as: module}):  # dataclasses / enum need this
        spec.loader.exec_module(module)
    return module


def _check_env() -> None:
    found = [k for k in FTD_ENV if os.environ.get(k)]
    if found:
        raise RuntimeError(f"unset {', '.join(found)}: the research runs the skill defaults")


@cache
def market_calendar() -> ModuleType:
    """The shared, cached `_market_calendar` of both skills."""
    from engine import calendar_cache

    ftd, dd = FTD_DIR / "_market_calendar.py", DD_DIR / "_market_calendar.py"
    if ftd.read_bytes() != dd.read_bytes():
        raise ImportError("the two skills' _market_calendar.py differ; load them separately")
    cal = _exec_module(ftd)
    calendar_cache.install(cal)
    return cal


def _validate(value: float, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise TypeError(f"{name} must be a number, got {type(value).__name__}")
    if not value > 0:
        raise ValueError(f"{name} must be > 0, got {value}")
    return float(value)


@cache
def _ftd_deps() -> dict[str, ModuleType]:
    deps = {"_market_calendar": market_calendar()}
    for name in ("_price_bars", "ftd_lifecycle"):
        deps[name] = _exec_module(FTD_DIR / f"{name}.py", deps)
    return deps


def load_rally_tracker(
    min_correction_pct: float | None = None, ftd_gain_minimum: float | None = None
) -> ModuleType:
    """Return a rally_tracker module instance.

    With no override the shared default instance is returned (same one used by
    `load_ftd_modules`). With an override, a brand-new instance is created every call and
    only the overridden module globals (MIN_CORRECTION_PCT, FTD_GAIN_MINIMUM) differ.
    """
    if min_correction_pct is None and ftd_gain_minimum is None:
        return load_ftd_modules().rally_tracker
    pct = gain = None
    if min_correction_pct is not None:
        pct = _validate(min_correction_pct, "min_correction_pct")
    if ftd_gain_minimum is not None:
        gain = _validate(ftd_gain_minimum, "ftd_gain_minimum")
    _check_env()
    module = _exec_module(FTD_DIR / "rally_tracker.py", _ftd_deps())
    if pct is not None:
        module.MIN_CORRECTION_PCT = pct
    if gain is not None:
        module.FTD_GAIN_MINIMUM = gain
    return module


@cache
def load_ftd_modules() -> SimpleNamespace:
    _check_env()
    deps = dict(_ftd_deps())
    for name in ("rally_tracker", "post_ftd_monitor"):
        deps[name] = _exec_module(FTD_DIR / f"{name}.py", deps)
    return SimpleNamespace(
        rally_tracker=deps["rally_tracker"],
        post_ftd_monitor=deps["post_ftd_monitor"],
        ftd_lifecycle=deps["ftd_lifecycle"],
        price_bars=deps["_price_bars"],
        market_calendar=deps["_market_calendar"],
    )


@cache
def load_dd_modules() -> SimpleNamespace:
    deps = {"_market_calendar": market_calendar()}
    for name in DD_ORDER:
        deps[name] = _exec_module(DD_DIR / f"{name}.py", deps)
    monitor = deps["ibd_monitor"]
    return SimpleNamespace(
        models=deps["models"],
        tracker=deps["distribution_day_tracker"],
        history_utils=deps["history_utils"],
        risk_classifier=deps["risk_classifier"],
        math_utils=deps["math_utils"],
        data_loader=deps["data_loader"],
        monitor=monitor,
        config=monitor.load_config(None),
    )
