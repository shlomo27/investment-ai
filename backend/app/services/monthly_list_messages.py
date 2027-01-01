"""What customers are told about the List of 20, each thing once.

  announce   every hour: to whom it is daytime, a list that was chosen anew and
             a stock that was replaced
  update     in the first days of a month: how the list did in the month before

Only what happened. No message says what to do with a stock, or that the list
will do better than the market.
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

import structlog

from app.services import monthly_list as ml

logger = structlog.get_logger()

#: For each language: `first` list ever and a `later` one, title and text. What
#: `left` of the stocks that someone follows. One that was `replaced`, and why:
#: it `fell`, it is `gone` or the `owner` took it off. The `month` that ended.
SAY: Dict[str, Dict[str, Any]] = {
    "en": {
        "first": ("⭐ New: the List of 20", "20 large companies worth a look, with an explanation of each."),
        "later": ("⭐ The List of 20 was chosen anew", "{new} new on the list, {left} left it. With an explanation of each."),
        "left": "On your watchlist, no longer on the list: {names}.",
        "replaced": "🔁 A change on the List of 20",
        "fell": "{new} takes the place of {old}, which lost {pct}% in one day.",
        "gone": "{new} takes the place of {old}, which was bought or no longer trades.", "owner": "{new} takes the place of {old}.",
        "month": "📊 The List of 20 last month", "did": "The list: {ours}%. The S&P 500: {index}%.",
        "filed": ("One of the companies filed a report.", "{n} of the companies filed reports."), "marked": "Marked on the list: {names}."},
    "he": {
        "first": ("⭐ חדש: רשימת ה־20", "20 חברות גדולות ששווה לבדוק, עם הסבר על כל אחת."),
        "later": ("⭐ רשימת ה־20 נבחרה מחדש", "{new} חדשות ברשימה, {left} יצאו ממנה. עם הסבר על כל אחת."),
        "left": "במעקב שלך, וכבר לא ברשימה: {names}.",
        "replaced": "🔁 הוחלפה מניה ברשימת ה־20",
        "fell": "{new} נכנסה במקום {old}, שנפלה ב־{pct}% ביום אחד.",
        "gone": "{new} נכנסה במקום {old}, שנקנתה או הפסיקה להיסחר.", "owner": "{new} נכנסה במקום {old}.",
        "month": "📊 רשימת ה־20 בחודש שעבר", "did": "הרשימה: {ours}%. מדד S&P 500: {index}%.",
        "filed": ("אחת החברות פרסמה דוח.", "{n} מהחברות פרסמו דוחות."), "marked": "סומנו ברשימה: {names}."},
    "de": {
        "first": ("⭐ Neu: die 20er-Liste", "20 große Unternehmen, die einen Blick wert sind, mit einer Erklärung zu jedem."),
        "later": ("⭐ Die 20er-Liste wurde neu zusammengestellt", "{new} neu auf der Liste, {left} nicht mehr dabei. Mit einer Erklärung zu jedem Unternehmen."),
        "left": "Auf Ihrer Beobachtungsliste, nicht mehr dabei: {names}.",
        "replaced": "🔁 Ein Wechsel auf der 20er-Liste",
        "fell": "{new} ersetzt {old}: minus {pct} % an einem Tag.",
        "gone": "{new} ersetzt {old}: übernommen oder nicht mehr gehandelt.", "owner": "{new} ersetzt {old}.",
        "month": "📊 Die 20er-Liste im vergangenen Monat", "did": "Die Liste: {ours} %. Der S&P 500: {index} %.",
        "filed": ("Eines der Unternehmen hat einen Bericht vorgelegt.", "{n} der Unternehmen haben Berichte vorgelegt."), "marked": "Auf der Liste markiert: {names}."},
    "es": {
        "first": ("⭐ Nuevo: la Lista de 20", "20 grandes empresas que vale la pena mirar, con una explicación de cada una."),
        "later": ("⭐ La Lista de 20 se ha elegido de nuevo", "{new} nuevas en la lista, {left} salieron. Con una explicación de cada una."),
        "left": "En tu seguimiento, ya no están en la lista: {names}.",
        "replaced": "🔁 Un cambio en la Lista de 20",
        "fell": "{new} ocupa el lugar de {old}, que perdió un {pct} % en un día.",
        "gone": "{new} ocupa el lugar de {old}, que fue comprada o ya no cotiza.", "owner": "{new} ocupa el lugar de {old}.",
        "month": "📊 La Lista de 20 el mes pasado", "did": "La lista: {ours} %. El S&P 500: {index} %.",
        "filed": ("Una de las empresas presentó resultados.", "{n} de las empresas presentaron resultados."), "marked": "Marcadas en la lista: {names}."},
    "pt-BR": {
        "first": ("⭐ Novidade: a Lista das 20", "20 grandes empresas que vale a pena olhar, com uma explicação de cada uma."),
        "later": ("⭐ A Lista das 20 foi escolhida de novo", "{new} novas na lista, {left} saíram. Com uma explicação de cada uma."),
        "left": "No seu acompanhamento, já não estão na lista: {names}.",
        "replaced": "🔁 Uma troca na Lista das 20",
        "fell": "{new} entra no lugar de {old}, que perdeu {pct}% em um dia.",
        "gone": "{new} entra no lugar de {old}, que foi comprada ou não é mais negociada.", "owner": "{new} entra no lugar de {old}.",
        "month": "📊 A Lista das 20 no mês passado", "did": "A lista: {ours}%. O S&P 500: {index}%.",
        "filed": ("Uma das empresas divulgou resultados.", "{n} das empresas divulgaram resultados."), "marked": "Marcadas na lista: {names}."},
    "fr": {
        "first": ("⭐ Nouveau : la Liste des 20", "20 grandes entreprises à regarder de près, avec une explication pour chacune."),
        "later": ("⭐ La Liste des 20 a été choisie de nouveau", "{new} nouvelles dans la liste, {left} en sont sorties. Avec une explication pour chacune."),
        "left": "Dans votre suivi, plus dans la liste : {names}.",
        "replaced": "🔁 Un changement dans la Liste des 20",
        "fell": "{new} prend la place de {old}, qui a perdu {pct} % en un jour.",
        "gone": "{new} prend la place de {old}, rachetée ou retirée de la cote.", "owner": "{new} prend la place de {old}.",
        "month": "📊 La Liste des 20 le mois dernier", "did": "La liste : {ours} %. Le S&P 500 : {index} %.",
        "filed": ("Une des entreprises a publié ses résultats.", "{n} des entreprises ont publié leurs résultats."), "marked": "Signalées dans la liste : {names}."},
    "ar": {
        "first": ("⭐ جديد: قائمة الـ20", "20 شركة كبيرة تستحق النظر، مع شرح لكل واحدة."),
        "later": ("⭐ اختيرت قائمة الـ20 من جديد", "الجديدة في القائمة: {new}، والتي خرجت منها: {left}. مع شرح لكل واحدة."),
        "left": "في قائمة متابعتك ولم تعد في القائمة: {names}.",
        "replaced": "🔁 تغيير في قائمة الـ20",
        "fell": "حلّت {new} محل {old} التي خسرت {pct}% في يوم واحد.",
        "gone": "حلّت {new} محل {old} التي تم شراؤها أو لم تعد متداولة.", "owner": "حلّت {new} محل {old}.",
        "month": "📊 قائمة الـ20 في الشهر الماضي", "did": "القائمة: {ours}%. مؤشر S&P 500: {index}%.",
        "filed": ("نشرت إحدى الشركات تقريرها.", "عدد الشركات التي نشرت تقاريرها: {n}."), "marked": "وُضعت علامة في القائمة على: {names}."},
    "it": {
        "first": ("⭐ Novità: la Lista dei 20", "20 grandi aziende da guardare, con una spiegazione per ciascuna."),
        "later": ("⭐ La Lista dei 20 è stata scelta di nuovo", "{new} nuove nella lista, {left} uscite. Con una spiegazione per ciascuna."),
        "left": "Tra i titoli che segui, non più nella lista: {names}.",
        "replaced": "🔁 Un cambio nella Lista dei 20",
        "fell": "{new} prende il posto di {old}, che ha perso il {pct}% in un giorno.",
        "gone": "{new} prende il posto di {old}, acquistata o non più quotata.", "owner": "{new} prende il posto di {old}.",
        "month": "📊 La Lista dei 20 nel mese scorso", "did": "La lista: {ours}%. L'S&P 500: {index}%.",
        "filed": ("Una delle aziende ha pubblicato i risultati.", "{n} delle aziende hanno pubblicato i risultati."), "marked": "Segnalate nella lista: {names}."},
    "ko": {
        "first": ("⭐ 새로운 기능: 20종목 리스트", "살펴볼 만한 대기업 20곳, 회사마다 설명이 있습니다."),
        "later": ("⭐ 20종목 리스트를 새로 골랐습니다", "새로 {new}개, 빠진 종목 {left}개. 회사마다 설명이 있습니다."),
        "left": "관심 종목 중 리스트에서 빠진 종목: {names}.",
        "replaced": "🔁 20종목 리스트 변경",
        "fell": "{new}: 하루에 {pct}% 하락한 {old} 대신 들어왔습니다.",
        "gone": "{new}: 인수되었거나 거래가 중단된 {old} 대신 들어왔습니다.", "owner": "{new}: {old} 대신 들어왔습니다.",
        "month": "📊 지난달의 20종목 리스트", "did": "리스트: {ours}%. S&P 500: {index}%.",
        "filed": ("한 회사가 실적을 공시했습니다.", "{n}개 회사가 실적을 공시했습니다."), "marked": "리스트에 표시된 종목: {names}."},
    "ja": {
        "first": ("⭐ 新機能：20銘柄リスト", "注目したい大企業20社。それぞれに解説があります。"),
        "later": ("⭐ 20銘柄リストを選び直しました", "新しく{new}銘柄、外れたのは{left}銘柄。それぞれに解説があります。"),
        "left": "ウォッチリストのうち、リストから外れた銘柄：{names}。",
        "replaced": "🔁 20銘柄リストの入れ替え",
        "fell": "1日で{pct}%下落した{old}に代わり、{new}が入りました。",
        "gone": "買収されたか取引がなくなった{old}に代わり、{new}が入りました。", "owner": "{old}に代わり、{new}が入りました。",
        "month": "📊 先月の20銘柄リスト", "did": "リスト：{ours}%。S&P 500：{index}%。",
        "filed": ("1社が決算を発表しました。", "{n}社が決算を発表しました。"), "marked": "リストで印が付いた銘柄：{names}。"},
}
#: A list and a replacement are told for so many days, a month for as many.
DAYS = 4
MONTH_DAYS = 6


def _short(x: Dict[str, Any]) -> str:
    """Micron Technology (MU), without the class of its shares."""
    name = re.sub(r"\s*\(Class [A-C]\)", "", x.get("name") or "")
    return f"{name} ({x['symbol']})" if name else x["symbol"]


def of_change(lang: str, change: Any, old: Dict[str, Any]) -> Tuple[str, str]:
    say = SAY[lang]
    why = {"fell": "fell", "owner": "owner"}.get(change.reason, "gone")
    return say["replaced"], say[why].format(new=_short(change.stock), old=_short(old), pct=f"{abs((change.detail or {}).get('pct') or 0):.0f}")


def of_month(lang: str, month: Dict[str, Any], filed: int, marked: List[str]) -> Tuple[str, str]:
    # The mark, which is invisible, keeps a minus on the left of its number in
    # a line that runs from the right.
    mark = "\u200e" if lang in ("he", "ar") else ""
    say, signed = SAY[lang], lambda v: f"{mark}{v:+.1f}" if round(v, 1) else "0.0"
    text = [say["did"].format(ours=signed(month["ours"]), index=signed(month["index"]))]
    if filed:
        text.append(say["filed"][filed > 1].format(n=filed))
    if marked:
        text.append(say["marked"].format(names=", ".join(marked[:5])))
    return say["month"], ("" if lang == "ja" else " ").join(text)


async def _customers(db, now: datetime) -> List[Tuple[Any, str]]:
    """Those for whom it is daytime, each with their language."""
    from zoneinfo import ZoneInfo
    from sqlalchemy import select
    from app.db.models.user import User
    from app.workers.morning_brief import ZONES, _lang
    users = (await db.execute(select(User).where(User.is_active == True, User.is_onboarded == True))).scalars().all()  # noqa: E712
    return [(u, lang) for u in users for lang in [_lang(u.preferred_language)] if 8 <= now.astimezone(ZoneInfo(ZONES[lang])).hour < 20]


async def _send(db, r, user_id: int, lang: str, what: str, title: str, text: str, month: str) -> bool:
    """Once: `what` names it. A send that failed is tried again next hour."""
    from app.db.models.notification import NotificationType
    from app.services.notifications.service import NotificationService
    key = f"investment_ai:monthly_list:told:{what}:{user_id}"
    if not await r.set(key, "1", ex=60 * 86400, nx=True):
        return False
    done = await NotificationService().send_notification(
        user_id=user_id, recommendation_id=None, db=db, notification_type=NotificationType.ALERT,
        internal_detail={"trigger": "MONTHLY_LIST", "trigger_type": "MONTHLY_LIST", "month": month, "localized": True},
        title=f"{title}\n{text}", localized=True, external_message=text)
    if not done:
        await r.delete(key)
    return bool(done)


def _utc(x: datetime) -> datetime:
    return x if x.tzinfo else x.replace(tzinfo=timezone.utc)


async def announce(now: Optional[datetime] = None) -> int:
    """A list that was chosen anew, and what was replaced in it since, to every
    customer who sees it. Returns how many messages went out."""
    import redis.asyncio as aioredis
    from sqlalchemy import select
    from app.core.config import settings
    from app.core.database import AsyncSessionLocal
    from app.core.entitlements import entitlements_for
    from app.db.models.watchlist import Watchlist
    now = now or datetime.now(timezone.utc)
    sent = 0
    async with AsyncSessionLocal() as db:
        row = await ml.latest(db)
        if row is None or row.published_at is None:
            return 0
        month, stocks, opened = row.month, list(row.stocks), _utc(row.published_at)
        changes = [c for c in await ml.changes_of(db, month)]
        fresh = [c for c in changes if c.reason != "renamed" and now - max(_utc(c.created_at), opened) <= timedelta(days=DAYS) and _utc(c.created_at) >= opened]
        new_list = now - opened <= timedelta(days=DAYS)
        if not new_list and not fresh:
            return 0
        old, before = await ml._previous(db, month)
        was = {x["symbol"]: x for x in before} if old and old.published_at else {}
        here = {x["symbol"] for x in stocks}
        # Who stood where when each of them was replaced.
        news, standing = [], stocks
        for c in changes:
            k = next((i for i, x in enumerate(standing) if x["symbol"] == c.symbol), None)
            if k is not None and c in fresh:
                news.append((c.id, k, c, standing[k]))
            standing = ml.as_it_stands(standing, [c])
        left = sorted(set(was) - here)
        people = [(u.id, lang, entitlements_for(u).recommendation_limit) for u, lang in await _customers(db, now)]
        follows: Dict[int, List[str]] = {}
        for uid, symbol in (await db.execute(select(Watchlist.user_id, Watchlist.symbol).where(Watchlist.symbol.in_(left)).order_by(Watchlist.symbol))).all():
            follows.setdefault(uid, []).append(symbol)
        # Written now: a send that fails rolls back, and the rows are gone with it.
        said = {lang: {n: of_change(lang, c, x) for n, _, c, x in news} for lang in {lang for _, lang, _ in people}}
        places = [(n, k) for n, k, _, _ in news]
        r = aioredis.from_url(settings.REDIS_URL)
        try:
            for uid, lang, limit in people:
                if new_list:
                    head, text = SAY[lang]["later" if was else "first"]
                    text = text.format(new=len(here - set(was)), left=len(left))
                    if uid in follows:
                        text += " " + SAY[lang]["left"].format(names=", ".join(follows[uid][:5]))
                    sent += await _send(db, r, uid, lang, month, head, text, month)
                for n, k in places:
                    if limit is None or k < ml.FREE:
                        sent += await _send(db, r, uid, lang, f"change:{n}", *said[lang][n], month)
        finally:
            await r.aclose()
    if sent:
        logger.info("[monthly list] told", month=month, messages=sent)
    return sent


async def update(now: Optional[datetime] = None) -> int:
    """The month that ended, on a weekday of the first days of the next one.
    Not when the list was just chosen anew: that is told instead, and the
    numbers stand on the same screen. Returns how many were told."""
    import redis.asyncio as aioredis
    from app.core.config import settings
    from app.core.database import AsyncSessionLocal
    from app.core.entitlements import entitlements_for
    from app.db.models.monthly_list import MonthlyGrades
    from app.services import situation
    from app.services.duel import NoPrices
    now = now or datetime.now(timezone.utc)
    if now.day > MONTH_DAYS or now.weekday() > 4:
        return 0
    last = (now.date().replace(day=1) - timedelta(days=1)).isoformat()[:7]
    sent = 0
    async with AsyncSessionLocal() as db:
        row, stocks, _ = await ml.current(db, published=True)
        if row is None or row.rule != ml.RULE or now - _utc(row.published_at) <= timedelta(days=DAYS) or row.chosen_on.isoformat()[:7] >= last and row.month > last:
            return 0
        people = [(u.id, lang, entitlements_for(u).recommendation_limit) for u, lang in await _customers(db, now)]
        if not people:
            return 0
        kept = await db.get(MonthlyGrades, row.month)
        notes, month = (kept.filed if kept else {}) or {}, row.month
        try:
            did = next((m for m in (await ml.results(db))["months"] if m["month"] == last and m["closed"]), None)
        except NoPrices as exc:
            logger.info("[monthly list] the month is not counted yet", error=str(exc)[:120])
            return 0
        if did is None:
            return 0
        filed = sum(str((notes.get(x["symbol"]) or {}).get("day") or "")[:7] == last for x in stocks)
        stands = await situation.of([x["symbol"] for x in stocks])

        def marked(x: Dict[str, Any]) -> bool:
            fell = [f for f in (stands.get(x["symbol"]) or {}).get("falls") or [] if f["day"][:7] == last and f["day"] > (x.get("joined") or row_day)]
            weaker = x.get("weaker")
            return bool(fell) or bool(weaker) and weaker["day"][:7] == last
        row_day = row.chosen_on.isoformat()
        names = [(k, x["symbol"]) for k, x in enumerate(ml.as_of_now(stocks, notes)) if marked(x)]
        r = aioredis.from_url(settings.REDIS_URL)
        try:
            for uid, lang, limit in people:
                shown = [s for k, s in names if limit is None or k < ml.FREE]
                sent += await _send(db, r, uid, lang, f"month:{last}", *of_month(lang, did, filed, shown), month)
        finally:
            await r.aclose()
    if sent:
        logger.info("[monthly list] told of the month", month=last, people=sent)
    return sent


async def job_announce() -> None:
    for step in (announce, update):
        try:
            await step()
        except Exception as exc:
            logger.error("[monthly list] message failed", step=step.__name__, error=str(exc)[:200])
