"""
Alpaca Markets Service
- Market data: reliable US stock prices via Alpaca Data API (free IEX feed)
- Paper trading: auto-execute recommendations on Alpaca paper account
  Set ALPACA_API_KEY + ALPACA_API_SECRET in Railway to enable.
  Set ALPACA_PAPER=true (default) for paper trading.
"""
import asyncio
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple
import structlog
import httpx

from app.core.config import settings

logger = structlog.get_logger(__name__)

PAPER_BASE = "https://paper-api.alpaca.markets/v2"
LIVE_BASE  = "https://api.alpaca.markets/v2"
DATA_BASE  = "https://data.alpaca.markets/v2"


class AlpacaService:
    """Alpaca for US market data and paper trading. Uses plain httpx — no SDK needed."""

    def _headers(self) -> Optional[Dict[str, str]]:
        key = settings.ALPACA_API_KEY
        secret = settings.ALPACA_API_SECRET
        if not key or not secret or key.startswith("your_"):
            return None
        return {
            "APCA-API-KEY-ID": key,
            "APCA-API-SECRET-KEY": secret,
            "accept": "application/json",
            "content-type": "application/json",
        }

    def _trade_base(self) -> str:
        return PAPER_BASE if settings.ALPACA_PAPER else LIVE_BASE

    # ── Market Data ──────────────────────────────────────────────────────────

    async def get_snapshot(self, symbol: str) -> Optional[Dict[str, Any]]:
        """
        Fetch latest price snapshot from Alpaca Data API.
        Returns dict with price/volume/OHLCV, or None if unavailable.
        """
        headers = self._headers()
        if not headers:
            return None
        try:
            async with httpx.AsyncClient(timeout=10, headers=headers) as client:
                resp = await client.get(f"{DATA_BASE}/stocks/{symbol}/snapshot")
                if resp.status_code != 200:
                    logger.debug("Alpaca snapshot failed", symbol=symbol, status=resp.status_code)
                    return None
                data = resp.json()
                lt = data.get("latestTrade", {})
                lq = data.get("latestQuote", {})
                bar = data.get("dailyBar", {})
                prev_bar = data.get("prevDailyBar", {})
                return {
                    "price":          float(lt.get("p") or bar.get("c") or 0),
                    "previous_close": float(prev_bar.get("c") or 0),
                    "volume":         int(bar.get("v") or 0),
                    "open":           float(bar.get("o") or 0),
                    "high":           float(bar.get("h") or 0),
                    "low":            float(bar.get("l") or 0),
                    "bid":            float(lq.get("bp") or 0),
                    "ask":            float(lq.get("ap") or 0),
                }
        except Exception as e:
            logger.debug("Alpaca snapshot error", symbol=symbol, error=str(e))
            return None

    async def get_historical_bars(self, symbol: str, timeframe: str = "1Day",
                                   limit: int = 200) -> Optional[List[Dict]]:
        """Fetch historical OHLCV bars for technical analysis."""
        headers = self._headers()
        if not headers:
            return None
        try:
            async with httpx.AsyncClient(timeout=15, headers=headers) as client:
                resp = await client.get(
                    f"{DATA_BASE}/stocks/{symbol}/bars",
                    params={"timeframe": timeframe, "limit": limit, "sort": "asc"},
                )
                if resp.status_code != 200:
                    return None
                data = resp.json()
                bars = data.get("bars", [])
                return [
                    {
                        "date":   b["t"][:10],
                        "open":   b["o"], "high": b["h"],
                        "low":    b["l"], "close": b["c"],
                        "volume": b["v"],
                    }
                    for b in bars
                ]
        except Exception as e:
            logger.debug("Alpaca bars error", symbol=symbol, error=str(e))
            return None

    async def get_company_name(self, symbol: str) -> Optional[str]:
        """The listing's name ("SpaceX ... Common Stock" → "SpaceX ..."), or None."""
        import re
        headers = self._headers()
        if not headers:
            return None
        try:
            async with httpx.AsyncClient(timeout=10, headers=headers) as client:
                for base in (PAPER_BASE, LIVE_BASE):
                    resp = await client.get(f"{base}/assets/{symbol.replace('-', '.')}")
                    if resp.status_code == 200:
                        name = (resp.json().get("name") or "").strip()
                        return re.sub(r",?\s*(Class [A-Z]\s+)?(Common Stock|Ordinary Shares?).*$", "",
                                      name, flags=re.I).strip() or None
        except Exception as e:
            logger.debug("Alpaca asset name error", symbol=symbol, error=str(e))
        return None

    async def _actions(self, symbols: List[str], types: str, day, until=None) -> Dict[str, List[Dict[str, Any]]]:
        """What Alpaca calls corporate actions, of a day or up to another, by kind."""
        headers = self._headers()
        if not headers or not symbols:
            return {}
        names = [s.replace("-", ".") for s in symbols]
        out: Dict[str, List[Dict[str, Any]]] = {}
        async with httpx.AsyncClient(timeout=30, headers=headers) as client:
            for i in range(0, len(names), 100):
                token = None
                while True:
                    params = {"symbols": ",".join(names[i:i + 100]), "types": types,
                              "start": str(day), "end": str(until or day), "limit": 1000}
                    if token:
                        params["page_token"] = token
                    resp = await client.get(f"{DATA_BASE[:-3]}/v1/corporate-actions", params=params)
                    if resp.status_code != 200:
                        logger.warning("Alpaca corporate actions non-200", types=types, status=resp.status_code, body=resp.text[:160])
                        return out
                    body = resp.json()
                    for kind, found in (body.get("corporate_actions") or {}).items():
                        out.setdefault(kind, []).extend(found or [])
                    token = body.get("next_page_token")
                    if not token:
                        break
        return out

    async def get_splits(self, symbols: List[str], day) -> Dict[str, float]:
        """Splits taking effect on a day → {symbol: new shares per old one}."""
        spelled = {s.replace("-", "."): s for s in symbols}
        actions = await self._actions(symbols, "forward_split,reverse_split", day)
        out: Dict[str, float] = {}
        for a in (actions.get("forward_splits") or []) + (actions.get("reverse_splits") or []):
            new, old = float(a.get("new_rate") or 0), float(a.get("old_rate") or 0)
            if a.get("ex_date") == str(day) and new > 0 and old > 0 and new != old and a.get("symbol") in spelled:
                out[spelled[a["symbol"]]] = new / old
        return out

    async def get_spinoffs(self, symbols: List[str], day) -> set:
        """Companies that hand a part of themselves to their shareholders on
        a day. The price falls by what that part is worth, and nobody lost."""
        spelled = {s.replace("-", "."): s for s in symbols}
        actions = await self._actions(symbols, "spin_off", day)
        return {spelled[a["source_symbol"]] for a in actions.get("spin_offs") or []
                if a.get("ex_date") == str(day) and a.get("source_symbol") in spelled}

    async def fate(self, symbol: str, last: str, today: str) -> Tuple[Optional[str], Optional[str]]:
        """What became of a stock that has not traded since its `last` day:
        ("renamed", its new ticker), ("bought", None), ("stopped", None) for one
        that was struck off, or (None, None) when nobody says."""
        name = symbol.replace("-", ".")
        actions = await self._actions([symbol], "name_change,cash_merger,stock_merger,stock_and_cash_merger,worthless_removal", last,
                                      date.fromisoformat(today) + timedelta(days=5))
        for a in actions.get("name_changes") or []:
            if a.get("old_symbol") == name and a.get("new_symbol") not in (None, "", name):
                return "renamed", str(a["new_symbol"]).replace(".", "-")
        if any(a.get("acquiree_symbol") == name for kind in ("cash_mergers", "stock_mergers", "stock_and_cash_mergers") for a in actions.get(kind) or []):
            return "bought", None
        return ("stopped", None) if any(a.get("symbol") == name for a in actions.get("worthless_removals") or []) else (None, None)

    async def get_bars_multi(
        self, symbols: List[str], timeframe: str = "1Day", days: int = 200, adjustment: str = "split",
        asof: Optional[str] = None,
    ) -> Dict[str, List[Dict]]:
        """Daily bars for MANY symbols per request → {symbol: [bars]}.

        Alpaca's /v2/stocks/bars takes a symbol list, so a ~900-name universe
        costs a handful of paginated requests instead of one per symbol. This
        is the direct replacement for the bulk Yahoo download, which is
        rate-limited to the point of returning nothing from cloud IPs.

        `asof`: the day on which the tickers named these companies, for one
        that was renamed or taken off the market since.
        """
        headers = self._headers()
        if not headers or not symbols:
            return {}

        # The universe stores Yahoo-style class shares (BRK-B, BF-B); Alpaca
        # wants BRK.B. Without translating, every dual-class ticker silently
        # returns no bars. Results are mapped back to the caller's spelling.
        to_alpaca = {s: s.replace("-", ".") if "-" in s else s for s in symbols}
        from_alpaca = {v: k for k, v in to_alpaca.items()}
        query_symbols = list(to_alpaca.values())

        start = (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%d")
        out: Dict[str, List[Dict]] = {}
        CHUNK = 200  # keep the query string well within limits

        async with httpx.AsyncClient(timeout=45, headers=headers) as client:
            for i in range(0, len(query_symbols), CHUNK):
                batch = query_symbols[i: i + CHUNK]
                page_token = None
                while True:
                    params = {
                        "symbols": ",".join(batch),
                        "timeframe": timeframe,
                        "start": start,
                        "limit": 10000,
                        "adjustment": adjustment,
                        "sort": "asc",
                    }
                    if asof:
                        params["asof"] = asof
                    if page_token:
                        params["page_token"] = page_token
                    try:
                        resp = await client.get(f"{DATA_BASE}/stocks/bars", params=params)
                        if resp.status_code in (400, 422) and len(batch) > 1 and not page_token:
                            # One ticker the feed does not know refuses them all.
                            names, half = [from_alpaca[b] for b in batch], len(batch) // 2
                            for part in (names[:half], names[half:]):
                                out.update(await self.get_bars_multi(part, timeframe, days, adjustment, asof))
                            break
                        if resp.status_code != 200:
                            logger.warning(
                                "Alpaca multi-bars non-200",
                                status=resp.status_code, body=resp.text[:160],
                            )
                            break
                        data = resp.json()
                    except Exception as e:
                        logger.warning("Alpaca multi-bars failed", error=str(e))
                        break

                    for sym, bars in (data.get("bars") or {}).items():
                        key = from_alpaca.get(sym, sym)
                        out.setdefault(key, []).extend(
                            {
                                "date":   b["t"][:10],
                                "open":   b["o"], "high": b["h"],
                                "low":    b["l"], "close": b["c"],
                                "volume": b["v"],
                            }
                            for b in bars
                        )

                    page_token = data.get("next_page_token")
                    if not page_token:
                        break

        logger.info(f"Alpaca multi-bars: {len(out)}/{len(symbols)} symbols returned data")
        return out

    async def get_snapshots_multi(self, symbols: List[str], feed: str = "iex") -> Dict[str, Dict[str, Any]]:
        """Alpaca's own snapshot of MANY symbols → {symbol: {latestTrade,
        latestQuote, minuteBar, dailyBar, prevDailyBar}}, prices as traded.

        `feed`: "iex" is live and sees one exchange, which is quiet before and
        after hours. "delayed_sip" sees all of them, fifteen minutes late.
        """
        headers = self._headers()
        if not headers or not symbols:
            return {}
        spelled = {s.replace("-", "."): s for s in symbols}
        names, out = list(spelled), {}
        async with httpx.AsyncClient(timeout=20, headers=headers) as client:
            for i in range(0, len(names), 200):
                batch = names[i:i + 200]
                try:
                    resp = await client.get(f"{DATA_BASE}/stocks/snapshots", params={"symbols": ",".join(batch), "feed": feed})
                    if resp.status_code in (400, 422) and len(batch) > 1:
                        # One ticker the feed does not know refuses them all.
                        half = len(batch) // 2
                        for part in (batch[:half], batch[half:]):
                            out.update(await self.get_snapshots_multi([spelled[b] for b in part], feed))
                        continue
                    if resp.status_code != 200:
                        logger.warning("Alpaca snapshots non-200", feed=feed, status=resp.status_code, body=resp.text[:160])
                        continue
                    body = resp.json()
                except Exception as e:
                    logger.warning("Alpaca snapshots failed", feed=feed, error=str(e)[:160])
                    continue
                out.update({spelled[k]: v for k, v in (body.get("snapshots") or body).items() if k in spelled and isinstance(v, dict)})
        return out

    # ── Paper Account ────────────────────────────────────────────────────────

    async def get_account(self) -> Optional[Dict[str, Any]]:
        """Get paper trading account equity and cash."""
        headers = self._headers()
        if not headers:
            return None
        try:
            async with httpx.AsyncClient(timeout=10, headers=headers) as client:
                resp = await client.get(f"{self._trade_base()}/account")
                if resp.status_code == 200:
                    d = resp.json()
                    return {
                        "equity":        float(d.get("equity") or 0),
                        "cash":          float(d.get("cash") or 0),
                        "buying_power":  float(d.get("buying_power") or 0),
                        "portfolio_value": float(d.get("portfolio_value") or 0),
                        "pnl":           float(d.get("equity", 0)) - float(d.get("last_equity", d.get("equity", 0))),
                        "status":        d.get("status"),
                        "paper":         settings.ALPACA_PAPER,
                    }
        except Exception as e:
            logger.debug("Alpaca account error", error=str(e))
        return None

    async def get_positions(self) -> List[Dict[str, Any]]:
        """Get open paper trading positions."""
        headers = self._headers()
        if not headers:
            return []
        try:
            async with httpx.AsyncClient(timeout=10, headers=headers) as client:
                resp = await client.get(f"{self._trade_base()}/positions")
                if resp.status_code == 200:
                    return [
                        {
                            "symbol":        p["symbol"],
                            "qty":           float(p["qty"]),
                            "side":          p["side"],
                            "avg_entry":     float(p["avg_entry_price"]),
                            "current_price": float(p["current_price"]),
                            "market_value":  float(p["market_value"]),
                            "unrealized_pl": float(p["unrealized_pl"]),
                            "unrealized_plpc": float(p["unrealized_plpc"]) * 100,
                        }
                        for p in resp.json()
                    ]
        except Exception as e:
            logger.debug("Alpaca positions error", error=str(e))
        return []

    async def get_closed_orders(self, limit: int = 50) -> List[Dict[str, Any]]:
        """Get recent filled orders for performance tracking."""
        headers = self._headers()
        if not headers:
            return []
        try:
            async with httpx.AsyncClient(timeout=10, headers=headers) as client:
                resp = await client.get(
                    f"{self._trade_base()}/orders",
                    params={"status": "filled", "limit": limit, "direction": "desc"},
                )
                if resp.status_code == 200:
                    return [
                        {
                            "symbol":     o["symbol"],
                            "side":       o["side"],
                            "qty":        float(o.get("filled_qty") or 0),
                            "price":      float(o.get("filled_avg_price") or 0),
                            "filled_at":  o.get("filled_at"),
                            "order_id":   o["id"],
                        }
                        for o in resp.json() if o.get("status") == "filled"
                    ]
        except Exception as e:
            logger.debug("Alpaca orders error", error=str(e))
        return []

    # ── Paper Trade Execution ────────────────────────────────────────────────

    async def place_paper_trade(
        self,
        symbol: str,
        side: str,           # "buy" or "sell"
        notional: float,     # dollar amount to trade
        recommendation_id: Optional[int] = None,
        confidence: float = 50.0,
    ) -> Optional[Dict[str, Any]]:
        """
        Place a paper trade order by dollar notional amount.
        Called automatically when Senior Committee approves a recommendation.
        Returns order dict or None on failure.
        """
        headers = self._headers()
        if not headers:
            return None

        if notional < 1:
            logger.debug("Alpaca paper trade skipped — notional too small", notional=notional)
            return None

        order_data = {
            "symbol":        symbol,
            "notional":      str(round(notional, 2)),
            "side":          side,
            "type":          "market",
            "time_in_force": "day",
            "client_order_id": f"ai-rec-{recommendation_id or 'manual'}-{int(datetime.now(timezone.utc).timestamp())}",
        }

        try:
            async with httpx.AsyncClient(timeout=15, headers=headers) as client:
                resp = await client.post(f"{self._trade_base()}/orders", json=order_data)
                if resp.status_code in (200, 201):
                    order = resp.json()
                    logger.info(
                        "Alpaca paper trade placed",
                        symbol=symbol, side=side, notional=notional,
                        order_id=order.get("id"), confidence=confidence,
                    )
                    return {
                        "order_id":   order.get("id"),
                        "symbol":     symbol,
                        "side":       side,
                        "notional":   notional,
                        "status":     order.get("status"),
                        "created_at": order.get("created_at"),
                        "paper":      settings.ALPACA_PAPER,
                    }
                else:
                    err = resp.json()
                    logger.warning(
                        "Alpaca paper trade failed",
                        symbol=symbol, side=side,
                        status=resp.status_code, error=err.get("message"),
                    )
        except Exception as e:
            logger.warning("Alpaca paper trade error", symbol=symbol, error=str(e))
        return None


_alpaca_service: Optional[AlpacaService] = None


def get_alpaca_service() -> AlpacaService:
    global _alpaca_service
    if _alpaca_service is None:
        _alpaca_service = AlpacaService()
    return _alpaca_service
