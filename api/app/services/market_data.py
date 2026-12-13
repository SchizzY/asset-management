"""Market data for the instruments in a recommendation: live from yfinance, with
snapshot.json as the per-ticker fallback.

Entry point: ``await get_metrics(tickers) -> MarketData``. It never raises; anything
that goes wrong shows up as a per-ticker ``source`` and ``reason``.

Metric definitions (``metrics()``, shared by live and snapshot so the numbers mean
the same thing; they copy build.py, which produced snapshot.json):

- ``last_close`` / ``last_close_date``: last daily close, adjusted for splits and
  dividends (``auto_adjust=True``).
- ``return_1y_pct``: simple total return over the closes from (last date − 365 days)
  to the last date. Null if that window has fewer than 20 closes.
- ``return_3y_annualised_pct``: total return over (last date − 1095 days) to the
  last date, annualised as ``total ** (365.25/1095) − 1`` (build.py's exact
  exponent: it divides 1095 days by 365.25). Null unless the fund has three
  full years of history (see "Young funds" below).
- ``volatility_1y_pct``: sample standard deviation of the last 252 daily returns ×
  √252. Null if there are fewer than 60 daily returns.
- ``max_drawdown_3y_pct``: largest peak-to-trough fall of the closes in the
  ~3-year window fetched (or since inception, for a younger fund).
- Every figure is in percent, rounded to 2 dp; ``last_close`` to 4 dp.
- A series with fewer than 30 closes gives no metrics at all.

Young funds. build.py computed a 3y figure whenever a series had more than 600
closes, and annualised over a fixed 3 years. A fund launched 2.7 years ago passes
that test, so snapshot.json carries 3y figures for IBIT, FBTC, ARKB, BITB, SPWO and
SPTE (all launched 2023-11 or later) that really cover less than three years. Here
the 3y return is null if universe.json's ``inception_date`` is less than three
years before the last close, or if the history fetched starts more than a week
after the start of the 3-year window. The same rule is applied to snapshot values.
Those funds also get the note ``history_under_3y``: their ``max_drawdown_3y_pct``
covers only the time since launch (this is also why ETHA's snapshot entry, launched
2024-06, has a null 3y return beside a "3y" drawdown).

Brief Q6: external calls, and what happens when Yahoo is down. A submission makes
no market-data call; prices are fetched each time a result is opened.

- At most one ``yf.download`` call per result view, for the 3–8 tickers in the
  recommendation that aren't in the in-process cache (15 min TTL, per ticker).
  Inside that call yfinance makes one HTTP request per ticker (Yahoo's chart
  endpoint takes one symbol), in parallel, and the first call in a process may
  add yfinance's cookie setup. With a warm cache it's zero calls.
- The call runs in a worker thread with a hard ``MARKET_DATA_TIMEOUT`` (4 s) so it
  fits inside the API's 6 s request deadline and never blocks the event loop.
- If Yahoo errors, times out, or returns no or too little data for a ticker, that
  ticker's figures come from snapshot.json, marked ``source: "snapshot"`` with a
  reason. The overall ``source`` is ``live``, ``snapshot`` or ``mixed``.
- After a timeout, an exception or an empty answer, live fetching is skipped for
  ``MARKET_DATA_COOLDOWN`` (60 s): result views go straight to the snapshot instead
  of each waiting 4 s for a provider that's down.
- Only live results are cached; snapshot fallbacks are not, so recovery is picked
  up as soon as the cooldown ends.
"""

from __future__ import annotations

import asyncio
import json
import logging
import math
import os
import threading
import time
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta, timezone
from functools import cache
from pathlib import Path
from typing import Literal

import pandas as pd
import yfinance as yf

log = logging.getLogger(__name__)

REPO_ROOT = Path(__file__).resolve().parents[3]  # api/app/services/ -> repo root
SNAPSHOT_PATH = REPO_ROOT / "snapshot.json"
UNIVERSE_PATH = REPO_ROOT / "universe.json"

MARKET_DATA_TIMEOUT = float(os.environ.get("MARKET_DATA_TIMEOUT", 4))  # seconds
MARKET_DATA_TTL = float(os.environ.get("MARKET_DATA_TTL", 15 * 60))  # seconds
MARKET_DATA_COOLDOWN = float(os.environ.get("MARKET_DATA_COOLDOWN", 60))  # seconds

THREE_YEARS = timedelta(days=365 * 3)
# How late the fetched history may start, after the start of the 3-year window,
# and still count as covering it (weekends, holidays).
WINDOW_SLACK = timedelta(days=7)

Source = Literal["live", "snapshot", "unavailable"]
Overall = Literal["live", "snapshot", "mixed", "unavailable"]

METRIC_FIELDS = (
    "last_close",
    "last_close_date",
    "return_1y_pct",
    "return_3y_annualised_pct",
    "volatility_1y_pct",
    "max_drawdown_3y_pct",
)


@dataclass(frozen=True)
class TickerMetrics:
    source: Source
    last_close: float | None = None
    last_close_date: str | None = None  # YYYY-MM-DD
    return_1y_pct: float | None = None
    return_3y_annualised_pct: float | None = None
    volatility_1y_pct: float | None = None
    max_drawdown_3y_pct: float | None = None
    # Live: when it was fetched (ISO 8601 UTC). Snapshot: null (see snapshot_as_of).
    fetched_at: str | None = None
    # Why this isn't live: timeout | error | no_data | too_short | nan |
    # provider_cooldown, plus ";not_in_snapshot" when there's no fallback either.
    # Null for live data.
    reason: str | None = None
    notes: list[str] = field(default_factory=list)  # e.g. history_under_3y


@dataclass(frozen=True)
class MarketData:
    source: Overall
    fetched_at: str  # when this result was assembled (ISO 8601 UTC)
    snapshot_as_of: str | None  # None only if snapshot.json couldn't be read
    by_ticker: dict[str, TickerMetrics]

    def to_record(self) -> dict:
        """Plain JSON-serialisable dict for the immutable assessment record."""
        return {
            "source": self.source,
            "fetched_at": self.fetched_at,
            "snapshot_as_of": self.snapshot_as_of,
            "by_ticker": {t: asdict(m) for t, m in self.by_ticker.items()},
        }


# ---------- metric definitions (one place; see module docstring) ----------


def metrics(closes: pd.Series, inception: date | None = None) -> dict | None:
    """The five metrics for one daily close series, as build.py defines them, with
    the young-fund rule for the 3y return. None if the series is too short."""
    s = closes.dropna()
    if len(s) < 30:
        return None
    last_day = s.index[-1]

    def total_return(days: int) -> float | None:
        w = s[s.index >= last_day - pd.Timedelta(days=days)]
        return None if len(w) < 20 else float(w.iloc[-1] / w.iloc[0])

    r1 = total_return(365)
    r3 = None
    if covers_3y(last_day.date(), inception, s.index[0].date()):
        t3 = total_return(365 * 3)
        r3 = None if t3 is None else round((t3 ** (365.25 / (365 * 3)) - 1) * 100, 2)

    rets = s.pct_change().dropna()
    vol = rets.tail(252).std() * math.sqrt(252) * 100 if len(rets) >= 60 else None
    drawdown = (s / s.cummax() - 1).min() * 100

    return {
        "last_close": round(float(s.iloc[-1]), 4),
        "last_close_date": last_day.strftime("%Y-%m-%d"),
        "return_1y_pct": None if r1 is None else round((r1 - 1) * 100, 2),
        "return_3y_annualised_pct": r3,
        "volatility_1y_pct": None if vol is None else round(float(vol), 2),
        "max_drawdown_3y_pct": round(float(drawdown), 2),
    }


def covers_3y(last_day: date, inception: date | None, history_start: date | None) -> bool:
    """Whether a fund has three full years of history up to last_day."""
    window_start = last_day - THREE_YEARS
    if inception is not None and inception > window_start:
        return False
    if history_start is not None and history_start > window_start + WINDOW_SLACK:
        return False
    return True


def _finite(m: dict) -> bool:
    return all(
        not (isinstance(v, float) and not math.isfinite(v)) for v in m.values()
    )


# ---------- source data ----------


@cache
def _snapshot() -> tuple[str | None, dict[str, dict]]:
    try:
        data = json.loads(SNAPSHOT_PATH.read_text())
        return data["as_of"], {p["ticker"]: p for p in data["prices"]}
    except Exception:
        log.exception("snapshot.json could not be read")
        return None, {}


@cache
def _inceptions() -> dict[str, date | None]:
    try:
        data = json.loads(UNIVERSE_PATH.read_text())
        return {
            i["ticker"]: date.fromisoformat(i["inception_date"]) if i.get("inception_date") else None
            for i in data["instruments"]
        }
    except Exception:
        log.exception("universe.json could not be read; young-fund rule uses history only")
        return {}


def from_snapshot(ticker: str, reason: str) -> TickerMetrics:
    """snapshot.json's figures for one ticker, with the young-fund rule applied."""
    _, prices = _snapshot()
    row = prices.get(ticker)
    if row is None:
        return TickerMetrics(source="unavailable", reason=f"{reason};not_in_snapshot")
    m = {k: row.get(k) for k in METRIC_FIELDS}
    notes = []
    last_day = date.fromisoformat(m["last_close_date"]) if m["last_close_date"] else None
    if last_day is None or not covers_3y(last_day, _inceptions().get(ticker), None):
        m["return_3y_annualised_pct"] = None
        notes.append("history_under_3y")
    return TickerMetrics(source="snapshot", reason=reason, notes=notes, **m)


def snapshot_metrics(tickers: Iterable[str] | None = None) -> dict[str, TickerMetrics]:
    """Last-known-good metrics from snapshot.json (used when no live MarketData was passed)."""
    _, prices = _snapshot()
    requested_tickers = prices.keys() if tickers is None else tickers
    return {
        ticker: from_snapshot(ticker, "snapshot_default")
        for ticker in requested_tickers
        if ticker in prices
    }


# ---------- live fetch ----------

# Dedicated pool so a hung Yahoo call can't starve asyncio's default executor.
# yfinance's own per-request timeout frees the thread eventually.
_EXECUTOR = ThreadPoolExecutor(max_workers=8, thread_name_prefix="yfinance")
_cache: dict[str, tuple[float, TickerMetrics]] = {}
_cache_lock = threading.Lock()
_cooldown_until = 0.0
LastSource = Literal["live", "mixed", "snapshot", "unknown"]
# What customers got on the last attempt to reach Yahoo, for /health: "live" if every
# ticker asked for got live figures, "mixed" if only some did, "snapshot" if none did
# (failure, empty answer or cooldown), "unknown" before any attempt. Cache hits don't
# change it.
_last_source: LastSource = "unknown"
# When Yahoo last gave live figures for at least one ticker, and when at least one
# ticker last fell back to the snapshot (ISO times, for the admin page; None since
# the API started).
_last_live_at: str | None = None
_last_fallback_at: str | None = None


def last_source() -> LastSource:
    """Where figures came from on the last attempt to reach Yahoo. Never calls it."""
    return _last_source


def last_times() -> dict[str, str | None]:
    """When Yahoo last answered and when we last fell back, since the API started."""
    return {"last_live_at": _last_live_at, "last_fallback_at": _last_fallback_at}


def _download(tickers: list[str]) -> pd.DataFrame:
    """One batched yfinance call. Returns daily closes, one column per ticker."""
    df = yf.download(
        tickers,
        period="3y",
        interval="1d",
        auto_adjust=True,
        progress=False,
        threads=True,
        timeout=MARKET_DATA_TIMEOUT,
    )
    if df is None or df.empty:
        return pd.DataFrame()
    return df["Close"]


def _live(ticker: str, closes: pd.DataFrame, fetched_at: str) -> TickerMetrics | str:
    """Live metrics for one ticker, or the reason to fall back."""
    if ticker not in closes.columns or closes[ticker].dropna().empty:
        return "no_data"
    series = closes[ticker].dropna()
    inception = _inceptions().get(ticker)
    m = metrics(series, inception)
    if m is None:
        return "too_short"
    if not _finite(m):
        return "nan"
    notes = []
    if not covers_3y(series.index[-1].date(), inception, series.index[0].date()):
        notes.append("history_under_3y")
    return TickerMetrics(source="live", fetched_at=fetched_at, notes=notes, **m)


async def _fetch(tickers: list[str]) -> tuple[pd.DataFrame | None, str | None]:
    """(closes, None) if Yahoo answered with data; (None, reason) on timeout,
    exception, empty answer or cooldown. A failure starts the cooldown."""
    global _cooldown_until
    if time.monotonic() < _cooldown_until:
        return None, "provider_cooldown"
    loop = asyncio.get_running_loop()
    try:
        closes = await asyncio.wait_for(
            loop.run_in_executor(_EXECUTOR, _download, tickers), MARKET_DATA_TIMEOUT
        )
        if not closes.empty:
            return closes, None
        log.warning("yfinance returned no data for %s", tickers)
        reason = "no_data"
    except TimeoutError:
        reason = "timeout"
    except Exception:
        log.exception("yfinance download failed for %s", tickers)
        reason = "error"
    _cooldown_until = time.monotonic() + MARKET_DATA_COOLDOWN
    return None, reason


def _record_attempt(live: int, asked: int) -> None:
    """Remember, for /health and the admin page, how many of the tickers asked for
    on this attempt got live figures."""
    global _last_source, _last_live_at, _last_fallback_at
    now = _now()
    if live:
        _last_live_at = now
    if live < asked:
        _last_fallback_at = now
    _last_source = "live" if live == asked else "mixed" if live else "snapshot"


def _overall(by_ticker: dict[str, TickerMetrics]) -> Overall:
    sources = {m.source for m in by_ticker.values()} - {"unavailable"}
    if not sources:
        return "unavailable"
    return sources.pop() if len(sources) == 1 else "mixed"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


async def get_metrics(tickers: list[str]) -> MarketData:
    """Metrics for each ticker: live where possible, snapshot.json otherwise.

    Never raises. One yf.download call at most, for the tickers not in the cache,
    bounded by MARKET_DATA_TIMEOUT. Duplicate tickers are collapsed; order kept.
    """
    wanted = list(dict.fromkeys(t.strip().upper() for t in tickers if t and t.strip()))
    by_ticker: dict[str, TickerMetrics] = {}

    now = time.monotonic()
    with _cache_lock:
        for t in wanted:
            hit = _cache.get(t)
            if hit and hit[0] > now:
                by_ticker[t] = hit[1]
    missing = [t for t in wanted if t not in by_ticker]

    if missing:
        fetched_at = _now()
        closes, failure = await _fetch(missing)
        for t in missing:
            try:
                result = failure or _live(t, closes, fetched_at)
            except Exception:
                log.exception("market data for %s could not be derived", t)
                result = "error"
            if isinstance(result, TickerMetrics):
                by_ticker[t] = result
                with _cache_lock:
                    _cache[t] = (time.monotonic() + MARKET_DATA_TTL, result)
            else:
                by_ticker[t] = from_snapshot(t, result)
        _record_attempt(sum(by_ticker[t].source == "live" for t in missing), len(missing))

    snapshot_as_of, _ = _snapshot()
    ordered = {t: by_ticker[t] for t in wanted}
    return MarketData(
        source=_overall(ordered),
        fetched_at=_now(),
        snapshot_as_of=snapshot_as_of,
        by_ticker=ordered,
    )


def reset() -> None:
    """Clear the cache, the provider cooldown and the last source (tests)."""
    global _cooldown_until, _last_source, _last_live_at, _last_fallback_at
    with _cache_lock:
        _cache.clear()
    _cooldown_until = 0.0
    _last_source = "unknown"
    _last_live_at = _last_fallback_at = None
