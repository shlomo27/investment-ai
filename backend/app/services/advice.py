"""Four AI models build a way of choosing stocks together. Only the owner sees it.

When the owner presses the button, each of the four models of the contest is
told what sixteen past years say about 900 companies, one half of the years at
a time, and writes a way of choosing in an exact language (rules_language.py).
In the round before this one they wrote their first ways; now each sees how all
of them did, and writes its last. The owner copies the answers out. The four
last ways are then made one by vote, outside of the system, and that one is run
on the half of the years that its authors were not told of. Nothing here
changes the list of 20 or what customers see.

  question  what everyone is asked, for one half of the years
  parted    an answer: the lines for the owner, and the rest. No network.
  ask       asks those who have not answered
  state     who answered what
"""
from __future__ import annotations

import asyncio
import json
import re
from datetime import datetime, timezone
from typing import Any, Dict, Optional, Tuple

import structlog

from app.services import contest, rules_language
from app.services.advice_lessons import LESSONS

logger = structlog.get_logger()

#: Another number asks anew.
ROUND = 3
ADVISERS = [p for p in contest.PLAYERS if p != contest.LEARNER]
HALVES = tuple(LESSONS)
KEEP = 200 * 86400
#: How long an interrupted round counts as going on.
ALIVE = 60
_KEY = f"investment_ai:advice:{ROUND}:"
_LOCK = _KEY + "asking"

_QUESTION = """You are one of four AI models, from four makers, that build an algorithm for choosing US stocks together. All four are given exactly this text and answer on their own. It is for the owner of a small service for private investors. No customer reads your answer.

=== THE GOAL ===
As much gain a year as can be had that will also come in years which nobody has seen yet, and few large losses. It chooses 10 to 20 stocks out of the 900 companies of the S&P 500 and the S&P MidCap 400, the same for every customer. Customers follow it by hand: they buy and hold for months to years, with a few changes a month at the most. Long only, no borrowing, no options.

=== HOW IT IS BUILT AND EXAMINED ===
Sixteen past years were cut into eight pairs of two years. Four pairs, A to D, not in the order of time, are there to learn from: every number below comes out of them alone. The other four are the exam, and you are told nothing about them.
1. In the first round each of the four wrote one to three algorithms. They were run on the pairs A to D: table 4 has them, without the names of their makers.
2. Now each of you, having seen how all of them did, writes one last algorithm.
3. A program makes one joint algorithm out of the four last ones. The four vote:
- A company's place is its place by the average of its places in the four.
- It may be bought when at least three of the four would buy it, each by its own score and its own conditions.
- It is sold when at least three of the four would sell it. Whoever has no score in one of them counts there as sold.
- The weights and the invested part are averages. The numbers, such as how many stocks, are medians.
4. The joint one is run once on the four pairs of the exam.
Do not try to guess which years these are, and use nothing that you remember of single stocks, sectors or years. It would make your algorithm look good here and fail in the exam.
What such exams have taught:
- Over four pairs, the gain a year of one list less that of another has a standard error of 1 to 1.5 points. Some 600 lists were run for the tables below, so the best of them looks 3 points or more better than it is.
- What was best in the tables will hardly be best in the exam. What has a reason, worked in most of the eight years and not only in one or two of them, and still works when its limits are moved a little, has a chance.
- Every further part of an algorithm is one more thing that may have worked by luck.

=== THE LANGUAGE ===
An algorithm is a JSON object. A program reads it, and takes nothing but what is described here.
"name": a few words in English
"score": a number. The companies of each index by themselves are put in order by it. "place" is a company's place in that order, from 0 to 1, where 1 has the highest score
"may_buy": a condition. Who may be bought
"sell": a condition. Who of those that are held is sold. Whoever has left both indexes, or has no score, is sold as well
"weight": a number. How much to hold of each, in proportion. "1" holds all alike
"invested": a number from 0 to 1. The part of the money that is in stocks. The rest earns the yield of three-month bills
"stocks": how many are held, 10 to 20
"sector_max": how many of them at most may be of one of the 11 sectors
"medium_max": how many of them at most may be of the S&P MidCap 400
"every": months from one look to the next: 1, 3, 6 or 12
"even": after how many months all are set to their weights again: 1, 3, 6, 12, or 0 for never. A multiple of "every"
"empty": "spread" when the money of places that nobody fills goes to the others, "cash" when it waits
"why": one or two sentences in English
The first four must be there. The defaults of the others are "1", "1", 20, 4, 20, 1, 6, "spread" and nothing. Where "every" is 12, "even" is 12 as well.
This is what happens on the evening of a look, with what was known on that evening. Whoever meets "sell" goes. Then the free places are filled from the top of one line of both indexes, in the order of place, with those that meet "may_buy", as far as sector_max and medium_max let them. Whoever was sold on that evening is not bought back on it. Everything is bought and sold at the next close, for 0.2% of the amount. New ones share the money that has become free.
Expressions are written as text. They are made of numbers, + - * /, < <= > >= ==, and, or, not, brackets, the names below, and these functions: min(a, b, ...), max(a, b, ...) and mean(a, b, ...), which leave out what is missing; abs(a); known(a), a condition, true when a is not missing; where(condition, a, b), which is a when the condition is true, and else b.
Arithmetic with something that is missing is missing. A comparison with something that is missing is not true.
At most {SCORE} names in the score, and {ALL} in the whole algorithm.
An example, which is THE LIST of table 3: {"name": "THE LIST", "score": "today", "may_buy": "place >= 0.5 and swing < 0.7", "sell": "place < 0.25"}

Names that are places from 0 to 1 among the companies of the same index on that evening. 1 has the most of it:
{FIGURES}
Names that are not places:
{STATES}
Names that are the same for all companies:
{MARKET}
Names of a stock that is held, only in "sell":
{OWN}
"place" cannot be in "score". "invested" is made of the names that are the same for all companies, and of no others.

=== WHAT THE LEARNING YEARS SAY ===
{LESSONS}

=== WHAT YOU ARE ASKED ===
1. Find out what carries the better algorithms of table 4 and what does not: their scores, their limits, or luck in one pair. Tables 5 to 8 are there for that.
2. Write one last algorithm. Take over what is better than what you would have written by yourself. It is one of four votes: a condition that only one of you writes decides nothing, and four times the same algorithm would be one opinion, not four. Where a sound reason leads you elsewhere than where most will go, follow it.
3. Say what you took over from which algorithm, and what you left out although it looks good, and why.
4. Say what you honestly expect of the joint algorithm in the exam: its gain a year less that of the S&P 500, and how many of 100 purchases lose 20% or more.

=== THE FORM OF THE ANSWER ===
First, for the owner, who is no expert: 4 to 6 short lines in simple Hebrew, each on a line of its own. Which stocks your last algorithm buys, when it sells them, and why that should earn more. No technical terms and no English words but names.
Then a line with nothing but =====
Then one block of JSON with exactly one algorithm, and nothing else in it:
```json
{"ways": [{"name": "...", "score": "...", "may_buy": "...", "sell": "...", "why": "..."}]}
```
Then points 3 and 4 in English, up to 400 words together."""


def question(half: str) -> str:
    """What everyone is asked. `half`: which years they learn from."""
    told = lambda names: "\n".join(f"{n}: {what}" for n, what in names.items())
    out = _QUESTION
    for word, text in (("SCORE", str(rules_language.MOST_IN_SCORE)), ("ALL", str(rules_language.MOST_IN_ALL)), ("FIGURES", told(rules_language.FIGURES)), ("STATES", told(rules_language.STATES)),
                       ("MARKET", told(rules_language.MARKET)), ("OWN", told(rules_language.OWN)), ("LESSONS", LESSONS[half])):
        out = out.replace("{" + word + "}", text)
    return out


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


def _problem(said: str) -> Optional[str]:
    """Why no way of choosing can be read out of an answer. None: it can."""
    try:
        rules_language.ways(said, most=1)
    except rules_language.Wrong as exc:
        return str(exc)[:300]
    return None


async def _one(r, player: str, half: str) -> None:
    """One model, one half of the years. What cannot be read is asked for once
    more, and kept as it is when that does not help: it can be put right by hand.
    `before`: why its first model did not answer, when it was its second."""
    wrong = failed = None
    for model in contest.PLAYERS[player][1]:
        prompt, usd, got = question(half), 0.0, None
        for _ in range(2):
            try:
                said, cost = await contest.ask(player, model, prompt, "advice")
                if not said.strip():
                    raise contest.NoAnswer("its answer was empty")
            except Exception as exc:   # refused, unknown, down or cut short. Its other model may still answer.
                wrong = f"{model}: {contest._plain(exc)}"[:300]
                logger.warning("[advice] no answer", adviser=player, half=half, model=model, kind=type(exc).__name__, error=str(exc)[:300])
                break
            usd += cost
            got = {"said": said.strip(), "problem": _problem(said)}
            if got["problem"] is None:
                break
            logger.warning("[advice] a way that cannot be read", adviser=player, half=half, model=model, problem=got["problem"])
            prompt = f"{question(half)}\n\n=== YOU HAVE ANSWERED ===\n{said.strip()}\n\n=== WHAT IS WRONG WITH IT ===\nThe program cannot read it: {got['problem']}. Write the whole answer again in the same form, with this put right."
        if got:
            await r.set(f"{_KEY}said:{player}:{half}", json.dumps({"model": model, "usd": round(usd, 4), "at": datetime.now(timezone.utc).isoformat(), "before": failed, **got}, ensure_ascii=False), ex=KEEP)
            logger.info("[advice] answered", adviser=player, half=half, model=model, usd=round(usd, 3))
            return
        failed = wrong
    await r.set(f"{_KEY}wrong:{player}:{half}", wrong or "no answer", ex=KEEP)


async def ask() -> None:
    """Asks those who have not answered in this round, all at once. Nobody is
    paid twice for the same question. Does nothing while it is going on."""
    r = _redis()
    beat = None
    try:
        todo = [(x["key"], h) for x in (await state())["advisers"] if x["can"] for h in x["left"]]
        if not todo or not await r.set(_LOCK, json.dumps(todo), nx=True, ex=ALIVE):
            return

        async def alive() -> None:
            """A server that is replaced meanwhile must not look busy for long."""
            while True:
                await asyncio.sleep(ALIVE / 3)
                await r.expire(_LOCK, ALIVE)
        beat = asyncio.create_task(alive())
        await r.delete(*(f"{_KEY}wrong:{p}:{h}" for p, h in todo))
        await asyncio.gather(*(_one(r, p, h) for p, h in todo))
    finally:
        if beat:
            beat.cancel()
            await r.delete(_LOCK)
        await r.aclose()


async def state() -> Dict[str, Any]:
    """Everyone: what they said of each half, what is left, and whether they can
    be asked. `why`: "no key", "budget", or what went wrong last time."""
    from app.workers.cost_guard import budget_exceeded
    every = [(p, h) for p in ADVISERS for h in HALVES]
    r = _redis()
    try:
        thinking = {tuple(x) for x in json.loads(await r.get(_LOCK) or "[]")}
        said = {k: json.loads(x) for k, x in zip(every, await r.mget([f"{_KEY}said:{p}:{h}" for p, h in every])) if x}
        wrong = dict(zip(every, await r.mget([f"{_KEY}wrong:{p}:{h}" for p, h in every])))
    finally:
        await r.aclose()
    spent = await budget_exceeded()
    out = []
    for p in ADVISERS:
        left = [h for h in HALVES if (p, h) not in said]
        x = {"key": p, "name": contest.PLAYERS[p][0], "left": left, "thinking": any((p, h) in thinking and not wrong[p, h] for h in left), "can": False, "why": None, "answers": []}
        for h in HALVES:
            if (p, h) in said:
                owner, rest = parted(said[p, h]["said"])
                x["answers"].append({"half": h, "owner": owner, "rest": rest, **{k: said[p, h][k] for k in ("model", "usd", "at", "problem", "before")}})
        if left and not contest.key_of(p):
            x["why"] = "no key"
        elif left and spent:
            x["why"] = "budget"
        elif left:
            x.update(can=True, why=next((wrong[p, h] for h in left if wrong[p, h]), None))
        out.append(x)
    return {"asking": bool(thinking), "advisers": out}
