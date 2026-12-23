"""Daily prices via Yahoo Finance (yfinance): trade-date close (to estimate
price and shares) and adjusted closes (for performance since the trade)."""
import datetime as dt
import math

from .common import log, today


def yahoo_symbol(tk):
    return tk.replace(".", "-").replace("/", "-")


def fetch(tickers, start):
    """-> {ticker: {"dates": [...iso], "close": [...], "adj": [...]}}"""
    import yfinance as yf
    tickers = sorted(set(tickers))
    out = {}
    end = (today() + dt.timedelta(days=1)).isoformat()
    for i in range(0, len(tickers), 150):
        chunk = tickers[i:i + 150]
        syms = {yahoo_symbol(t): t for t in chunk}
        try:
            df = yf.download(list(syms), start=start.isoformat(), end=end, auto_adjust=False,
                             group_by="ticker", progress=False, threads=True)
        except Exception as e:  # noqa: BLE001
            log.warning("price chunk failed: %s", e)
            continue
        for sym, tk in syms.items():
            try:
                multi = getattr(df.columns, "nlevels", 1) > 1
                sub = df[sym] if multi else df
                sub = sub[["Close", "Adj Close"]].dropna()
            except Exception:  # noqa: BLE001
                continue
            if sub.empty:
                continue
            out[tk] = {
                "dates": [d.date().isoformat() for d in sub.index],
                "close": [float(x) for x in sub["Close"]],
                "adj": [float(x) for x in sub["Adj Close"]],
            }
    log.info("prices: %d/%d tickers resolved", len(out), len(tickers))
    return out


def on_or_before(series, date_iso):
    """Index of the last trading day on/before date_iso, or None."""
    lo, hi, ans = 0, len(series["dates"]) - 1, None
    while lo <= hi:
        mid = (lo + hi) // 2
        if series["dates"][mid] <= date_iso:
            ans, lo = mid, mid + 1
        else:
            hi = mid - 1
    return ans


def enrich(trade, series):
    """Adds est_price, est_shares, last_price, last_date, perf (fraction)."""
    if not series or not trade.get("trade_date"):
        return
    i = on_or_before(series, trade["trade_date"])
    if i is None:
        return
    price = series["close"][i]
    last_adj, trade_adj = series["adj"][-1], series["adj"][i]
    if not price or math.isnan(price):
        return
    trade["est_price"] = round(price, 2)
    mid = trade.get("amount_mid")
    if trade.get("shares"):
        trade["est_shares"] = trade["shares"]
    elif mid:
        trade["est_shares"] = max(1, round(mid / price))
    trade["last_price"] = round(series["close"][-1], 2)
    trade["last_date"] = series["dates"][-1]
    if trade_adj:
        trade["perf"] = round(last_adj / trade_adj - 1, 4)


def window_stats(series, date_iso):
    """Price context for research: % move 30 days before and since the trade."""
    if not series:
        return {}
    i = on_or_before(series, date_iso)
    if i is None:
        return {}
    before = on_or_before(series, (dt.date.fromisoformat(date_iso) - dt.timedelta(days=30)).isoformat())
    out = {"close_on_trade_date": round(series["close"][i], 2),
           "latest_close": round(series["close"][-1], 2), "latest_date": series["dates"][-1],
           "pct_since_trade": round((series["adj"][-1] / series["adj"][i] - 1) * 100, 1)}
    if before is not None:
        out["pct_30d_before_trade"] = round((series["adj"][i] / series["adj"][before] - 1) * 100, 1)
    return out
