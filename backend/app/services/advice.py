"""What the AI models advise on choosing stocks and on their timing. Only the owner sees it.

When the owner presses the button, the four models of the contest are asked the
same: what else could mark a good company, and the time to come in or to get
out. They are told all that was tested and how it came out. What they answer is
ideas and nothing more. The owner copies it out, each idea is tried on the past
outside of the system, and only what passes may enter it.

  QUESTION  what everyone is asked
  parted    an answer: the lines for the owner, and the rest. No network.
  ask       asks those who have not answered
  state     who answered what
"""
from __future__ import annotations

import asyncio
import json
import re
from datetime import datetime, timezone
from typing import Any, Dict, Tuple

import structlog

from app.services import contest

logger = structlog.get_logger()

#: Another number asks anew.
ROUND = 1
ADVISERS = [p for p in contest.PLAYERS if p != contest.LEARNER]
KEEP = 200 * 86400
#: How long an interrupted round counts as going on.
ALIVE = 60
_KEY = f"investment_ai:advice:{ROUND}:"
_LOCK = _KEY + "asking"

QUESTION = """You advise the owner of a small service for private investors. Several advisers are given exactly this text and answer on their own. Your ideas will be tested on 16 years of data exactly as you write them, and only what passes will be used. No customer reads your answer.

=== WHAT IS WANTED ===
A list of 20 US stocks, the same for every customer, out of the 900 companies of the S&P 500 and the S&P MidCap 400. Good companies that can grow for years. The system can look at all of them every evening, and tells the customer when a company comes into the list, when it goes out, and why. Long only, no borrowing, no options. People hold for months to years.
1. The companies must be good ones, with room to grow.
2. The time to come in and the time to get out must be sensible, helped by the chart if the chart can help.
3. Customers also follow stocks that they chose themselves. On the page of any stock they should learn something true and useful from its chart.
To beat an index is welcome and not the aim. What counts for a customer: how many of the picks gain and how much, how often one loses 20% or more, how deep the whole list falls, and how much there is to do.

=== WHAT THERE IS TO WORK WITH ===
- Open, high, low, close and volume of every day, dividends and splits since 2010, of every company that was a member at the time, and its sector. Those that failed or were bought are included, some of them with closing prices only.
- Every figure of every 10-Q and 10-K since 2009, with the day on which it was filed. The time and the text of every 8-K. Purchases and sales by managers (Form 4). What funds held at the end of each quarter since 2013 (13F).
- Interest rates, credit spreads, the VIX, oil, and funds that stand for sectors.
- Not there for the past: analysts' estimates, options, news, social media, prices within the day.
You may propose another source only if it is free, goes back to 2015 at least and shows what was known on each day. Then say where exactly it is downloaded.

=== HOW AN IDEA IS TESTED ===
All 900 from 2011 to 2026, two evenings of every month, with only what was known on that evening. Bought at the next close, 0.2% for every purchase and every sale.
a) What the stocks with the sign did in the next 3, 6 and 12 months, less what the others of the same index did from the same evening. A sign to come in passes when its stocks did better after 6 months in at least 7 of 8 cells (four periods of four years, large and medium companies) and by at least twice the standard error. A sign to get out passes when they did worse, by the same measure.
b) The list of 20 with the idea and without it, from 84 different days of beginning.
This bar was set in advance. Every idea is tried once, as it is written, and is not tuned afterwards. Many are tried, so some will pass by luck: a reason why it should work, and evidence from other years or other countries, are worth more than a clever formula.

=== WHAT IS KNOWN ALREADY ===
CHOOSING. Each month the best fifth by one measure, and what became of it. Gain after a year | of 100: rose in the year | doubled in 3 years | lost 30% or more in 3 years | in how many of the 8 cells it gained more than all did.
all 900: 12.8% | 65 | 13 | 11 |
sales grew most in a year: 11.7% | 61 | 13 | 14 | 2
profit for the capital grew most: 11.6% | 62 | 13 | 14 | 3
the stock rose most in a year: 12.7% | 65 | 14 | 11 | 2
cheapest by free cash flow: 13.6% | 63 | 14 | 12 | 6
most profit for its capital: 15.1% | 66 | 17 | 9 | 7
THE GRADE (below): 15.2% | 67 | 16 | 9 | 7
the grade, and sales that grew: 15.0% | 67 | 17 | 8 | 8
the same and the stock's rise: 14.3% | 66 | 16 | 8 | 8
THE GRADE is the average of three places among the companies of the same index: cash operating profit to total assets, free cash flow of four quarters to market value, and the change of the share count in a year, where fewer is better. Banks, insurers and property companies stand among themselves by profit to equity and profit to market value.
None of these was reliably better than the grade: 115 published models and rules of known investors, one by one, in pairs and in threes (Piotroski, Altman, Beneish, Greenblatt, Graham, Lynch, Fisher, O'Neil, Novy-Marx, Fama-French, PEG, discounted cash flow, residual income and others); every mix of 22 parameters of price, value, quality, growth and sector; a committee of ten models that vote; the holdings of known funds copied from 13F; leaning to sectors by the state of the market (rates, oil, recession signs, bear markets); programs that learn from the past.

THE LIST AS IT WOULD BE NOW. Looked at once a month. Each company's place by the average of the grade and the growth of its sales (the lower of its places by growth in this year and in the year before). Whoever falls out of the better half of its index goes out, and the best company that is not held comes in, no more than 4 of a sector. About 11 come in during a year, half of them medium ones. 14.8% a year, the S&P 500 13.2%, lists drawn by lot in the same way 10.4%. Of 100 picks 66 ended with a gain, 16 lost 20% or more, 24 made 50% or more; on average +36% in 1.8 years. Its deepest fall was 39%, that of the S&P 500 26%. It was behind the index by 5 a year in 2015 to 2018.

TIMING. What followed after 6 months, less the others | in how many of the 8 cells it was ahead. First among all 900, then only among the best fifth by the grade and growth, less the others of that fifth:
above its 200-day average: -0.4 | 3, 0.0 | 5
crossed above it in the last two weeks: -0.6 | 3, -0.3 | 2
golden cross: -0.8 | 2, -0.5 | 3
within 3% of its high of the year: -1.0 | 2, -0.5 | 2
rising, and 10 to 20% off that high: -0.3 | 2, -0.6 | 3
broke above the resistance of 60 days: -0.5 | 1, -0.2 | 3
broke below the support of 60 days: -0.8 | 3, -1.3 | 2
RSI under 30: -0.8 | 3, -0.4 | 4
RSI over 70: -1.2 | 0 (2.3 errors), -0.4 | 3
fell 10% in a week: -0.9 | 3, +3.0 | 7 (1.7 errors: the nearest to passing of all, but rare)
25% cheaper by operating profit to price than its own three years: +0.2 | 4, +0.9 | 6
its grade rose by 20 places of 100 in half a year: +1.1 | 7 (2.8 errors, the only one that passed), +0.3 | 6
Some 150 other measures, from 2018 to 2026 only, told nothing that lasted: EMA, MACD, ADX, Aroon, SAR, Supertrend, Ichimoku, Keltner, Bollinger, ATR, stochastics, CCI, TSI, KST, Coppock, TD Sequential, divergences, OBV, CMF, MFI, Chaikin, force index, VWAP, volume climax, Fibonacci, gaps, candles, double tops and bottoms, cup with handle, head and shoulders, triangles, flags, Elliott, Wyckoff, Weinstein, Minervini, strength against the market and the sector, the season of the year, the reaction to results, purchases by managers, price targets. One hint came back in both halves: what was sold hard in the last days recovered a little more than usual.
GETTING OUT of a list of 20 good growing companies that was renewed twice a year (13.2% a year, deepest fall 41%). With the money in cash until the renewal: below the 200-day average 4.0% a year (deepest fall 21%); 15, 20 or 25% below its highest close since it was bought 6.1, 8.8, 9.9% (24, 26, 27%); 10 or 15% below the price paid 7.9, 9.7% (26, 28%); sold 30 or 50% above it 12.1, 12.7% (37, 38%). With the money at once in the next best company: 11.6 to 13.3%, and the falls were no smaller.
NEWS. Every 8-K of the S&P 500 since 2011. In the six months after bad results with a fall of 7% in a day the stock did as the others did; after a profit warning too; after a fall of 7% without any notice of its own it did 3.8 better. To replace a company at once after bad news made the list worse than to wait for its next look.
Companies that have just fallen out of the better half did no worse in the next half year than those that stayed in.
THE CHART ON A STOCK'S PAGE NOW: whether the price is above or below its 200-day average; the low and the high of the last 60 sessions as support and resistance, and what the price has just done there; how many of 100 stocks in the same situation were higher after 3 months (from 53 to 61, where of any 100 it is 57); and the chart itself with averages, RSI and MACD.

=== WHAT YOU ARE ASKED ===
A. Up to 5 ideas for choosing the companies.
B. Up to 5 ideas for the time to come in, the time to get out, or how much to hold: by the chart, by the filings, or best of all by both together.
C. Up to 5 things that the chart on a stock's page should tell a customer, given all this: what is computed, exactly, and the sentence that the customer reads. Nothing that the tests do not support.
D. Up to 3 points that are wrong or missing in the plan or in the way it is tested. If a finding above looks like an error, say which one and how to check it.
E. If only one thing could be done, which?
For every idea of A and B:
- It must be new, or change something essential in what was tested. Say what.
- Write it so exactly that two programmers who never meet would write the same code: what goes in, windows in sessions, the formula, where the line is, on which evening it is read, what is bought or sold then, and what happens when a figure is missing. No "for example" and no ranges.
- Why it should work, and who is on the other side of the trade.
- Evidence: authors, year, which market and years. Write "none that I know" rather than name a paper that you are not sure of.
- What you expect it to change and by how much, and how likely it is to pass the bar, from 0 to 100%.
Do not use what you remember of how single stocks or years turned out. Put the best first. Three good ideas are better than five.

=== THE FORM OF THE ANSWER ===
Plain text without tables. First, for the owner, who is no expert: 5 to 7 short lines in simple Hebrew, each on a line of its own. What you propose, why, and what you would do first. No technical terms and no English words but names.
Then a line with nothing but =====
Then the parts A to E in English, up to 1,500 words together."""

_PARTING = re.compile(r"^[\s*_#`]*={4,}[\s*_#`]*$", re.M)


def parted(said: str) -> Tuple[str, str]:
    """(the lines for the owner, the rest). All of it is the rest when it was
    not written in two parts."""
    at = _PARTING.search(said)
    return (said[:at.start()].strip(), said[at.end():].strip()) if at and said[:at.start()].strip() else ("", said.strip())


def _redis():
    import redis.asyncio as aioredis
    from app.core.config import settings
    return aioredis.from_url(settings.REDIS_URL, decode_responses=True)


async def _one(r, player: str) -> None:
    wrong = "no answer"
    for model in contest.PLAYERS[player][1]:
        try:
            said, usd = await contest.ask(player, model, QUESTION, "advice")
            if not said.strip():
                raise contest.NoAnswer("its answer was empty")
        except Exception as exc:   # refused, unknown, down or cut short. Its other model may still answer.
            wrong = f"{model}: {contest._plain(exc)}"[:300]
            logger.warning("[advice] no answer", adviser=player, model=model, kind=type(exc).__name__, error=str(exc)[:300])
            continue
        await r.set(f"{_KEY}said:{player}", json.dumps({"model": model, "usd": round(usd, 4), "at": datetime.now(timezone.utc).isoformat(), "said": said.strip()}, ensure_ascii=False), ex=KEEP)
        logger.info("[advice] answered", adviser=player, model=model, usd=round(usd, 3))
        return
    await r.set(f"{_KEY}wrong:{player}", wrong, ex=KEEP)


async def ask() -> None:
    """Asks those who have not answered in this round, all at once. Nobody is
    paid twice for the same question. Does nothing while it is going on."""
    r = _redis()
    beat = None
    try:
        todo = [x["key"] for x in (await state())["advisers"] if x["can"]]
        if not todo or not await r.set(_LOCK, json.dumps(todo), nx=True, ex=ALIVE):
            return

        async def alive() -> None:
            """A server that is replaced meanwhile must not look busy for long."""
            while True:
                await asyncio.sleep(ALIVE / 3)
                await r.expire(_LOCK, ALIVE)
        beat = asyncio.create_task(alive())
        await r.delete(*(f"{_KEY}wrong:{p}" for p in todo))
        await asyncio.gather(*(_one(r, p) for p in todo))
    finally:
        if beat:
            beat.cancel()
            await r.delete(_LOCK)
        await r.aclose()


async def state() -> Dict[str, Any]:
    """Everyone: what they said, or why they did not, and whether they can be
    asked. `why`: "no key", "budget", or what went wrong last time."""
    from app.workers.cost_guard import budget_exceeded
    r = _redis()
    try:
        thinking = json.loads(await r.get(_LOCK) or "[]")
        said = {p: json.loads(x) for p, x in zip(ADVISERS, await r.mget([f"{_KEY}said:{p}" for p in ADVISERS])) if x}
        wrong = dict(zip(ADVISERS, await r.mget([f"{_KEY}wrong:{p}" for p in ADVISERS])))
    finally:
        await r.aclose()
    spent = await budget_exceeded()
    out = []
    for p in ADVISERS:
        x = {"key": p, "name": contest.PLAYERS[p][0], "thinking": p in thinking and p not in said and not wrong[p], "can": False, "why": None}
        if p in said:
            owner, rest = parted(said[p]["said"])
            x.update({k: said[p][k] for k in ("model", "usd", "at")}, owner=owner, rest=rest)
        elif not contest.key_of(p):
            x["why"] = "no key"
        elif spent:
            x["why"] = "budget"
        else:
            x.update(can=True, why=wrong[p])
        out.append(x)
    return {"asking": bool(thinking), "advisers": out}
