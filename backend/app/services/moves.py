"""
When a stock moves far more than it usually does, and how it is told.

The move is measured from the last close, before, during and after the
session, so that every hour from one close to the next has the same starting
point. It is unusual at four times the stock's own average day and 4% at
least, and it has to be the stock: the same again after the move of the whole
market is taken off.

A single odd trade before or after hours can look like a jump. On two months
of five-minute prices of 77 stocks (October to December 2026), 56 of the 88
jumps seen there at one look were gone at the next opening, and 3 of 26 when
the move had to hold for fifteen minutes. In the session, one that held for a
few minutes was never gone within twenty. So a move is told only once it
holds. That made about four alerts a month for someone with ten stocks.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
from functools import lru_cache
from typing import Any, Dict, FrozenSet, List, Optional
from zoneinfo import ZoneInfo

from dateutil.easter import easter

NY = ZoneInfo("America/New_York")
TIMES = 4.0
LEAST = 0.04
#: Enough to be the last alert of someone's day.
BIG_TIMES, BIG = 6.0, 0.10
#: Days that make a stock's average day.
DAYS = 60
#: By part of the day: how long a move must hold, on how many different
#: trades, and how old the last trade may be.
HOLDS = {"in": (timedelta(minutes=4), 2, timedelta(minutes=25)),
         "before": (timedelta(minutes=15), 3, timedelta(minutes=45)),
         "after": (timedelta(minutes=15), 3, timedelta(minutes=45))}


@lru_cache(maxsize=16)
def holidays(year: int) -> FrozenSet[date]:
    """The weekdays on which New York does not trade, by the exchange's rules.
    A day of mourning, which comes once in some years, is not among them."""
    def nth(month: int, weekday: int, n: int) -> date:
        """The n-th Monday of a month, for a `weekday` of 0."""
        first = date(year, month, 1)
        return first + timedelta(days=(weekday - first.weekday()) % 7 + 7 * (n - 1))

    def kept(month: int, day: int) -> date:
        """On a Saturday it is kept on the Friday before, and on a Sunday on
        the Monday after."""
        on = date(year, month, day)
        return on + timedelta(days={5: -1, 6: 1}.get(on.weekday(), 0))
    memorial = date(year, 5, 31) - timedelta(days=date(year, 5, 31).weekday())
    days = {nth(1, 0, 3), nth(2, 0, 3), easter(year) - timedelta(days=2), memorial, kept(6, 19), kept(7, 4), nth(9, 0, 1), nth(11, 3, 4), kept(12, 25)}
    if date(year, 1, 1).weekday() != 5:    # New Year's on a Saturday is not made up for
        days.add(kept(1, 1))
    return frozenset(days)


def closes_at(day: date) -> int:
    """The minute of the day at which the session ends, in New York: 13:00 on
    the day after Thanksgiving, and on the eves of Christmas and of the Fourth
    of July when they are Monday to Thursday."""
    eve = (day.month, day.day) in ((7, 3), (12, 24)) and day.weekday() < 4
    after_thanksgiving = day.month == 11 and day.weekday() == 4 and 23 <= day.day <= 29
    return 780 if eve or after_thanksgiving else 960


def part_of_day(now: datetime) -> Optional[str]:
    """before, in or after the session, or None when nothing trades. After
    the close only from twenty minutes past it, when its price is known to
    everyone."""
    ny = now.astimezone(NY)
    minute, close = ny.hour * 60 + ny.minute, closes_at(ny.date())
    if ny.weekday() >= 5 or ny.date() in holidays(ny.year):
        return None
    return "before" if 240 <= minute < 570 else "in" if 570 <= minute < close else "after" if close + 20 <= minute < close + 240 else None


def like_a_split(move: float) -> bool:
    """A price that is a half, a third, a quarter... of the one before, or a
    whole number of times it, can be a split that nobody announced to us."""
    if move <= -1:
        return False
    ratio = 1 + move if move > 0 else 1 / (1 + move)
    return any(abs(ratio / whole - 1) < 0.04 for whole in (*(() if move > 0 else (1.5,)), *range(2, 31), 40, 50, 100))


def usual_day(closes: List[float]) -> Optional[float]:
    """How far the stock moves on an average day, up or down."""
    moves = [abs(b / a - 1) for a, b in zip(closes, closes[1:]) if a > 0 and b > 0][-DAYS:]
    return sum(moves) / len(moves) if len(moves) >= 20 else None


def _time(value: Any) -> Optional[datetime]:
    try:
        # Nine digits of a second, one more than Python reads.
        text = str(value).replace("Z", "+00:00")
        head, _, rest = text.partition(".")
        return datetime.fromisoformat(head + (rest[rest.index("+"):] if rest else "") if rest else text)
    except ValueError:
        return None


#: Trades at another price than the market's of that moment: at an average, at
#: an earlier price, out of order, or as part of another deal.
_NOT_NOW = set("BCGHMNPQRUVWZ479")


def look(snapshots: List[Optional[Dict[str, Any]]], now: datetime, part: str, split: float = 1.0) -> Optional[Dict[str, Any]]:
    """{"price", "traded": when, "close": the one before, "of": its date}, from
    the source with the later trade. None when there is no recent trade."""
    today = now.astimezone(NY).date().isoformat()
    trades, closes = [], []
    for place, snap in enumerate(snapshots):
        trade = (snap or {}).get("latestTrade") or {}
        when = _time(trade.get("t"))
        if when and trade.get("p") and not _NOT_NOW & set(trade.get("c") or []):
            trades.append((when, float(trade["p"])))
        for bar in ((snap or {}).get("dailyBar"), (snap or {}).get("prevDailyBar")):
            day = str((bar or {}).get("t") or "")[:10]
            if day and bar.get("c") and (day == today if part == "after" else day < today):
                closes.append((day, place, float(bar["c"])))
    if not trades or not closes:
        return None
    when, price = max(trades)
    if now - when > HOLDS[part][2]:
        return None
    # The later source is the one that sees every exchange.
    day, _, close = max(closes)
    # On the morning of a split the close before it is still in old shares.
    return {"price": price, "traded": when.isoformat(), "close": close / (1.0 if part == "after" else split), "of": day}


def unusual(price: float, close: float, usual: Optional[float], market: float) -> Optional[Dict[str, float]]:
    """{"move", "times"} when it is."""
    if not usual or price <= 0 or close <= 0:
        return None
    move = price / close - 1
    own = move - market
    line = max(TIMES * usual, LEAST)
    if abs(move) < line or abs(own) < line or move * own <= 0:
        return None
    return {"move": move, "times": abs(move) / usual}


def is_big(move: float, times: float) -> bool:
    return times >= BIG_TIMES or abs(move) >= BIG


def holds(pending: Optional[Dict[str, Any]], seen: Dict[str, Any], up: bool, now: datetime, part: str) -> tuple[Dict[str, Any], bool]:
    """Add a look to what is waiting. → (what waits now, whether to tell)."""
    if not pending or pending["up"] != up or pending["of"] != seen["of"]:
        pending = {"up": up, "of": seen["of"], "since": now.isoformat(), "trades": []}
    trades = sorted({*pending["trades"], seen["traded"]})[-5:]
    pending = {**pending, "trades": trades}
    long, many, _ = HOLDS[part]
    return pending, now - datetime.fromisoformat(pending["since"]) >= long and len(trades) >= many


def already_told(told: Optional[Dict[str, Any]], of: str, move: float) -> bool:
    """The same move from the same close. It is told again when it doubles, or
    when the stock turns and goes as far the other way."""
    return bool(told and told["of"] == of and told["move"] * move > 0 and abs(move) < 2 * abs(told["move"]))


# ── the words ────────────────────────────────────────────────────────────────
# Said without what to do about it: a move is a fact, and no test found that
# it knows what comes next.

SAY: Dict[str, Dict[str, str]] = {
    "en": {"up": "📈 {s}: up {p}% {when}, about {n} times a usual day", "down": "📉 {s}: down {p}% {when}, about {n} times a usual day",
           "in": "today", "before": "before the open", "after": "after the close", "why": "Reported: {text}",
           "none": "We have not found a report that explains it yet.",
           "market_up": "The whole market is up too: S&P 500 {m}%.", "market_down": "The whole market is down too: S&P 500 {m}%."},
    "he": {"up": "📈 {s}: עלתה {p}% {when}, בערך פי {n} מיום רגיל", "down": "📉 {s}: ירדה {p}% {when}, בערך פי {n} מיום רגיל",
           "in": "היום", "before": "לפני הפתיחה", "after": "אחרי הסגירה", "why": "פורסם: {text}",
           "none": "עוד לא מצאנו דיווח שמסביר את זה.",
           "market_up": "גם השוק כולו עלה: S&P 500 ב־{m}%.", "market_down": "גם השוק כולו ירד: S&P 500 ב־{m}%."},
    "de": {"up": "📈 {s}: {p} % im Plus {when}, etwa das {n}-Fache eines normalen Tages", "down": "📉 {s}: {p} % im Minus {when}, etwa das {n}-Fache eines normalen Tages",
           "in": "heute", "before": "vor Börsenbeginn", "after": "nach Börsenschluss", "why": "Berichtet wird: {text}",
           "none": "Einen Bericht, der das erklärt, haben wir noch nicht gefunden.",
           "market_up": "Auch der Gesamtmarkt steigt: S&P 500 um {m} %.", "market_down": "Auch der Gesamtmarkt fällt: S&P 500 um {m} %."},
    "es": {"up": "📈 {s}: sube un {p} % {when}, unas {n} veces un día normal", "down": "📉 {s}: baja un {p} % {when}, unas {n} veces un día normal",
           "in": "hoy", "before": "antes de la apertura", "after": "tras el cierre", "why": "Se ha publicado: {text}",
           "none": "Aún no hemos encontrado una noticia que lo explique.",
           "market_up": "También sube todo el mercado: el S&P 500, un {m} %.", "market_down": "También baja todo el mercado: el S&P 500, un {m} %."},
    "pt-BR": {"up": "📈 {s}: sobe {p}% {when}, cerca de {n} vezes um dia normal", "down": "📉 {s}: cai {p}% {when}, cerca de {n} vezes um dia normal",
              "in": "hoje", "before": "antes da abertura", "after": "após o fechamento", "why": "Foi noticiado: {text}",
              "none": "Ainda não encontramos uma notícia que explique isso.",
              "market_up": "O mercado todo também sobe: S&P 500, {m}%.", "market_down": "O mercado todo também cai: S&P 500, {m}%."},
    "fr": {"up": "📈 {s} : en hausse de {p} % {when}, environ {n} fois une journée normale", "down": "📉 {s} : en baisse de {p} % {when}, environ {n} fois une journée normale",
           "in": "aujourd'hui", "before": "avant l'ouverture", "after": "après la clôture", "why": "On rapporte : {text}",
           "none": "Nous n'avons pas encore trouvé d'information qui l'explique.",
           "market_up": "Tout le marché monte aussi : S&P 500, {m} %.", "market_down": "Tout le marché baisse aussi : S&P 500, {m} %."},
    "ar": {"up": "📈 {s}: ارتفع {p}% {when}، نحو {n} {x} يومه المعتاد", "down": "📉 {s}: انخفض {p}% {when}، نحو {n} {x} يومه المعتاد",
           "in": "اليوم", "before": "قبل الافتتاح", "after": "بعد الإغلاق", "why": "ورد في الأخبار: {text}",
           "none": "لم نجد بعد خبرًا يفسر ذلك.",
           "market_up": "السوق كله مرتفع أيضًا: S&P 500 بنسبة {m}%.", "market_down": "السوق كله منخفض أيضًا: S&P 500 بنسبة {m}%."},
    "it": {"up": "📈 {s}: in rialzo del {p}% {when}, circa {n} volte una giornata normale", "down": "📉 {s}: in calo del {p}% {when}, circa {n} volte una giornata normale",
           "in": "oggi", "before": "prima dell'apertura", "after": "dopo la chiusura", "why": "È stato riportato: {text}",
           "none": "Non abbiamo ancora trovato una notizia che lo spieghi.",
           "market_up": "Sale anche tutto il mercato: S&P 500, {m}%.", "market_down": "Scende anche tutto il mercato: S&P 500, {m}%."},
    "ko": {"up": "📈 {s}: {when} {p}% 상승, 평소 하루 움직임의 약 {n}배", "down": "📉 {s}: {when} {p}% 하락, 평소 하루 움직임의 약 {n}배",
           "in": "오늘", "before": "장 시작 전", "after": "장 마감 후", "why": "보도 내용: {text}",
           "none": "이유를 설명하는 보도는 아직 찾지 못했습니다.",
           "market_up": "시장 전체도 상승 중입니다: S&P 500 {m}%.", "market_down": "시장 전체도 하락 중입니다: S&P 500 {m}%."},
    "ja": {"up": "📈 {s}：{when}{p}%上昇、普段の1日の約{n}倍", "down": "📉 {s}：{when}{p}%下落、普段の1日の約{n}倍",
           "in": "今日", "before": "寄り付き前に", "after": "引け後に", "why": "報道：{text}",
           "none": "理由を説明する報道はまだ見つかっていません。",
           "market_up": "市場全体も上昇しています：S&P 500は{m}%。", "market_down": "市場全体も下落しています：S&P 500は{m}%。"},
}
_COMMA = {"de", "es", "pt-BR", "fr", "it"}
#: The market is mentioned when it moves this much itself, the same way.
MARKET_TOLD = 0.012


def _number(value: float, lang: str) -> str:
    text = f"{abs(value) * 100:.1f}"
    return text.replace(".", ",") if lang in _COMMA else text


def text(lang: str, symbol: str, move: float, times: float, part: str, market: float, why: Optional[str]) -> str:
    w, n = SAY.get(lang) or SAY["en"], int(times + 0.5)
    lines = [w["up" if move > 0 else "down"].format(s=symbol, p=_number(move, lang), when=w[part], n=n, x="أضعاف" if n <= 10 else "ضعف"),
             w["why"].format(text=why) if why else w["none"]]
    if abs(market) >= MARKET_TOLD and market * move > 0:
        lines.append(w["market_up" if market > 0 else "market_down"].format(m=_number(market, lang)))
    return "\n".join(lines)
