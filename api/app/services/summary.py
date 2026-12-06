"""The "In plain words" summary on the results page: an AI model rewords the result.

The model only ever sees facts our own code already worked out (profile, scores,
the answer that set the limit, the mix, the funds and their figures). It does not
see the customer's free-text notes, and it cannot change anything: the profile and
the portfolio are fixed before it runs.

Its answer is checked before anyone sees it (see `check`): every number must be one
of the facts, every fund ticker must be one we chose, and it must not tell anyone to
buy, sell or expect a return. If the model is unavailable or the answer fails the
check, there is simply no summary; the page already says everything in fixed copy.

A summary that passes is stored once (assessment_summaries, insert-only) with the
model, PROMPT_VERSION and the exact facts it was given, so the page shows the same
words months later and it is clear what produced them.
"""

from __future__ import annotations

import json
import logging
import os
import re
import time
from datetime import UTC, datetime
from typing import Any

import httpx

from app.schemas import AssessmentResult

log = logging.getLogger("asset-management.summary")

PROMPT_VERSION = "summary_v2"
OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"
MODEL = os.environ.get("OPENROUTER_MODEL", "anthropic/claude-haiku-5.5")
TIMEOUT_S = float(os.environ.get("SUMMARY_TIMEOUT", 25))
COOLDOWN_S = 60  # after a failure, don't call again for this long
MAX_CHARS = 900

PROFILE_LABEL = {
    "conservative": "Conservative",
    "moderately_conservative": "Moderately conservative",
    "balanced": "Balanced",
    "growth": "Growth",
    "aggressive": "Aggressive",
}
ASSET_CLASS = {
    "us_equity": "shares",
    "intl_developed_equity": "shares",
    "em_equity": "shares",
    "global_equity": "shares",
    "aggregate_bonds": "bonds",
    "inflation_linked": "bonds",
    "sukuk": "bonds",
    "cash": "cash",
    "gold": "gold",
    "crypto": "bitcoin",
}

SYSTEM_PROMPT = """\
You are a seasoned portfolio manager with decades of experience explaining \
portfolios to private clients, many of them new to investing and a little anxious \
about their money. You read a portfolio the way a professional does: what drives \
its ups and downs, how concentrated it is, what its bad stretches have looked like, \
what it costs, and whether the client's situation (currency, exclusions, timing) \
changes the picture. Then you explain it simply, without jargon, as you would \
across a desk.

You are given FACTS as JSON. They were calculated by fixed rules and are final: \
you explain the result, you do not change or second-guess it.

Write one paragraph of exactly 3 sentences, under 100 words, in the second person, \
in a calm, steady tone that informs without alarming:
1. What the mix leans towards, and the single biggest driver of its ups and downs.
2. What a bad stretch has looked like, using the worst-fall figures.
3. The one thing you would most want this client to notice: the answer that \
limited their profile, a large single holding, currency risk, or the average fee.

Rules:
- Use only numbers that appear in FACTS, written the same way (you may round to a \
whole number, or drop a minus sign when you say "fell"). No dates, no other \
numbers, no sums or averages of your own, and don't compare two figures.
- Mention a fund only by a ticker that appears in FACTS.
- Past figures are history, not a forecast. Never predict returns or say where \
markets are heading, and never comment on news or the economy: you have no \
information about them.
- Do not tell the client to buy, sell, switch or invest anything.
- Plain sentences only: no headings, lists, quotes or markdown.\
"""


# ---------- facts ----------


def facts(result: AssessmentResult) -> dict[str, Any]:
    """Everything the model may use, from the stored result and the figures shown."""
    p = result.portfolio
    mix: dict[str, float] = {}
    for line in p.lines:
        cls = "cash" if line.ticker is None else ASSET_CLASS.get(line.filled_from, "cash")
        mix[cls] = round(mix.get(cls, 0) + line.weight, 2)
    funds = []
    for line in p.lines:
        if line.ticker is None:
            continue
        m = result.market_data.by_ticker.get(line.ticker)
        funds.append({
            "ticker": line.ticker,
            "name": line.name,
            "asset_class": ASSET_CLASS.get(line.filled_from, "cash"),
            "weight_pct": line.weight,
            "return_last_year_pct": m.return_1y_pct if m else None,
            "return_per_year_over_3y_pct": m.return_3y_annualised_pct if m else None,
            "fee_per_year_pct": line.expense_ratio_pct,
            "worst_fall_3y_pct": m.max_drawdown_3y_pct if m else None,
            "typical_yearly_swing_pct": m.volatility_1y_pct if m else None,
        })
    situations = []
    if p.targets_variant == "capital_preservation":
        situations.append("Mostly cash because the money is needed soon or no loss is acceptable.")
    if p.fx_note == "fx_unhedged":
        situations.append(f"Funds are priced in US dollars, not {p.base_currency}, so exchange rates add risk.")
    if p.crypto_moved_by:
        situations.append("No bitcoin, because of the customer's exclusions.")
    if any(line.ticker is None for line in p.lines):
        situations.append("Part of the money is held as plain cash because no suitable fund was available.")
    fees = [(ln.weight, ln.expense_ratio_pct) for ln in p.lines if ln.expense_ratio_pct is not None]
    return {
        "profile": PROFILE_LABEL.get(result.profile, result.profile),
        "average_fee_per_year_pct": round(sum(w * f for w, f in fees) / 100, 2) if fees else None,
        "profiles_from_safest": list(PROFILE_LABEL.values()),
        "answer_that_limited_the_profile": result.binding_limit.reason if result.binding_limit else None,
        "currency": p.base_currency,
        "mix_pct": mix,
        "funds": funds,
        "situations": situations,
    }


# ---------- the check ----------

_NUMBER = re.compile(r"(?<![\w.])[-−+]?\d[\d,]*(?:\.\d+)?")
_TICKERISH = re.compile(r"\b[A-Z]{2,5}\b")
_ALLOWED_CAPS = {"US", "USD", "AED", "EUR", "GBP", "ETF", "ESG", "AI", "UK", "EU", "UAE"}
_ADVICE = re.compile(
    r"\b(?:you should|we recommend|i recommend|consider (?:buying|selling|switching)|"
    r"(?:should|must|need to|ought to) (?:buy|sell|switch|move|invest)|"
    r"(?:buy|sell) (?:now|more|it|this|these|them)|guarantee[ds]?|"
    r"will (?:rise|grow|gain|earn|return|double|outperform|recover))\b",
    re.IGNORECASE,
)


def _numbers_in(value: Any) -> set[float]:
    found: set[float] = set()
    if isinstance(value, bool) or value is None:
        return found
    if isinstance(value, (int, float)):
        found.add(abs(float(value)))
    elif isinstance(value, str):
        for n in _NUMBER.findall(value):
            found.add(abs(float(n.replace(",", "").replace("−", "-"))))
    elif isinstance(value, dict):
        for v in value.values():
            found |= _numbers_in(v)
    elif isinstance(value, list):
        for v in value:
            found |= _numbers_in(v)
    return found


def check(text: str, given: dict[str, Any]) -> str | None:
    """None if the summary is safe to show; otherwise why it isn't."""
    if not text.strip():
        return "empty"
    if len(text) > MAX_CHARS:
        return "too long"
    if _ADVICE.search(text):
        return "advice wording"
    allowed = _numbers_in(given)
    for raw in _NUMBER.findall(text):
        n = abs(float(raw.replace(",", "").replace("−", "-")))
        if not any(abs(n - a) < 0.051 or n == round(a) for a in allowed):
            return f"number not in the facts: {raw}"
    tickers = {f["ticker"] for f in given["funds"]}
    for word in _TICKERISH.findall(text):
        if word not in tickers and word not in _ALLOWED_CAPS:
            return f"unknown ticker-like word: {word}"
    return None


# What /stats shows for a rejected summary: the kind of problem, never the text.
_REJECT_CATEGORIES = {
    "empty": "empty",
    "too long": "too_long",
    "advice wording": "advice_wording",
    "number not in the facts": "unknown_number",
    "unknown ticker-like word": "unknown_ticker",
}


def reject_category(problem: str) -> str:
    """check()'s answer reduced to a fixed code, e.g. "unknown_number"."""
    return _REJECT_CATEGORIES.get(problem.split(":")[0], "other")


# ---------- the model ----------

_failed_at: float | None = None
# For the admin page: when the model last answered or failed (ISO times), and the
# failure's kind (an exception class name, never its text). None since the API started.
_last_success_at: str | None = None
_last_failure: tuple[str, str] | None = None


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def last_outcomes() -> dict[str, str | None]:
    return {
        "last_success_at": _last_success_at,
        "last_failure_at": _last_failure[0] if _last_failure else None,
        "last_failure_kind": _last_failure[1] if _last_failure else None,
    }


def status() -> str:
    """For /health: not_configured | cooling_down | ready. Never calls the model."""
    if not os.environ.get("OPENROUTER_API_KEY"):
        return "not_configured"
    if _cooling_down():
        return "cooling_down"
    return "ready"


def _cooling_down() -> bool:
    return _failed_at is not None and time.monotonic() - _failed_at < COOLDOWN_S


async def generate(given: dict[str, Any]) -> str | None:
    """The model's summary, or None if it's unavailable (never raises)."""
    global _failed_at, _last_success_at, _last_failure
    key = os.environ.get("OPENROUTER_API_KEY")
    if not key:
        return None
    if _cooling_down():
        return None
    body = {
        "model": MODEL,
        "max_tokens": 2000,
        "reasoning": {"effort": "medium"},
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": "FACTS:\n" + json.dumps(given, ensure_ascii=False, sort_keys=True)},
        ],
    }
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT_S) as client:
            res = await client.post(OPENROUTER_URL, json=body, headers={"Authorization": f"Bearer {key}"})
        res.raise_for_status()
        text = res.json()["choices"][0]["message"]["content"]
    except (httpx.HTTPError, KeyError, IndexError, TypeError, ValueError) as e:
        _failed_at = time.monotonic()
        _last_failure = (_now(), type(e).__name__)
        log.warning("summary model unavailable (%s)", type(e).__name__)
        return None
    _last_success_at = _now()
    return " ".join(str(text or "").split())  # one paragraph, no stray whitespace
