"""A contest between AI models, which only the owner sees.

At the turn of every month four of them choose 20 stocks of the S&P 500 and say
why, all from the same page of figures. So does an algorithm that learns from
the past which stocks led after a market like today's. What their stocks make is
counted beside the index and the List of 20.

It looks ahead because it cannot look back: a model that is asked about a year
that is over has read how it ended. No customer sees any of this, and the list
does not depend on it.

  learn      how each stock did in months that began like this one. No network.
  page       what every model is told. No network.
  read       a model's 20, or what is wrong with its answer. No network.
  play       lets everyone choose who has not chosen for the month
  standings  how they do
"""
from __future__ import annotations

import asyncio
import json
import re
import socket
import time
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from statistics import mean
from typing import Any, Dict, Iterable, List, Optional, Tuple

import httpx
import numpy as np
import structlog

from app.services import monthly_list as ml
from app.services.monthly_list import COST, SIZE

logger = structlog.get_logger()

LEARNER = "learner"
#: Who plays, by what name, and which models of its maker are asked. The second
#: is for a day on which the first does not answer. As of December 2026; what
#: they cost is in cost_guard.PRICES.
PLAYERS: Dict[str, Tuple[str, Tuple[str, ...]]] = {
    "claude": ("Claude", ("claude-opus-5-6", "claude-opus-5-5")),
    "gpt": ("GPT", ("gpt-6.1-sol", "gpt-6-sol")),
    "gemini": ("Gemini", ("gemini-4-carbon", "gemini-3.1-pro-preview")),
    "grok": ("Grok", ("grok-4.7", "grok-4.6")),
    LEARNER: ("", ()),
}
#: All but Claude are asked in the way that OpenAI's own models are.
URLS = {"gpt": None, "gemini": "https://generativelanguage.googleapis.com/v1beta/openai/", "grok": "https://api.x.ai/v1"}
EFFORT = "high"
MOST_TOKENS = 60_000               # of one answer, the thinking included
WAIT = 900                         # seconds
MOST_TRIES = 4                     # mornings in a month on which one may fail

FIRST_DAY = date(2016, 1, 1)       # as far back as the price feed goes
HALF_YEAR = 126                    # sessions
ENOUGH = 3                         # months, to say anything by
#: Funds that stand for parts of the market, and series of the Federal Reserve.
FUNDS = {
    "SPY": "S&P 500", "RSP": "S&P 500 in equal parts", "QQQ": "Nasdaq 100", "IWM": "small companies",
    "XLK": "technology", "XLC": "communication", "XLY": "consumer discretionary", "XLP": "consumer staples", "XLE": "energy", "XLF": "financials",
    "XLV": "health care", "XLI": "industrials", "XLB": "materials", "XLRE": "real estate", "XLU": "utilities",
    "TLT": "long Treasury bonds", "HYG": "high-yield bonds", "GLD": "gold", "USO": "oil", "UUP": "US dollar", "EFA": "developed markets abroad", "EEM": "emerging markets",
}
SERIES = {
    "FEDFUNDS": "Fed funds rate, %", "DGS2": "2-year Treasury yield, %", "DGS10": "10-year Treasury yield, %", "BAMLH0A0HYM2": "extra yield of high-yield bonds, %",
    "VIXCLS": "VIX", "DCOILWTICO": "oil, $ a barrel", "UNRATE": "unemployment, %", "CPIAUCSL": "consumer price index",
}
_KEY = "investment_ai:contest:"
_LOCK = _KEY + "lock"


class NoAnswer(RuntimeError):
    """Why a model has not chosen."""


def key_of(player: str) -> str:
    from app.core.config import settings as s
    return {"claude": s.ANTHROPIC_API_KEY, "gpt": s.OPENAI_API_KEY, "gemini": s.GEMINI_API_KEY or s.GOOGLE_AI_API_KEY, "grok": s.XAI_API_KEY}[player].strip()


def month_of(now: Optional[datetime] = None) -> str:
    """The month of the session that is next to open."""
    from app.services.situation import session_day
    return ml.next_session(session_day(now)).isoformat()[:7]


# ── what is known of the past ────────────────────────────────────────────────

@dataclass
class Past:
    """What a price did, with dividends."""
    rise: Dict[int, float]         # in %, over so many sessions
    below: float                   # its highest close in a year, in %
    swing: Optional[float]         # of a year, in %
    months: Dict[str, float]       # the last close of every month


def past(days: List[str], closes: List[float]) -> Past:
    c = np.array(closes, dtype=float)
    steps = np.diff(np.log(c[-253:]))
    return Past({n: float(c[-1] / c[-1 - n] - 1) * 100 for n in (21, 63, HALF_YEAR, 252) if len(c) > n},
                float(c[-1] / c[-252:].max() - 1) * 100, float(steps.std() * np.sqrt(252)) * 100 if len(steps) >= 200 else None,
                dict(zip((d[:7] for d in days), closes)))


async def pasts(names: Iterable[str], day: str) -> Tuple[Dict[str, Past], List[Tuple[str, float]]]:
    """Of each, up to a day, and every close of the index. Some three minutes.
    A few at a time: eleven years of 500 stocks at once are too much to hold."""
    from app.services.market_data.alpaca_service import get_alpaca_service
    names, out, index = [*names], {}, []
    span = (datetime.now(timezone.utc).date() - FIRST_DAY).days
    for _ in range(2):                 # once more for what did not come
        todo = [s for s in names if s not in out]
        for i in range(0, len(todo), 50):
            for s, bars in (await get_alpaca_service().get_bars_multi(todo[i:i + 50], days=span, adjustment="all")).items():
                rows = [(b["date"], float(b["close"])) for b in bars if b["close"] and b["date"] <= day]
                if len(rows) <= 21 or rows[-1][0] != day:   # cut off on the way, or it did not trade
                    continue
                out[s] = past([d for d, _ in rows], [x for _, x in rows])
                if s == "SPY":
                    index = rows
    if len(index) < 252 or len(out) < ml.MIN_KNOWN * len(names):
        raise ml.NotYet(f"prices of the past for {len(out)} of {len(names)}")
    return out, index


def learn(months: Dict[str, Dict[str, float]], index: List[Tuple[str, float]], added: Dict[str, Optional[str]], month: str) -> Tuple[Dict[str, Tuple[float, int]], bool]:
    """How far each stock was ahead of the index, in % a month on average, in
    the months that began like this one: after half a year in which the index
    rose, or after one in which it fell. Only months since it was added to the
    index. Where there were too few, all its months count, and a stock with too
    few of those is left out. With it: in how many months, and whether the index
    rose now."""
    close = [x for _, x in index]
    last = {d[:7]: i for i, (d, _) in enumerate(index)}
    over = sorted(m for m in last if m < month)
    rose = {m: close[last[m]] > close[last[m] - HALF_YEAR] for m in over if last[m] >= HALF_YEAR}
    now = close[-1] > close[-1 - HALF_YEAR]
    out = {}
    for s, c in months.items():
        got = [((c[b] / c[a] - close[last[b]] / close[last[a]]) * 100, rose.get(a)) for a, b in zip(over, over[1:])
               if a in c and b in c and (added.get(s) or "") <= index[last[a]][0]]
        alike = [x for x, r in got if r is now]
        use = alike if len(alike) >= ENOUGH else [x for x, _ in got]
        if len(use) >= ENOUGH:
            out[s] = (mean(use), len(use))
    return out, now


# ── what every model is told ─────────────────────────────────────────────────

_TASK = """You manage a portfolio of {size} stocks in equal amounts, in a contest with other managers. All of you are told exactly the same. You choose from the companies of the S&P 500 listed below, by whatever you find right: the business, its price, the trend, the news, the state of the market, or a mix. Whether the state of the market should change your choice is for you to decide.

What counts is the total return of your {size} stocks with dividends against the S&P 500, over a year and longer, after {cost:.1f}% on every purchase and every sale. You choose again at the turn of each month, and may keep a stock for as long as you like. What everyone knows is already in the price: look for what is not.

{mine}

Answer with JSON alone, nothing before it or after it:
{{"market": "...", "picks": [{{"symbol": "...", "why": "..."}}, ...]}}
market: one sentence in Hebrew. What in the state of the market mattered to your choice, or that nothing did.
why: one short sentence in simple Hebrew, for a reader who is not an expert, of up to 15 words. Why this company.
Inside the sentences write no double quotes, also not in Hebrew abbreviations.
picks: exactly {size} different symbols from the list below."""

_COLUMNS = ("symbol", "company", "sector", "worth, $bn", "rise over 1 month, %", "3 months", "6 months", "12 months", "below its highest close in a year, %", "how much it swings in a year, %",
            "sales of the last quarter against a year before, %", "net profit, % of sales", "net profit, % of equity", "net profit, % of worth", "free cash flow, % of worth",
            "cash profit, % of assets", "net debt, times EBITDA", "shares outstanding against a year ago, %", "dividends, % of worth", "last report filed")


def _n(x: Optional[float], digits: int = 0) -> str:
    return "" if x is None else f"{round(x, digits) + 0.0:.{digits}f}"   # + 0.0: no "-0"


def _rises(p: Optional[Past]) -> List[str]:
    return [_n(p.rise.get(n) if p else None) for n in (21, 63, HALF_YEAR, 252)]


def company_line(s: str, f: ml.Field, p: Optional[Past]) -> str:
    x, worth = f.known.get(s) or {}, f.worth[s]

    def share(a: Optional[float], b: Optional[float], digits: int = 0) -> str:
        return _n(a / b * 100, digits) if a is not None and b and b > 0 else ""
    return "|".join((s, f.about[s]["name"], f.about[s]["sector"], _n(worth / 1e9), *_rises(p), _n(p.below if p else None), _n(p.swing if p else None),
                     _n(x.get("growth")), share(x.get("income"), x.get("sales")), share(x.get("income"), x.get("equity")), share(x.get("income"), worth, 1), share(x.get("cash"), worth, 1),
                     _n(x["profit"] * 100) if x.get("profit") is not None else "", _n(x.get("debt"), 1), _n(x.get("issued"), 1), share(x.get("dividends"), worth, 1), x.get("filed") or ""))


def page(f: ml.Field, known: Dict[str, Past], rates: List[str], news: Dict[str, List[str]], mine: List[str]) -> str:
    """The whole question, for a contestant who holds `mine`."""
    task = _TASK.format(size=SIZE, cost=COST * 100, mine=f"Your stocks until now: {', '.join(mine)}." if mine else "This is your first choice.")
    largest = sorted(f.worth, key=lambda s: (-f.worth[s], s))
    return "\n".join((
        task, "", f"=== THE STATE OF THE MARKET at the close of {f.day} ===",
        "fund|stands for|rise over 1 month with dividends, %|3 months|6 months|12 months|below its highest close in a year, %",
        *("|".join((s, name, *_rises(known.get(s)), _n(known[s].below if s in known else None))) for s, name in FUNDS.items()), *rates,
        "", f"=== THE COMPANIES, {len(largest)} of them, the largest first. Rises are with dividends. Empty: not reported, or it means nothing for a bank ===",
        "|".join(_COLUMNS), *(company_line(s, f, known.get(s)) for s in largest),
        "", "=== HEADLINES of the last month ===", *(f"{s}: {' / '.join(news[s])}" for s in largest if news.get(s))))


async def rates_lines(r, today: date) -> List[str]:
    """Interest rates and the like, now and before, and our own reading."""
    from app.services import market_regime as mr

    def at(rows: List[List[Any]], day: date) -> str:
        got = next((x for x in reversed(rows) if x[0] <= day.isoformat()), None)
        return f"{got[1]:g}" if got and (day - date.fromisoformat(got[0])).days < 75 else ""
    out = ["series|now|3 months ago|a year ago"]
    for key, name in SERIES.items():
        rows = await mr.fred_series_1y(r, key)
        if rows:
            out.append("|".join((name, *(at(rows, today - timedelta(days=n)) for n in (0, 91, 365)))))
    reading = await mr.current(r)
    if reading:
        why = "; ".join(x["en"] for x in reading.get("reasons") or [] if x.get("points"))
        out.append(f"A simple reading of trend, stress and breadth calls the market: {mr.LABELS[reading['regime']][0].lower()}{f' ({why})' if why else ''}.")
    return out if len(out) > 1 else []


async def headlines(about: Dict[str, Dict[str, Any]], pause: float = 1.4) -> Dict[str, List[str]]:
    """Up to two of the last month for each company, by its own name. Some
    twelve minutes: at two thirds of what the source allows, so that the alerts
    of the customers do not wait for it."""
    from app.services.market_data.finnhub_service import get_finnhub_service
    from app.services.market_data.news_service import names_company
    feed, out = get_finnhub_service(), {}
    if not feed.is_configured():
        return out
    for s, x in about.items():
        got = [n for n in await feed.get_news(s, days_back=30) if names_company(n["title"], s, x["name"])]
        got.sort(key=lambda n: n["published_at"], reverse=True)
        older = [n for n in got[1:] if n["published_at"][:10] < (got[0]["published_at"] or "")[:10]]
        out[s] = [f"{n['published_at'][5:10]} {' '.join(n['title'].split())[:140]}" for n in (*got[:1], *(older or got[1:])[:1])]
        await asyncio.sleep(pause)
    logger.info("[contest] headlines", companies=sum(bool(x) for x in out.values()), of=len(about))
    return out


# ── what it answers ──────────────────────────────────────────────────────────

#: The same answer where a quote inside a sentence spoils the JSON, as in ארה"ב.
_MARKET = re.compile(r'"market"\s*:\s*"(.*?)"\s*,\s*"picks"', re.S)
_PICK = re.compile(r'"symbol"\s*:\s*"([^"]+)"\s*,\s*"why"\s*:\s*"(.*?)"\s*}', re.S)


def read(said: str, known: Iterable[str]) -> Tuple[List[Tuple[str, str]], str, Optional[str]]:
    """The stocks that a model chose with its reasons, what it said about the
    market, and what is wrong with the answer, if anything is."""
    known = set(known)
    try:
        answer = json.loads(said[said.index("{"):said.rindex("}") + 1])
        rows = [x for x in answer["picks"] if isinstance(x, dict)]
    except (ValueError, KeyError, TypeError):
        market = _MARKET.search(said)
        answer, rows = {"market": market and market[1]}, [{"symbol": s, "why": why} for s, why in _PICK.findall(said)]
        if not rows:
            return [], "", "it was not the JSON that was asked for"
    picks: Dict[str, str] = {}
    strange = []
    for x in rows:
        s = str(x.get("symbol") or "").strip().upper().replace(".", "-")
        s = ml.TWINS.get(s, s)
        if s in known:
            picks.setdefault(s, " ".join(str(x.get("why") or "").split())[:300])
        else:
            strange.append(s)
    wrong = None
    if len(picks) < SIZE:
        wrong = f"it had {len(picks)} different companies of the list, not {SIZE}" + (f". Not on the list: {', '.join(strange[:10])}" if strange else "")
    return list(picks.items())[:SIZE], " ".join(str(answer.get("market") or "").split())[:400], wrong


def _line() -> httpx.AsyncClient:
    """A connection that the system keeps open: they think for minutes, and say
    nothing meanwhile."""
    alive = [(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)]
    alive += [(socket.IPPROTO_TCP, getattr(socket, k), 60) for k in ("TCP_KEEPIDLE", "TCP_KEEPINTVL") if hasattr(socket, k)]
    return httpx.AsyncClient(timeout=WAIT, transport=httpx.AsyncHTTPTransport(socket_options=alive))


async def ask(player: str, model: str, prompt: str, what: str = "contest") -> Tuple[str, float]:
    """What a model says, and what that cost in USD. Raises when it is refused,
    or was cut short. `what`: what the month's spending lists it under."""
    from app.workers.cost_guard import record_usage
    messages = [{"role": "user", "content": prompt}]
    if player == "claude":
        import anthropic
        client = anthropic.AsyncAnthropic(api_key=key_of(player), timeout=WAIT, max_retries=1)
        # As a stream, which the SDK asks for where an answer may take so long.
        async with client.messages.stream(model=model, max_tokens=MOST_TOKENS, messages=messages, extra_body={"output_config": {"effort": EFFORT}}) as s:
            m = await s.get_final_message()
        said, used, end = "".join(b.text for b in m.content if b.type == "text"), (m.usage.input_tokens, m.usage.output_tokens), m.stop_reason
    else:
        from openai import AsyncOpenAI, BadRequestError, UnprocessableEntityError
        async with _line() as line:
            client = AsyncOpenAI(api_key=key_of(player), base_url=URLS[player], timeout=WAIT, max_retries=1, http_client=line)
            try:
                m = await client.chat.completions.create(model=model, messages=messages, extra_body={"reasoning_effort": EFFORT, "max_completion_tokens": MOST_TOKENS})
            except (BadRequestError, UnprocessableEntityError) as exc:
                logger.warning(f"[{what}] asked again without settings", model=model, error=str(exc)[:200])
                m = await client.chat.completions.create(model=model, messages=messages)
        said, u, end = m.choices[0].message.content or "", m.usage, m.choices[0].finish_reason
        # Some count their thinking only in the total.
        used = (u.prompt_tokens, max(u.completion_tokens, u.total_tokens - u.prompt_tokens)) if u else (len(prompt) // 3, MOST_TOKENS)
    usd = await record_usage(what, model, *used)
    if end not in ("end_turn", "stop"):
        raise NoAnswer(f"it stopped before it was done ({end})")
    return said, usd


def _plain(exc: Exception) -> str:
    """What the maker said, without what its SDK wraps around it."""
    body = getattr(exc, "body", None)
    while isinstance(body, dict) and isinstance(body.get("error"), dict):
        body = body["error"]
    return str(body["message"]) if isinstance(body, dict) and body.get("message") else str(exc) or type(exc).__name__


async def choose(player: str, prompt: str, known: Iterable[str]) -> Tuple[str, List[Tuple[str, str]], str, float]:
    """(the model that answered, its stocks and reasons, the market, USD)"""
    usd, wrong = 0.0, "no answer"
    for model in PLAYERS[player][1]:
        asked = prompt
        for _ in range(2):
            try:
                said, cost = await ask(player, model, asked)
            except Exception as exc:   # refused, unknown or down. Its other model may still answer.
                wrong = f"{model}: {_plain(exc)}"
                logger.warning("[contest] no answer", player=player, model=model, kind=type(exc).__name__, error=str(exc)[:300])
                break
            usd += cost
            picks, market, problem = read(said, known)
            if problem is None:
                return model, picks, market, usd
            wrong = f"{model}: {problem}"
            logger.warning("[contest] an answer that cannot be used", player=player, model=model, problem=problem)
            asked = f"{prompt}\n\nYour last answer could not be used: {problem}. Answer again, with the JSON alone."
        else:
            break                      # it answers, and not with 20 stocks. Another model would cost the same again.
    raise NoAnswer(wrong)


# ── the turn of a month ──────────────────────────────────────────────────────

async def _rows(db) -> List[Any]:
    from sqlalchemy import select
    from app.db.models.contest import ContestPick
    return list((await db.execute(select(ContestPick).order_by(ContestPick.month))).scalars())


async def waiting(month: str, done: Iterable[str]) -> Dict[str, Dict[str, Any]]:
    """Who has not chosen for this month: {player: {can, why}}. `why`: what went
    wrong last time, "no key" or "budget". `can`: it is asked again by itself."""
    import redis.asyncio as aioredis
    from app.core.config import settings
    from app.workers.cost_guard import budget_exceeded
    done, out = set(done), {}
    r = aioredis.from_url(settings.REDIS_URL, decode_responses=True)
    try:
        for p in PLAYERS:
            if p in done:
                continue
            if p != LEARNER and not key_of(p):
                out[p] = {"can": False, "why": "no key"}
            elif p != LEARNER and await budget_exceeded():
                out[p] = {"can": False, "why": "budget"}
            else:
                out[p] = {"can": int(await r.get(f"{_KEY}tries:{month}:{p}") or 0) < MOST_TRIES, "why": await r.get(f"{_KEY}wrong:{month}:{p}")}
    finally:
        await r.aclose()
    return out


async def play(now: Optional[datetime] = None) -> Dict[str, Optional[str]]:
    """Lets everyone choose who has not done so for the month of the next
    session: {player: what went wrong, or None}. Empty when there was nothing to
    do. The models are asked once in a month, for a dollar or two together."""
    import redis.asyncio as aioredis
    from app.core.config import settings
    from app.core.database import AsyncSessionLocal
    month = month_of(now)
    async with AsyncSessionLocal() as db:
        rows = await _rows(db)
    todo = [p for p, x in (await waiting(month, (x.player for x in rows if x.month == month))).items() if x["can"]]
    if not todo:
        return {}
    before: Dict[str, List[Dict[str, Any]]] = {x.player: x.stocks for x in rows if x.month < month}   # the newest of each
    r = aioredis.from_url(settings.REDIS_URL)
    if not await r.set(_LOCK, "1", nx=True, ex=5400):
        await r.aclose()
        return {}
    try:
        f = await ml.field(now, days_old=10)
        known, index = await pasts([*f.worth, *FUNDS], f.day)
        held = {p: {x["symbol"]: x for x in before.get(p, []) if x["symbol"] in f.worth} for p in todo}

        async def save(p: str, picks: List[Tuple[str, str]], market: str, model: Optional[str] = None, usd: float = 0.0) -> None:
            from app.db.models.contest import ContestPick
            stocks = [{"symbol": s, "name": f.about[s]["name"], "sector": f.about[s]["sector"], "price": round(f.price[s], 2),
                       "since": held[p][s]["since"] if s in held[p] else month, "why": why} for s, why in picks]
            async with AsyncSessionLocal() as db:
                db.add(ContestPick(month=month, player=p, chosen_on=date.fromisoformat(f.day), model=model, stocks=stocks, market=market, usd=round(usd, 4)))
                await db.commit()
            logger.info("[contest] chosen", month=month, player=p, model=model, new=len({s for s, _ in picks} - set(held[p])), usd=round(usd, 3))

        async def one(p: str, prompt: str) -> Optional[str]:
            try:
                if p == LEARNER:
                    await save(p, *_learned(f, known, index, held[p], month))
                else:
                    model, picks, market, usd = await choose(p, prompt, f.worth)
                    await save(p, picks, market, model, usd)
                return None
            except Exception as exc:
                wrong = (str(exc) or type(exc).__name__)[:300]
                logger.warning("[contest] not chosen", month=month, player=p, error=wrong)
                await r.incr(f"{_KEY}tries:{month}:{p}")
                await r.expire(f"{_KEY}tries:{month}:{p}", 40 * 86400)
                await r.set(f"{_KEY}wrong:{month}:{p}", wrong, ex=40 * 86400)
                return wrong

        said = {LEARNER: await one(LEARNER, "")} if LEARNER in todo else {}
        models = [p for p in todo if p != LEARNER]
        if models:
            rates, news = await rates_lines(r, date.fromisoformat(f.day)), await headlines({s: f.about[s] for s in f.worth})
            said.update(zip(models, await asyncio.gather(*(one(p, page(f, known, rates, news, list(held[p]))) for p in models))))
        return said
    finally:
        await r.delete(_LOCK)
        await r.aclose()


def _learned(f: ml.Field, known: Dict[str, Past], index: List[Tuple[str, float]], held: Iterable[str], month: str) -> Tuple[List[Tuple[str, str]], str]:
    """The algorithm's 20 and why. Of each of the 20 groups by size, as the
    List of 20 is made, the stock that led the most."""
    from app.services.economy import places
    got, rose = learn({s: known[s].months for s in f.worth if s in known}, index, {s: f.about[s].get("added") for s in f.worth}, month)
    score = {**dict.fromkeys(f.worth, 0.5), **places({s: x for s, (x, _) in got.items()})}
    picks = ml.choose(f.worth, score, held)
    if len(picks) < SIZE:
        raise ml.NotYet(f"only {len(picks)} stocks could be chosen")
    picks.sort(key=lambda x: (-score[x[0]], x[0]))
    after = "עלייה" if rose else "ירידה"
    return ([(s, f"{'הקדימה את המדד' if got[s][0] > 0 else 'פיגרה אחרי המדד'} ב־{abs(got[s][0]):.1f}% בחודש בממוצע, ב־{got[s][1]} חודשים דומים." if s in got else "אין לה עבר שאפשר ללמוד ממנו.") for s, _ in picks],
            f"המדד {'עלה' if rose else 'ירד'} בחצי השנה האחרונה, ולכן נבדקו רק חודשים שבאו אחרי {after} כזאת.")


# ── how they do ──────────────────────────────────────────────────────────────

def from_then(lists: List[Dict[str, Any]], day: str) -> List[Dict[str, Any]]:
    """The same lists for someone who began later: what stood on that day,
    bought in equal parts on the next morning."""
    out = []
    for n, x in enumerate(lists):
        if n + 1 < len(lists) and lists[n + 1]["after"] <= day:
            continue
        if x["after"] < day:
            stocks = x["stocks"]
            for c in sorted(x["changes"], key=lambda c: c["after"]):
                if c["after"] <= day:
                    stocks = [c["stock"] if s["symbol"] == c["symbol"] else s for s in stocks]
            x = {**x, "after": day, "stocks": stocks, "changes": [c for c in x["changes"] if c["after"] > day]}
        out.append(x)
    return out


_kept: Dict[str, Any] = {}
_counting = asyncio.Lock()


async def standings(db) -> Dict[str, Any]:
    """Every contestant and the List of 20, from the day on which the contest
    began: what it made, what the index made in the same days, and its stocks."""
    from sqlalchemy import select
    from app.db.models.monthly_list import MonthlyList as M
    rows = await _rows(db)
    ours = (await db.execute(select(M).where(M.rule == ml.RULE).order_by(M.month))).scalars().all()
    changes = await ml.changes_of(db, *(x.month for x in ours))
    await db.commit()                  # the prices can take a while to load
    of = [*((x.month, x.player) for x in rows), *(x.month for x in ours), *(c.id for c in changes)]
    async with _counting:
        if _kept.get("of") != of or time.monotonic() - _kept["at"] >= ml.KEEP_SECONDS:
            _kept.update(of=of, at=time.monotonic(), answer=await _count(rows, ours, changes))
        return _kept["answer"]


async def _count(rows, ours, changes) -> Dict[str, Any]:
    lists = {p: ml.as_lists([x for x in rows if x.player == p]) for p in PLAYERS}
    lists = {p: x for p, x in lists.items() if x}
    if not lists:
        return {"since": None, "players": [], "list": None}
    if ours:
        lists["list"] = from_then(ml.as_lists(ours, changes), min(x[0]["after"] for x in lists.values()))
    bars, today = await ml.bars_of(lists.values()), datetime.now(timezone.utc).date()
    newest = {x.player: x for x in rows}

    def line(who: str) -> Dict[str, Any]:
        got = ml.month_by_month(lists[who], bars, today)
        months = got["months"]
        out = {"key": who, "since": months[0]["from"] if months else None, "ours": got["ours"], "index": got["index"], "lead": round(got["ours"] - got["index"], 1),
               "won": got["won"], "closed": got["closed"]}
        if who == "list":
            return out
        x = newest[who]
        made = {z["symbol"]: z["ours"] for z in months[-1]["stocks"]} if months and months[-1]["month"] == x.month else {}
        return {**out, "name": PLAYERS[who][0], "model": x.model, "month": x.month, "market": x.market, "usd": x.usd,
                "stocks": [{**{k: z[k] for k in ("symbol", "name", "why")}, "new": z["since"] == x.month, "made": made.get(z["symbol"])} for z in x.stocks]}
    players = sorted((line(p) for p in lists if p != "list"), key=lambda x: -x["lead"])
    return {"since": min((x["since"] for x in players if x["since"]), default=None), "players": players, "list": line("list") if "list" in lists else None}


async def job_contest() -> None:
    """Some mornings' work at the turn of a month, and nothing once everyone
    has chosen."""
    import html
    import redis.asyncio as aioredis
    from app.core.config import settings
    r = aioredis.from_url(settings.REDIS_URL)
    try:
        said = await play()
        for p, wrong in said.items():
            if wrong:
                name = PLAYERS[p][0] or "האלגוריתם הלומד"
                await ml._tell_admin(r, f"contest:{month_of()}:{p}", f"⚠️ <b>תחרות ה־AI: {name} עוד לא בחר 20 מניות לחודש הזה</b>\n{html.escape(wrong)}\n"
                                                                     "המערכת תנסה שוב לבד. הרשימה של הלקוחות לא מושפעת.", hours=30 * 24)
        chose = [PLAYERS[p][0] or "האלגוריתם הלומד" for p, wrong in said.items() if not wrong]
        if chose:
            await ml._tell_admin(r, "contest:began", f"🏁 <b>תחרות ה־AI התחילה</b>\nבחרו 20 מניות: {', '.join(chose)}.\nהטבלה בלוח הניהול, ורק אתה רואה אותה.", hours=10 * 365 * 24)
    except Exception as exc:
        logger.error("[contest] failed", error=str(exc)[:200])
        await ml._tell_admin(r, "contest:failed", f"⚠️ <b>תחרות ה־AI לא התחילה הבוקר</b>\n{html.escape(str(exc)[:200])}\nהמערכת תנסה שוב לבד.", hours=3 * 24)
    finally:
        await r.aclose()


async def try_again() -> None:
    """The owner wants those who gave up for this month to be asked again."""
    import redis.asyncio as aioredis
    from app.core.config import settings
    r = aioredis.from_url(settings.REDIS_URL)
    try:
        await r.delete(*(f"{_KEY}tries:{month_of()}:{p}" for p in PLAYERS))
    finally:
        await r.aclose()
    await job_contest()


async def choosing() -> bool:
    import redis.asyncio as aioredis
    from app.core.config import settings
    r = aioredis.from_url(settings.REDIS_URL)
    try:
        return bool(await r.exists(_LOCK))
    finally:
        await r.aclose()
