# -*- coding: utf-8 -*-
"""多周期 K 线（本地兜底）：从 bt_daily / bt_min 取数并按周期聚合。

支持：1d / 1w / 1M / 1m / 5m / 15m / 30m / 60m
返回：[{date, open, high, low, close, volume}]，时间升序。
"""
import datetime

from . import db

MIN_PERIODS = {"5m": 5, "15m": 15, "30m": 30, "60m": 60}


def _norm(code):
    c = str(code).strip().upper()
    if "." in c:
        return c
    if c.startswith(("6", "5", "9")):
        return c + ".SH"
    if c.startswith(("4", "8")):
        return c + ".BJ"
    return c + ".SZ"


def _daily(code, start, end):
    sql = "SELECT trade_date t,open,high,low,close,volume FROM bt_daily WHERE code=?"
    args = [code]
    if start:
        sql += " AND trade_date>=?"
        args.append(start)
    if end:
        sql += " AND trade_date<=?"
        args.append(end)
    sql += " ORDER BY trade_date"
    return [{"date": r["t"], "open": r["open"], "high": r["high"], "low": r["low"],
             "close": r["close"], "volume": r["volume"] or 0} for r in db.rows(sql, tuple(args))]


def _minute(code, start, end):
    sql = "SELECT time t,open,high,low,close,volume FROM bt_min WHERE code=?"
    args = [code]
    if start:
        sql += " AND time>=?"
        args.append(start + " 00:00")
    if end:
        sql += " AND time<=?"
        args.append(end + " 23:59")
    sql += " ORDER BY time"
    return [{"date": r["t"], "open": r["open"], "high": r["high"], "low": r["low"],
             "close": r["close"], "volume": r["volume"] or 0} for r in db.rows(sql, tuple(args))]


def _agg(bars, keyfn, label_last=True):
    out = []
    cur = None
    for b in bars:
        k = keyfn(b["date"])
        if cur is None or cur["_k"] != k:
            if cur:
                out.append(cur)
            cur = {"_k": k, "date": b["date"], "open": b["open"], "high": b["high"],
                   "low": b["low"], "close": b["close"], "volume": b["volume"]}
        else:
            cur["high"] = max(cur["high"], b["high"])
            cur["low"] = min(cur["low"], b["low"])
            cur["close"] = b["close"]
            cur["volume"] += b["volume"]
            if label_last:
                cur["date"] = b["date"]
    if cur:
        out.append(cur)
    for x in out:
        x.pop("_k", None)
    return out


def _week(d):
    y, m, dd = (int(x) for x in d[:10].split("-"))
    iso = datetime.date(y, m, dd).isocalendar()
    return "%04d-W%02d" % (iso[0], iso[1])


def _month(d):
    return d[:7]


def _minute_bucket(period):
    step = MIN_PERIODS[period]

    def key(t):
        # t = 'YYYY-MM-DD HH:MM'
        day, hm = t[:10], t[11:16]
        h, m = int(hm[:2]), int(hm[3:5])
        idx = (h * 60 + m - 570) // step      # 09:30 = 570
        return "%s#%d" % (day, idx)
    return key


def get(code, period="1d", start="", end="", limit=0):
    code = _norm(code)
    start = (start or "").replace("-", "-")
    end = (end or "").replace("-", "-")
    if period in ("1d", "1w", "1M"):
        bars = _daily(code, start, end)
        if period == "1w":
            bars = _agg(bars, _week)
        elif period == "1M":
            bars = _agg(bars, _month)
    elif period == "1m":
        bars = _minute(code, start, end)
    elif period in MIN_PERIODS:
        bars = _agg(_minute(code, start, end), _minute_bucket(period))
    else:
        bars = []
    if limit and len(bars) > int(limit):
        bars = bars[-int(limit):]
    return bars
