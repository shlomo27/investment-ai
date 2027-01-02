"""What the AI models advise on the chart of a stock. Only the owner sees it.

When the owner presses the button, the four models of the contest are asked the
same: what else could be tried in the chart analysis, what a customer should be
shown and what should be taken off. They are told how every check of it came
out. What they answer is ideas and nothing more. The owner copies it out, each
idea is tried on the past outside of the system, and only what passes may enter.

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
ROUND = 4
ADVISERS = [p for p in contest.PLAYERS if p != contest.LEARNER]
KEEP = 200 * 86400
#: How long an interrupted round counts as going on.
ALIVE = 60
_KEY = f"investment_ai:advice:{ROUND}:"
_LOCK = _KEY + "asking"

QUESTION = """You advise the owner of a small service for private investors on one thing: what the chart of a stock can honestly tell a customer. Several advisers are given exactly this text and answer on their own. Your ideas will be tested on 16 years of data exactly as you write them, and only what passes will be used. No customer reads your answer.

=== WHAT IS WANTED ===
Customers follow US stocks and hold them for months to years. They are no experts. On the page of a stock, and in short messages, they should learn something true and useful:
1. whether this is a better or a worse time than usual to come in, as far as that can be known;
2. whether it is time to get out;
3. what to expect: how far the stock may move, and how dangerous it is.
The chart may be read together with the company's business. Nothing may be said that the tests do not support.

=== WHAT THERE IS TO WORK WITH ===
- Open, high, low, close and volume of every day since 2009, dividends and splits, of the companies of the S&P 500 and the S&P MidCap 400 of each day, and their sectors. Those that failed or were bought are included, some with closing prices only.
- THE GRADE of every company's business: the average of three places within its index, from the filings known on that evening. Cash operating profit to total assets, free cash flow of four quarters to market value, and the change of the share count in a year, where fewer is better. Banks, insurers and property companies stand among themselves by profit to equity and profit to market value.
- Every figure of every 10-Q and 10-K with the day on which it was filed, every 8-K with its time and text, purchases and sales by managers.
- The S&P 500, funds that stand for sectors, interest rates, credit spreads, oil and the VIX of every day.
- Not there for the past: options, analysts, news, short interest, prices within the day.

=== HOW AN IDEA IS TESTED ===
900 companies, 2011 to 2026, two evenings of every month, only with what was known on that evening, bought at the next close. What the stocks with the sign did in the next 3, 6 and 12 months, less what the others of the same index did from the same evening. A sign passes when after 6 months it was right in at least 7 of 8 cells (four periods of four years, large and medium companies) and by at least twice its standard error (Newey-West). Every idea is tried once, as it is written. Hundreds have been tried, so some pass by luck: a reason why it should work, and evidence from other years or countries, are worth more than a clever formula.

=== WHAT WAS FOUND ===
All figures are percent after 6 months, less the others, unless it says otherwise.
THE CHART ALONE DOES NOT TELL THE DIRECTION. None of these was of use: the price over or under its 20, 50 or 200-day average, golden and death cross, MACD, Bollinger bands, support and resistance of 60 days (touched, broken, broken and undone), Fibonacci, candles, head and shoulders, double tops and bottoms, triangles, flags, Wyckoff, Elliott, jumps in volume, the high and the low of the year, the rise of 1 to 12 months with and without the market's and the sector's part, smooth against jumpy rises, the largest single day, nights against days, the month of the year, the recovery after a bad week, a fall without news, the jump at results, purchases by managers, a depth that is unusual for the stock itself, and a score that sums up the usual ones. RSI over 70: -1.1, 2.3 errors, worse in 8 of 8 cells, and no more than that. Of 100 breaks of a resistance 61 were undone within a month, of 100 breaks of a support 67.
A program that learns by itself, given 103 such measures and for every year only the years before it: its best fifth was ahead by 0.2 in the next month (1.8 errors) and by nothing in the next three.
WHAT THE CHART DOES TELL is how far a stock can move. Among the stocks of one evening, the standard deviation of the daily changes of 126 sessions tells who will stand 15% lower at some time in the next three months with an AUC of 0.70. The learning program, with all the measures and the VIX, reaches 0.71. From the calmest to the wildest fifth it happens to 8, 14, 19, 25 and 37 of 100. A range of 1.25 times that deviation times the root of 63 held the price after three months in 80 of 100 cases, in every period.
WHAT THE CHART AND THE BUSINESS TELL TOGETHER is the one real find. THE FALL: in the last 63 sessions the stock fell by more than 1.25 times its usual movement, which is the deviation of the 126 sessions before those, times the root of 63.
- THE FALL alone: -1.6, 2.6 errors, worse in 8 of 8 cells.
- THE FALL by the grade, from the weakest fifth of the index to the best: -4.5, -3.0, -1.5, +0.6, +1.6. After 12 months: -6.8, -5.0, -2.6, +2.1, +2.4. For stocks that stood about still the grade makes less of a difference: -1.5, -0.6, -0.1, +0.2, +0.8.
- THE WARNING: THE FALL, a grade in the weaker half, and the S&P 500 less than 10% under its high of the year: -3.7, 4.7 errors, worse in 8 of 8 cells; -6.1 after 12 months. Of 100 such stocks 17 fell 20% or more in six months, of the others 10, of others that move as much 13. It comes about 4 times a year to one who follows ten stocks. It was wrong in 2012, 2016, 2021 and 2026.
- When the S&P 500 stands 10% or more under its high, the weak ones rebound with the rest. The strong ones that had THE FALL did better than the others: +2.1, 2.3 errors, right in 5 of 6 cells, but these are few separate episodes.
- In a list of 20 companies with the best grades, to sell one because of THE FALL alone cost 1.4% a year.
RESULTS. A stock moves by 4.4% over the two sessions around its results, up as often as down. The average of its last eight tells how large the next one is (rank correlation 0.34). To wait with a purchase until they are out neither gained nor lost.

=== WHAT THE PAGE SHOWS TODAY ===
Above or below the 200-day average, named a bull zone and a bear zone. Support and resistance, and what the price has just done there. "Of 100 stocks in this situation N were higher after 3 months", where N lies between 53 and 61 and is 57 for any stock. The chart with averages, RSI and MACD. Folded away: Wyckoff, Elliott, candles and patterns, with what the books say about them. A message comes with every touch and every break of a line, about 13 a year for each stock.

=== WHAT YOU ARE ASKED ===
A. Up to 4 new signs for coming in or getting out. The chart together with the business, the filings or the state of the market has shown more than the chart alone.
B. One change that would make THE WARNING right more often. And one sign for the opposite: a good time to come into a strong company.
C. Up to 2 better ways to tell how dangerous a stock is now.
D. The page: the 4 to 6 things that it should show, in their order. For each of them what is computed, exactly, and the sentence that the customer reads, in simple Hebrew. And what should be taken off.
E. The messages: which ones and exactly when, no more than 5 a month for one who follows ten stocks.
F. Up to 3 errors in the findings above or in the way they were tested, and how to check them.
For every idea of A, B and C:
- It must be new, or change something essential in what was tested. Say what.
- Write it so exactly that two programmers who never meet would write the same code: what goes in, windows in sessions, the formula, where the line is, and what happens when a figure is missing. No "for example" and no ranges.
- Why it should work, and who is on the other side of the trade.
- Evidence: authors, year, which market and years. Write "none that I know" rather than name a paper that you are not sure of.
- What you expect after 6 months, in percent, and how likely it is to pass, from 0 to 100%.
Do not use what you remember of how single stocks or years turned out. Put the best first. Two good ideas are better than four.

=== THE FORM OF THE ANSWER ===
Plain text without tables. First, for the owner, who is no expert: 5 to 7 short lines in simple Hebrew, each on a line of its own. What you propose, why, and what you would do first. No technical terms and no English words but names.
Then a line with nothing but =====
Then the parts A to F in English, up to 1,500 words together."""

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
