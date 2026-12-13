"""market_data: metric maths on synthetic series, fallback paths, cache. No network:
yf.download is replaced in every test."""

import asyncio
import json
import math
import time
from datetime import date

import numpy as np
import pandas as pd
import pytest

from app.services import market_data as md

LAST = pd.Timestamp("2026-12-01")


def bdays(start: str, end: pd.Timestamp = LAST) -> pd.DatetimeIndex:
    return pd.bdate_range(start, end)


def frame(series: dict[str, pd.Series]) -> pd.DataFrame:
    """What yf.download returns: columns MultiIndex (Price, Ticker)."""
    parts = {}
    for t, s in series.items():
        parts[t] = pd.DataFrame({"Close": s, "Open": s, "Volume": 1})
    df = pd.concat(parts.values(), axis=1, keys=parts.keys(), names=["Ticker", "Price"])
    df.columns = df.columns.swaplevel(0, 1)
    return df.sort_index(level=0, axis=1)


def old_fund(seed: int = 0) -> pd.Series:
    idx = bdays("2023-11-28")
    rng = np.random.default_rng(seed)
    return pd.Series(100 * np.exp(np.cumsum(rng.normal(0.0004, 0.01, len(idx)))), index=idx)


@pytest.fixture(autouse=True)
def clean():
    md.reset()
    yield
    md.reset()


@pytest.fixture
def download(monkeypatch):
    """Replace yf.download; record calls. Set .result or .exc or .delay."""

    class Fake:
        calls: list = []
        result: pd.DataFrame | None = None
        exc: Exception | None = None
        delay = 0.0

        def __call__(self, tickers, **kw):
            self.calls.append((sorted(tickers), kw))
            if self.delay:
                time.sleep(self.delay)
            if self.exc:
                raise self.exc
            return self.result

    fake = Fake()
    fake.calls = []
    monkeypatch.setattr(md.yf, "download", fake)
    return fake


def run(tickers):
    return asyncio.run(md.get_metrics(tickers))


# ---------- maths ----------


def _build_py_metrics(series):
    """build.py's metrics(), verbatim, as the parity reference."""
    s = series.dropna()
    if len(s) < 30:
        return None
    last = float(s.iloc[-1])
    out = {"last_close": round(last, 4),
           "last_close_date": s.index[-1].strftime("%Y-%m-%d")}

    def ret_over(days):
        cutoff = s.index[-1] - pd.Timedelta(days=days)
        w = s[s.index >= cutoff]
        if len(w) < 20:
            return None
        yrs = days / 365.25
        total = float(w.iloc[-1] / w.iloc[0])
        return round((total ** (1 / yrs) - 1) * 100, 2) if yrs > 1 else round((total - 1) * 100, 2)

    out["return_1y_pct"] = ret_over(365)
    out["return_3y_annualised_pct"] = ret_over(365 * 3) if len(s) > 600 else None

    rets = s.pct_change().dropna()
    out["volatility_1y_pct"] = (
        round(float(rets.tail(252).std() * math.sqrt(252) * 100), 2)
        if len(rets) >= 60 else None
    )
    dd = s / s.cummax() - 1
    out["max_drawdown_3y_pct"] = round(float(dd.min() * 100), 2)
    return out


@pytest.mark.parametrize("seed", range(5))
def test_matches_build_py_for_funds_with_3y_history(seed):
    s = old_fund(seed)
    assert md.metrics(s, date(2010, 1, 1)) == _build_py_metrics(s)


def test_known_drawdown():
    idx = bdays("2023-11-01")
    n = len(idx)
    # 100 -> 200, down to 150 (-25%), back up to 180, then an 10% dip from 180 to 162.
    a, b, c = n // 4, n // 2, 3 * n // 4
    vals = np.concatenate([
        np.linspace(100, 200, a), np.linspace(200, 150, b - a),
        np.linspace(150, 180, c - b), np.linspace(180, 162, n - c),
    ])
    m = md.metrics(pd.Series(vals, index=idx))
    assert m["max_drawdown_3y_pct"] == -25.0
    assert m["last_close"] == 162.0


def test_known_volatility():
    idx = bdays("2023-11-01")
    r = 0.01
    rets = np.where(np.arange(len(idx)) % 2 == 0, r, -r)
    s = pd.Series(100 * np.cumprod(1 + rets), index=idx)
    # Last 252 returns alternate ±1%, mean 0: sample std = r·sqrt(252/251).
    expected = r * math.sqrt(252 / 251) * math.sqrt(252) * 100
    assert md.metrics(s)["volatility_1y_pct"] == round(expected, 2)


def test_known_returns():
    # Constant growth of 10%/yr on calendar time, so any window's return is exact.
    idx = bdays("2023-11-01")
    days = (idx - idx[-1]).days.to_numpy()
    s = pd.Series(100 * 1.10 ** (days / 365), index=idx)
    m = md.metrics(s, date(2000, 1, 1))
    first_1y = idx[idx >= LAST - pd.Timedelta(days=365)][0]
    assert m["return_1y_pct"] == round((1.10 ** ((LAST - first_1y).days / 365) - 1) * 100, 2)
    assert m["return_1y_pct"] == pytest.approx(10.0, abs=0.01)
    first_3y = idx[idx >= LAST - pd.Timedelta(days=1095)][0]
    total = 1.10 ** ((LAST - first_3y).days / 365)
    assert m["return_3y_annualised_pct"] == round((total ** (365.25 / 1095) - 1) * 100, 2)


def test_short_series_gives_nothing():
    assert md.metrics(pd.Series([1.0] * 29, index=bdays("2026-10-01")[:29])) is None


# ---------- young funds ----------


def test_young_fund_live_3y_is_null_by_inception(download):
    # IBIT launched 2024-01-05; 700+ closes would have passed build.py's >600 test.
    s = old_fund()[old_fund().index >= "2024-01-11"]
    assert len(s) > 600
    download.result = frame({"IBIT": s})
    m = run(["IBIT"]).by_ticker["IBIT"]
    assert m.source == "live"
    assert m.return_3y_annualised_pct is None
    assert m.return_1y_pct is not None
    assert m.notes == ["history_under_3y"]


def test_live_3y_is_null_when_history_starts_late_even_without_inception():
    s = old_fund()[old_fund().index >= "2024-03-01"]
    assert md.metrics(s, None)["return_3y_annualised_pct"] is None
    assert md.metrics(old_fund(), None)["return_3y_annualised_pct"] is not None


@pytest.mark.parametrize("ticker", ["IBIT", "FBTC", "ARKB", "BITB", "SPWO", "SPTE", "ETHA"])
def test_young_fund_snapshot_3y_is_null(ticker):
    m = md.from_snapshot(ticker, "timeout")
    assert m.source == "snapshot"
    assert m.return_3y_annualised_pct is None
    assert m.notes == ["history_under_3y"]
    assert m.last_close is not None and m.max_drawdown_3y_pct is not None


def test_old_fund_snapshot_keeps_3y():
    raw = {p["ticker"]: p for p in json.loads(md.SNAPSHOT_PATH.read_text())["prices"]}
    m = md.from_snapshot("VTI", "timeout")
    assert m.return_3y_annualised_pct == raw["VTI"]["return_3y_annualised_pct"]
    assert m.notes == []


# ---------- fallback ----------


def test_all_live(download):
    download.result = frame({"VTI": old_fund(1), "BND": old_fund(2)})
    data = run(["VTI", "BND"])
    assert data.source == "live"
    assert {m.source for m in data.by_ticker.values()} == {"live"}
    assert data.by_ticker["VTI"].fetched_at is not None
    assert len(download.calls) == 1  # one batched call
    assert download.calls[0][0] == ["BND", "VTI"]
    assert download.calls[0][1]["period"] == "3y"
    assert md.last_source() == "live"


def test_timeout_falls_back_to_snapshot(download, monkeypatch):
    monkeypatch.setattr(md, "MARKET_DATA_TIMEOUT", 0.05)
    download.delay = 0.5
    download.result = frame({"VTI": old_fund()})
    started = time.monotonic()
    data = run(["VTI", "BND"])
    assert time.monotonic() - started < 0.4  # didn't wait for the provider
    assert data.source == "snapshot"
    assert {(m.source, m.reason) for m in data.by_ticker.values()} == {("snapshot", "timeout")}
    assert data.snapshot_as_of == "2026-09-16"


def test_exception_falls_back_to_snapshot(download):
    download.exc = RuntimeError("Yahoo said no")
    data = run(["VTI"])
    assert data.source == "snapshot"
    assert data.by_ticker["VTI"].reason == "error"
    assert data.by_ticker["VTI"].last_close == 372.84
    assert md.last_source() == "snapshot"
    assert md.last_times()["last_live_at"] is None
    assert md.last_times()["last_fallback_at"]


def test_last_live_and_fallback_times_for_the_admin_page(download):
    assert md.last_times() == {"last_live_at": None, "last_fallback_at": None}
    download.result = frame({"VTI": old_fund()})
    run(["VTI"])
    assert md.last_times()["last_live_at"] and md.last_times()["last_fallback_at"] is None
    download.exc = RuntimeError("down")
    run(["BND"])
    assert md.last_times()["last_fallback_at"]


def test_cooldown_after_failure_skips_provider(download):
    download.exc = RuntimeError("down")
    run(["VTI"])
    download.exc = None
    download.result = frame({"VTI": old_fund()})
    data = run(["VTI"])
    assert len(download.calls) == 1
    assert data.by_ticker["VTI"].reason == "provider_cooldown"


def test_partial_success_is_mixed(download):
    nan_series = old_fund(3).copy()
    nan_series[:] = np.nan
    download.result = frame({
        "VTI": old_fund(1),
        "BND": nan_series,  # yfinance's shape for a failed ticker
        "GLD": old_fund(2).tail(10),  # too short
    })  # SGOV missing from the frame entirely
    data = run(["VTI", "BND", "GLD", "SGOV"])
    assert data.source == "mixed"
    got = {t: (m.source, m.reason) for t, m in data.by_ticker.items()}
    assert got == {
        "VTI": ("live", None),
        "BND": ("snapshot", "no_data"),
        "GLD": ("snapshot", "too_short"),
        "SGOV": ("snapshot", "no_data"),
    }
    assert list(data.by_ticker) == ["VTI", "BND", "GLD", "SGOV"]
    # Yahoo answered, so no cooldown, but customers didn't get live figures for all.
    assert md.last_source() == "mixed"
    assert md.last_times()["last_live_at"] and md.last_times()["last_fallback_at"]
    assert md._cooldown_until == 0.0


def test_unknown_ticker_is_null_with_reason(download):
    download.result = frame({"VTI": old_fund()})
    data = run(["VTI", "NOPE"])
    nope = data.by_ticker["NOPE"]
    assert nope.source == "unavailable"
    assert nope.reason == "no_data;not_in_snapshot"
    assert nope.last_close is None
    assert data.source == "live"


def test_empty_download_result(download):
    download.result = pd.DataFrame()
    data = run(["VTI", "BND"])
    assert data.source == "snapshot"
    assert {(m.source, m.reason) for m in data.by_ticker.values()} == {("snapshot", "no_data")}
    # Counts as a provider failure, like an exception.
    assert md.last_source() == "snapshot"
    assert md.last_times()["last_live_at"] is None
    assert md.last_times()["last_fallback_at"]
    download.result = frame({"VTI": old_fund()})
    assert run(["VTI"]).by_ticker["VTI"].reason == "provider_cooldown"
    assert len(download.calls) == 1


def test_unknown_ticker_counts_as_not_live(download):
    download.result = frame({"VTI": old_fund()})
    run(["VTI", "NOPE"])
    assert md.last_source() == "mixed"


# ---------- cache ----------


def test_cache_hit_avoids_second_call(download):
    download.result = frame({"VTI": old_fund(1), "BND": old_fund(2)})
    first = run(["VTI", "BND"])
    download.result = frame({"GLD": old_fund(3)})
    second = run(["BND", "VTI", "GLD"])
    assert len(download.calls) == 2
    assert download.calls[1][0] == ["GLD"]  # only the uncached ticker
    assert second.by_ticker["VTI"] == first.by_ticker["VTI"]
    assert second.source == "live"


def test_cache_expires(download, monkeypatch):
    monkeypatch.setattr(md, "MARKET_DATA_TTL", 0.0)
    download.result = frame({"VTI": old_fund()})
    run(["VTI"])
    run(["VTI"])
    assert len(download.calls) == 2


def test_fallbacks_are_not_cached(download):
    download.result = frame({"BND": old_fund()})
    run(["VTI", "BND"])  # VTI: no_data in a non-empty answer, so no cooldown
    download.result = frame({"VTI": old_fund()})
    assert run(["VTI"]).by_ticker["VTI"].source == "live"


# ---------- record ----------


def test_record_is_json_serialisable(download):
    download.result = frame({"VTI": old_fund()})
    data = run(["VTI", "IBIT", "NOPE"])
    record = json.loads(json.dumps(data.to_record(), allow_nan=False))
    assert set(record) == {"source", "fetched_at", "snapshot_as_of", "by_ticker"}
    assert record["by_ticker"]["VTI"]["source"] == "live"
    assert record["by_ticker"]["IBIT"]["source"] == "snapshot"
    assert record["by_ticker"]["NOPE"]["source"] == "unavailable"
    assert isinstance(record["by_ticker"]["VTI"]["last_close"], float)


def test_snapshot_metrics_returns_all_or_subset_with_young_fund_rule(download):
    all_metrics = md.snapshot_metrics()
    assert len(all_metrics) == 232
    assert download.calls == []
    assert all_metrics["IVV"].source == "snapshot"
    assert all_metrics["IVV"].reason == "snapshot_default"
    assert all_metrics["IVV"].max_drawdown_3y_pct == -18.75
    assert all_metrics["IBIT"].return_3y_annualised_pct is None
    assert "history_under_3y" in all_metrics["IBIT"].notes

    sub = md.snapshot_metrics(["IVV", "SGOV", "NOPE"])
    assert list(sub) == ["IVV", "SGOV"]
