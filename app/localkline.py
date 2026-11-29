# -*- coding: utf-8 -*-
"""本地行情读取：只读项目自己的 SQLite（bt_daily / bt_min），不依赖 StockDB。

- 1d    <- bt_daily（2019 起，主板 3194 只）
- 1w/1M <- bt_daily 聚合
- 1m    <- bt_min（2025-01 起，回测用到的票）
- 5/15/30/60m <- bt_min 聚合
价格为入库时的口径（当前为不复权）。
"""
import datetime

from . import db

PERIODS = ("1d", "1w", "1M", "1m", "5m", "15m", "30m", "60m")


def _row_bars(rows, with_pct=True):
    bars = []
    prev = None
    for r in rows:
        c = float(r["close"] or 0)
        v = float(r["volume"] or 0)
        bars.append({
            "time": r["time"], "open": float(r["open"] or 0), "high": float(r["high"] or 0),
            "low": float(r["low"] or 0), "close": c, "volume": v,
            "amount": float(r.get("amount") or 0), "turnover": r.get("turnover"),
            "pct_chg": (round((c / prev - 1) * 100, 3) if (with_pct and prev) else None),
            "pre_close": prev,
        })
        if c:
            prev = c
    return bars


def daily(code, start=None, end=None, limit=None):
    sql = "SELECT trade_date AS time, open, high, low, close, volume FROM bt_daily WHERE code=?"
    args = [code]
    if start:
        sql += " AND trade_date>=?"
        args.append(start)
    if end:
        sql += " AND trade_date<=?"
        args.append(end)
    sql += " ORDER BY trade_date"
    rows = db.rows(sql, tuple(args))
    bars = _row_bars(rows)
    return bars[-limit:] if limit else bars


def _resample_daily(bars, period):
    out = []
    cur_key = None
    cur = None
    for b in bars:
        d = datetime.date.fromisoformat(b["time"][:10])
        key = ("%d-W%02d" % d.isocalendar()[:2]) if period == "1w" else b["time"][:7]
        if key != cur_key:
            if cur:
                out.append(cur)
            cur_key = key
            cur = dict(b)
        else:
            cur["high"] = max(cur["high"], b["high"])
            cur["low"] = min(cur["low"], b["low"])
            cur["close"] = b["close"]
            cur["volume"] += b["volume"]
            cur["amount"] += b["amount"]
    if cur:
        out.append(cur)
    return _row_bars([{"time": x["time"], "open": x["open"], "high": x["high"], "low": x["low"],
                       "close": x["close"], "volume": x["volume"], "amount": x["amount"],
                       "turnover": None} for x in out])


def minute(code, period="1m", start=None, end=None, limit=None):
    sql = "SELECT time, open, high, low, close, volume FROM bt_min WHERE code=?"
    args = [code]
    if start:
        sql += " AND substr(time,1,10)>=?"
        args.append(start)
    if end:
        sql += " AND substr(time,1,10)<=?"
        args.append(end)
    sql += " ORDER BY time"
    rows = db.rows(sql, tuple(args))
    bars = _row_bars(rows)
    if period != "1m" and bars:
        step = {"5m": 5, "15m": 15, "30m": 30, "60m": 60}[period]
        out, cur, key0 = [], None, None
        for b in bars:
            t = b["time"]
            hh, mm = int(t[11:13]), int(t[14:16])
            k = (t[:10], (hh * 60 + mm - 570) // step)
            if k != key0:
                if cur:
                    out.append(cur)
                key0 = k
                cur = dict(b)
            else:
                cur["high"] = max(cur["high"], b["high"])
                cur["low"] = min(cur["low"], b["low"])
                cur["close"] = b["close"]
                cur["volume"] += b["volume"]
        if cur:
            out.append(cur)
        bars = _row_bars([{"time": x["time"], "open": x["open"], "high": x["high"], "low": x["low"],
                           "close": x["close"], "volume": x["volume"], "amount": 0,
                           "turnover": None} for x in out])
    return bars[-limit:] if limit else bars


def bars(code, period="1d", limit=240, start=None, end=None):
    if period not in PERIODS:
        return []
    if period in ("1d", "1w", "1M"):
        d = daily(code, start, end)
        if period != "1d":
            d = _resample_daily(d, period)
        return d[-limit:] if limit else d
    return minute(code, period, start, end, limit)


def coverage():
    return {
        "daily": db.one("SELECT COUNT(*) n, COUNT(DISTINCT code) c, MIN(trade_date) a, MAX(trade_date) b FROM bt_daily"),
        "minute": db.one("SELECT COUNT(*) n, COUNT(DISTINCT code) c, MIN(substr(time,1,10)) a, MAX(substr(time,1,10)) b FROM bt_min"),
    }
