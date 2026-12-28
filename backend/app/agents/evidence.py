"""The evidence an analysis stands on, computed here and not by the model.

  price_stats    returns, averages, distance from the high, volatility
  apply_rules    the elimination rules, each VIOLATED, CLEAR or UNKNOWN
  completeness   how much of what the analysis needs was actually found

The model used to be asked about moving averages and three-year cash flow it
was never shown, to grade its own data, and was allowed to fill the gaps from
memory. It now receives these results and cannot overrule them.
"""
from __future__ import annotations

import re
from statistics import median_low
from typing import Any, Dict, List, Optional

import numpy as np

#: Below this share of the evidence, the stock is not analysed at all.
MIN_COMPLETENESS = 70

VIOLATED, CLEAR, UNKNOWN, NOT_APPLICABLE = "VIOLATED", "CLEAR", "UNKNOWN", "NOT_APPLICABLE"


def price_stats(closes: List[float]) -> Optional[Dict[str, float]]:
    """From daily closes, oldest first. A field without enough history is left
    out; under about ten months there is nothing worth saying."""
    c = np.asarray([x for x in closes if x and x > 0], dtype=float)
    if len(c) < 210:
        return None
    px = c[-1]

    def ret(n: int) -> Optional[float]:
        return round(float((px / c[-1 - n] - 1) * 100), 1) if len(c) > n else None

    year = c[-252:]
    out = {
        "price": round(float(px), 2),
        "return_1m_pct": ret(21), "return_3m_pct": ret(63), "return_6m_pct": ret(126),
        "return_12m_pct": ret(252),
        "return_12m_skip_last_month_pct":
            round(float((c[-22] / c[-253] - 1) * 100), 1) if len(c) >= 253 else None,
        "vs_ma50_pct": round(float((px / c[-50:].mean() - 1) * 100), 1),
        "vs_ma200_pct": round(float((px / c[-200:].mean() - 1) * 100), 1),
        "below_52w_high_pct": round(float((1 - px / year.max()) * 100), 1),
        "volatility_60d_pct": round(float(np.diff(np.log(c[-61:])).std() * np.sqrt(252) * 100), 1),
    }
    return {k: v for k, v in out.items() if v is not None}


#: Earnings up by more than this in a year are not assumed to be the new normal.
JUMP = 1.5


def lasting_share(data: Dict[str, Any]) -> Dict[str, float]:
    """How much of the latest year's earnings and free cash flow to value, 0-1.

    Memory chips at the top of their cycle look cheap: Micron stood at 10 times
    record earnings, and at a usual P/E that read as worth three times its
    price. After a jump, the average with the time before it is used."""
    f = data.get("company_facts") or {}
    out = {"earnings": 1.0, "fcf": 1.0}
    q = [x.get("net_income") for x in f.get("quarters") or []][-8:]
    if len(q) == 8 and None not in q:
        now, before = sum(q[4:]), sum(q[:4])
        if now > 0 and now > JUMP * before:
            out["earnings"] = round(max((now + before) / 2 / now, 0.0), 3)
    years = [y["value"] for y in f.get("fcf_years") or []]
    now = f.get("fcf_ttm")
    if now and now > 0 and len(years) >= 3:
        before = sum(years) / len(years)
        if now > JUMP * before:
            out["fcf"] = round(max((now + before) / 2 / now, 0.0), 3)
    return out


def relative_strength(closes: List[float], spy: List[float], sector: List[float],
                      etf: Optional[str]) -> Dict[str, Any]:
    """The stock against the market and its sector, and the sector against the
    market. Measured, so that no model has to recall how a sector is doing."""
    def ret(x: List[float], n: int) -> Optional[float]:
        return (x[-1] / x[-1 - n] - 1) * 100 if len(x) > n and x[-1 - n] else None

    out: Dict[str, Any] = {"etf": etf}
    for label, n in (("3m", 63), ("12m", 252)):
        own, market, peers = ret(closes, n), ret(spy, n), ret(sector, n)
        for key, a, b in (("vs_market", own, market), ("vs_sector", own, peers), ("sector_vs_market", peers, market)):
            if a is not None and b is not None:
                out[f"{key}_{label}_pct"] = round(a - b, 1)
    return out


# ── what a decision may rest on ─────────────────────────────────────────────

#: A stop closer than half an ordinary month's move is reached by chance.
MIN_REWARD_TO_RISK = 2.0


#: Expected value has to beat the return the stock's risk calls for by this.
#: At average risk that is the +15% asked for before.
EXTRA_RETURN_PCT = 5.0
#: A stop closer than this share of a month's usual movement is hit by noise.
STOP_NOISE = 0.5


def required_return_pct(data: Dict[str, Any]) -> float:
    """What a stock of this risk should return in a year to be worth holding."""
    beta = data.get("beta")
    return round(4.5 + 5.5 * min(max(float(beta) if beta is not None else 1.0, 0.3), 3.0), 1)


def supported_value(data: Dict[str, Any], models: Optional[Dict[str, Any]],
                    profile: Optional[str]) -> Optional[Dict[str, Any]]:
    """The highest value the evidence itself supports, whatever a model hopes.

    A value purchase: the middle of the analysts' consensus, the cash-flow
    model and the sector's usual P/E. A momentum purchase is not bought for
    being cheap, so only the consensus speaks for it. None when nothing does.
    """
    price, models = float(data.get("price") or 0), models or {}
    found = {"analyst consensus": data.get("analyst_target_price")}
    if profile != "MOMENTUM":
        if not is_financial(data):
            found["cash-flow model"] = (models.get("dcf") or {}).get("intrinsic_value")
        compared = (models.get("comps") or {}).get("comparisons") or {}
        kind = "ffo" if "ffo" in compared else "pe"
        found["funds from operations" if kind == "ffo" else "sector P/E"] = (compared.get(kind) or {}).get("implied_price")
    found = {k: float(v) for k, v in found.items() if v and float(v) > 0}
    if price <= 0 or not found:
        return None
    # Of two, the lower.
    value = median_low(found.values())
    return {"value": round(value, 2), "upside_pct": round((value / price - 1) * 100, 1),
            "sources": {k: round(v, 2) for k, v in found.items()}}


_WORD = re.compile(r"[a-z0-9]+")


def check_catalyst(cat: Any, data: Dict[str, Any]) -> Dict[str, Any]:
    """The five points counted here, and only for an event that was supplied.
    `routine` marks an ordinary earnings date, which every company has."""
    cat = dict(cat) if isinstance(cat, dict) else {}
    points = sum(cat.get(k) is True for k in ("is_specific", "is_dated", "is_quantified", "is_verifiable", "not_priced_in"))
    quote = set(_WORD.findall(str(cat.get("evidence_quote") or "").lower()))
    headline = len(quote) >= 4 and any(
        len(quote & set(_WORD.findall(str(n.get("title") or "").lower()))) >= 0.7 * len(quote)
        for n in data.get("news_items") or [])
    text = f"{cat.get('primary_catalyst') or ''} {cat.get('evidence_quote') or ''}".lower()
    routine = not headline and bool((data.get("earnings_data") or {}).get("earnings_date")) and \
        any(w in text for w in ("earnings", "quarterly results", "guidance"))
    cat.update(in_evidence=headline or routine, routine=routine, catalyst_score=points if headline or routine else 0)
    return cat


#: Points each part of the committee's score may add or take away.
SCORE_PARTS = {"valuation": (-15, 15), "quality": (-10, 10), "catalyst": (0, 10), "agreement": (-10, 10), "red_flags": (-15, 0)}


def decision_score(parts: Any, data: Dict[str, Any], supported: Optional[Dict[str, Any]],
                   catalyst: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """The confidence, added up here from its parts. The model used to write
    the total itself, and it did not have to match. None if a part is missing."""
    if not isinstance(parts, dict):
        return None
    out: Dict[str, int] = {}
    for name, (low, high) in SCORE_PARTS.items():
        v = parts.get(name)
        if isinstance(v, bool) or not isinstance(v, (int, float)) or v != v:
            return None
        out[name] = int(round(min(max(v, low), high)))
    # No more for the price than its measured gap over the required return.
    gap = supported["upside_pct"] - required_return_pct(data) if supported else 0.0
    out["valuation"] = min(out["valuation"], int(round(min(max(gap, -15), 15))))
    if not catalyst.get("in_evidence"):
        out["catalyst"] = 0
    elif catalyst.get("routine"):
        out["catalyst"] = min(out["catalyst"], 3)
    out["data"] = -min(10, round((100 - (data.get("completeness") or {}).get("pct", 0)) / 3))
    return {"score": float(min(max(50 + sum(out.values()), 0), 100)), "parts": out}


def trade_problem(data: Dict[str, Any], target: Optional[float], stop: Optional[float]) -> Optional[str]:
    """Why these levels cannot be published, or None."""
    price = float(data.get("price") or 0)
    if price <= 0 or not target or not stop:
        return "No target or no stop loss was set"
    if target <= price:
        return f"The supported target ({target:.2f}) is not above the price ({price:.2f})"
    if stop >= price:
        return f"The stop loss ({stop:.2f}) is not below the price ({price:.2f})"
    vol = (data.get("price_stats") or {}).get("volatility_60d_pct")
    risk = (1 - stop / price) * 100
    if vol and risk < STOP_NOISE * vol / 12 ** 0.5:
        return f"The stop loss is {risk:.1f}% away, within the stock's ordinary monthly movement"
    ratio = (target - price) / (price - stop)
    if ratio < MIN_REWARD_TO_RISK - 0.005:
        return f"The reward is {ratio:.1f} times the risk, below the required {MIN_REWARD_TO_RISK:.0f}"
    return None


def out_of_reach(data: Dict[str, Any], models: Optional[Dict[str, Any]]) -> Optional[str]:
    """Why no committee could approve this stock today, or None.

    A model may lower the target and the expected value but never raise them
    above what the evidence supports. So where the evidence itself falls short
    the answer is known, and nobody has to be paid for it. On the hundred
    stocks picked on each of five days of 2026 that was the case for six in
    seven of them.
    """
    p = data.get("price_stats") or {}
    rising = min(p.get("vs_ma50_pct") or -1, p.get("vs_ma200_pct") or -1, p.get("return_12m_skip_last_month_pct") or -1) > 0
    found = [supported_value(data, models, "VALUE")] + ([supported_value(data, models, "MOMENTUM")] if rising else [])
    price = float(data.get("price") or 0)
    found = [round((s["value"] / price - 1) * 100, 1) for s in found if s]
    if not found:
        return "No independent source supports a value above the price"
    best, need = max(found), required_return_pct(data) + EXTRA_RETURN_PCT
    if best < need:
        return f"The most the evidence supports is {best:+.1f}% against the price, below the required {need:+.1f}%"
    # The reward must be twice the risk, and the stop outside the usual noise.
    swing = (MIN_REWARD_TO_RISK - 0.005) * STOP_NOISE * (p.get("volatility_60d_pct") or 0) / 12 ** 0.5
    if best + 0.05 < swing:  # best is rounded
        return f"The most the evidence supports is {best:+.1f}% against the price, too little for a stock that swings this much ({swing:+.1f}% needed)"
    return None


def settled(data: Dict[str, Any], models: Optional[Dict[str, Any]]) -> List[str]:
    """What rules a purchase out before anyone is paid; empty if nothing does."""
    broken = [f"{r['rule']} ({r['detail']})" for r in data.get("rules") or [] if r["status"] == VIOLATED]
    if broken:
        return broken
    why = out_of_reach(data, models)
    return [why] if why else []


def is_financial(data: Dict[str, Any]) -> bool:
    """Banks, insurers and property trusts: free cash flow and EBITDA do not
    describe them, so rules built on those do not apply."""
    if str((data.get("company_facts") or {}).get("sic") or "")[:2] in ("60", "61", "62", "63", "64", "65") \
            or str((data.get("company_facts") or {}).get("sic") or "") == "6798":
        return True
    text = f"{data.get('sector') or ''} {data.get('industry') or ''}".lower()
    return any(w in text for w in ("financ", "bank", "insur", "real estate", "reit", "capital markets"))


def is_utility(data: Dict[str, Any]) -> bool:
    """Regulated electricity, gas and water networks. They build with borrowed
    money and earn it back through set prices, so negative free cash flow and
    debt of five or six times EBITDA are how the business works. The rules
    removed nearly every one of them."""
    sic = str((data.get("company_facts") or {}).get("sic") or "")
    if sic:
        return sic in ("4911", "4924", "4931", "4932", "4941")
    return "utilit" in f"{data.get('sector') or ''} {data.get('industry') or ''}".lower()


def _money(v: float) -> str:
    a = abs(v)
    s = f"${a / 1e9:,.1f}B" if a >= 1e9 else f"${a / 1e6:,.0f}M"
    return f"-{s}" if v < 0 else s


def apply_rules(data: Dict[str, Any]) -> List[Dict[str, str]]:
    f = data.get("company_facts") or {}
    fin, network = is_financial(data), is_utility(data)
    why = "financial company" if fin else "regulated utility"
    out: List[Dict[str, str]] = []

    def add(rule: str, status: str, detail: str) -> None:
        out.append({"rule": rule, "status": status, "detail": detail})

    cap = data.get("market_cap")
    if not cap:
        add("Market cap below $500M", UNKNOWN, "not reported")
    else:
        add("Market cap below $500M", VIOLATED if cap < 5e8 else CLEAR, _money(cap))

    yoy = [q["revenue_yoy_pct"] for q in f.get("quarters") or []][-3:]
    text = ", ".join(f"{y:+.1f}%" for y in yoy if y is not None)
    if len(yoy) < 3 or any(y is None for y in yoy):
        add("Revenue down year on year 3 quarters running", UNKNOWN, text or "not reported")
    else:
        add("Revenue down year on year 3 quarters running",
            VIOLATED if all(y < 0 for y in yoy) else CLEAR, f"last three quarters {text}")

    years = f.get("fcf_years") or []
    if fin or network:
        add("Three-year average free cash flow negative", NOT_APPLICABLE, why)
    elif len(years) < 3:
        add("Three-year average free cash flow negative", UNKNOWN, f"{len(years)} of 3 years reported")
    else:
        avg = sum(y["value"] for y in years) / 3
        add("Three-year average free cash flow negative", VIOLATED if avg < 0 else CLEAR, f"average {_money(avg)}")

    div, fcf = f.get("dividends_ttm"), f.get("fcf_ttm")
    if fin or network:
        add("Dividends above free cash flow", NOT_APPLICABLE, why)
    elif div == 0 or (div is None and data.get("dividend_yield") == 0):
        add("Dividends above free cash flow", CLEAR, "no dividend")
    elif div is None or fcf is None:
        add("Dividends above free cash flow", UNKNOWN, "not reported")
    else:
        add("Dividends above free cash flow", VIOLATED if div > fcf else CLEAR,
            f"ordinary dividends {_money(div)}, free cash flow {_money(fcf)}")

    ratio, net_debt = f.get("net_debt_to_ebitda"), f.get("net_debt")
    name = "Net debt above 4.5x EBITDA"
    if fin or network:
        add(name, NOT_APPLICABLE, why + (f", at {ratio:.1f}x" if network and ratio is not None else ""))
    elif net_debt is not None and net_debt <= 0:
        add(name, CLEAR, "more cash than debt")
    elif ratio is None:
        add(name, UNKNOWN, "EBITDA is negative" if (f.get("ebitda_ttm") or 0) < 0 else "not reported")
    elif ratio > 4.5 and f.get("ebitda_partial"):
        add(name, UNKNOWN, f"at most {ratio:.1f}x: interest is not filed, so EBITDA is understated")
    else:
        add(name, VIOLATED if ratio > 4.5 else CLEAR, f"{ratio:.1f}x")

    rec = (data.get("analyst_recommendation") or "").lower().replace("_", " ")
    if not rec or rec == "none":
        add("Analyst consensus is to sell", UNKNOWN, "not reported")
    else:
        add("Analyst consensus is to sell",
            VIOLATED if rec in ("sell", "strong sell", "underperform", "reduce") else CLEAR, rec)
    return out


def completeness(data: Dict[str, Any]) -> Dict[str, Any]:
    """Share of the needed evidence that was found, and what is missing. The
    model graded this itself before, and none of 164 calls came out complete."""
    f = data.get("company_facts") or {}
    fin = is_financial(data)
    need = {
        "price history": bool(data.get("price_stats")),
        "market cap": bool(data.get("market_cap")),
        "sector": bool(data.get("sector")),
        "8 quarters of revenue": len(f.get("quarters") or []) >= 8,
        "revenue growth": any(q["revenue_yoy_pct"] is not None for q in (f.get("quarters") or [])[-1:]),
        "net income": f.get("net_income_ttm") is not None,
        "operating cash flow": f.get("operating_cash_ttm") is not None,
        "change in share count": f.get("share_count_change_pct") is not None,
        "P/E or a reported loss": bool(data.get("pe_ratio")) or (f.get("net_income_ttm") or 0) < 0,
        "price to book or sales": bool(data.get("price_to_book") or data.get("price_to_sales")),
        "earnings against estimates": bool((data.get("earnings_data") or {}).get("earnings_history")),
        "news": bool(data.get("news_items")),
    }
    if not fin:
        need["three years of free cash flow"] = len(f.get("fcf_years") or []) >= 3
        need["net debt and EBITDA"] = f.get("net_debt") is not None and f.get("ebitda_ttm") is not None
    missing = [k for k, ok in need.items() if not ok]
    return {"pct": round((len(need) - len(missing)) / len(need) * 100), "missing": missing}


# ── the text both models read ────────────────────────────────────────────────

def _v(x: Optional[float], suffix: str = "", sign: bool = False) -> str:
    return "NOT REPORTED" if x is None else f"{x:{'+' if sign else ''},.1f}{suffix}"


def evidence_block(data: Dict[str, Any]) -> str:
    p, f = data.get("price_stats") or {}, data.get("company_facts") or {}
    lines = ["=== PRICE BEHAVIOUR (computed from daily closes) ==="]
    if p:
        lines += [
            f"Return: 1 month {_v(p.get('return_1m_pct'), '%', True)} | 3 months {_v(p.get('return_3m_pct'), '%', True)}"
            f" | 6 months {_v(p.get('return_6m_pct'), '%', True)} | 12 months {_v(p.get('return_12m_pct'), '%', True)}",
            f"12 months excluding the last one: {_v(p.get('return_12m_skip_last_month_pct'), '%', True)}",
            f"Against the 50-day average {_v(p.get('vs_ma50_pct'), '%', True)}, the 200-day {_v(p.get('vs_ma200_pct'), '%', True)}",
            f"Below the 52-week high: {_v(p.get('below_52w_high_pct'), '%')} | Volatility (60 days, annualised): "
            f"{_v(p.get('volatility_60d_pct'), '%')}",
        ]
    else:
        lines.append("NOT REPORTED")
    r = data.get("relative_strength") or {}
    for key, name in (("vs_market", "Against the S&P 500"), ("vs_sector", f"Against its sector ({r.get('etf')})"),
                      ("sector_vs_market", "Its sector against the S&P 500")):
        if r.get(f"{key}_3m_pct") is not None:
            lines.append(f"{name}: 3 months {_v(r.get(f'{key}_3m_pct'), '%', True)} | 12 months {_v(r.get(f'{key}_12m_pct'), '%', True)}")

    lines += ["", "=== FINANCIAL STATEMENTS (company filings with the SEC) ==="]
    if f:
        m = lambda x: "NOT REPORTED" if x is None else _money(x)  # noqa: E731
        lines.append(f"Through the quarter ending {f['as_of']}. TTM = last four quarters.")
        lines += [f"  Quarter to {q['end']}: revenue {m(q['revenue'])} ({_v(q['revenue_yoy_pct'], '%', True)} year on year), "
                  f"net income {m(q['net_income'])}" for q in f.get("quarters") or []]
        lines += [
            f"TTM: revenue {m(f.get('revenue_ttm'))} | net income {m(f.get('net_income_ttm'))}"
            + ("" if is_financial(data) else
               f" | operating cash flow {m(f.get('operating_cash_ttm'))} | free cash flow {m(f.get('fcf_ttm'))} | "
               f"EBITDA before write-downs {m(f.get('ebitda_ttm'))}\nFree cash flow by fiscal year: "
               + (", ".join(f"{y['year_end'][:4]} {m(y['value'])}" for y in f.get("fcf_years") or []) or "NOT REPORTED")),
            *([f"Net income jumped in the last year. On average earnings of the two years the P/E is "
               f"{data['pe_ratio'] / keep:.1f}, not {data['pe_ratio']:.1f}."]
              if 0 < (keep := lasting_share(data)["earnings"]) < 1 and data.get("pe_ratio") else []),
            *([f"A property trust: judge its price by funds from operations ({data['market_cap'] / ffo:.1f} times), "
               "not by the P/E, which counts write-downs of buildings as losses."]
              if str(f.get("sic")) == "6798" and data.get("market_cap") and f.get("depreciation_ttm")
              and (ffo := (f.get("net_income_ttm") or 0) + f["depreciation_ttm"]) > 0 else []),
            f"Share count: {_v(f.get('share_count_change_pct'), '%', True)} in a year",
        ]
        # These say nothing about a bank, whose loans and deposits move through
        # its cash flow.
        if not is_financial(data):
            lines += [
                f"Net debt {m(f.get('net_debt'))} (debt {m(f.get('debt'))}, cash {m(f.get('cash'))}, short-term "
                f"investments {m(f.get('short_term_investments'))}) | Net debt / EBITDA {_v(f.get('net_debt_to_ebitda'), 'x')}",
                f"Gross profit / assets {_v(f.get('gross_profit_to_assets_pct'), '%')} | Accruals / assets "
                f"{_v(f.get('accruals_to_assets_pct'), '%', True)} (low or negative means earnings are backed by cash)",
            ]
    else:
        lines.append("NOT REPORTED")

    lines += ["", "=== ELIMINATION RULES (computed; final) ==="]
    lines += [f"  {r['status']}: {r['rule']} — {r['detail']}" for r in data.get("rules") or []]
    done = data.get("completeness") or {}
    lines.append(f"Evidence found: {done.get('pct', 0)}%"
                 + (f". Missing: {', '.join(done['missing'])}" if done.get("missing") else ""))
    return "\n".join(lines)
