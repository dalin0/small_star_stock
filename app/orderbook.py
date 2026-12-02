# -*- coding: utf-8 -*-
"""五档盘口：池2（一进二）股票的买卖五档，数据来自新浪行情。"""
import datetime
import time

import requests

from . import db

_HEAD = {"Referer": "https://finance.sina.com.cn/", "User-Agent": "Mozilla/5.0"}
_CACHE = {"t": 0.0, "data": []}
TTL = 4


def _sym(code):
    c = code[:6]
    if c[0] == "6" or c.startswith(("5", "9")):
        return "sh" + c
    if c.startswith(("4", "8")):
        return "bj" + c
    return "sz" + c


def _parse(line):
    if '="' not in line:
        return None
    head, val = line.split('="', 1)
    sym = head.split("hq_str_")[-1]
    p = val.rstrip('";').split(",")
    if len(p) < 32:
        return None
    try:
        price = float(p[3] or 0)
        prev = float(p[2] or 0)
        op = float(p[1] or 0)
    except Exception:
        return None
    if prev <= 0:
        return None
    bids = []
    asks = []
    for i in range(5):
        try:
            bv = float(p[10 + i * 2] or 0) / 100.0
            bp = float(p[11 + i * 2] or 0)
            av = float(p[20 + i * 2] or 0) / 100.0
            ap = float(p[21 + i * 2] or 0)
        except Exception:
            bv = bp = av = ap = 0.0
        bids.append({"price": bp, "vol": bv})
        asks.append({"price": ap, "vol": av})
    up = round(prev * 1.1, 2)
    down = round(prev * 0.9, 2)
    seal = sum(b["vol"] * 100 for b in bids if b["price"] >= up - 0.005)
    return {
        "code": sym[2:] + (".SH" if sym.startswith("sh") else (".SZ" if sym.startswith("sz") else ".BJ")),
        "name": p[0],
        "price": round(price, 2),
        "prev_close": round(prev, 2),
        "open": round(op, 2) if op > 0 else None,
        "pct": round((price / prev - 1) * 100, 2) if price > 0 else None,
        "high": round(float(p[4] or 0), 2),
        "low": round(float(p[5] or 0), 2),
        "volume": float(p[8] or 0),
        "amount": float(p[9] or 0),
        "up": up, "down": down,
        "seal_amt": seal,
        "bids": bids, "asks": asks,
        "time": p[31] if len(p) > 31 else "",
    }


def fetch(codes):
    out = []
    for i in range(0, len(codes), 100):
        batch = codes[i:i + 100]
        url = "https://hq.sinajs.cn/list=" + ",".join(_sym(c) for c in batch)
        try:
            r = requests.get(url, headers=_HEAD, timeout=5, proxies={"http": None, "https": None})
            r.encoding = "gbk"
        except Exception:
            continue
        for line in r.text.splitlines():
            row = _parse(line)
            if row:
                out.append(row)
    return out


def snapshot(scope="yijiner", limit=40):
    now = time.time()
    if _CACHE["data"] and now - _CACHE["t"] < TTL and _CACHE.get("scope") == (scope, limit):
        return _CACHE["data"]
    d = (db.one("SELECT MAX(trade_date) d FROM pool") or {}).get("d")
    if not d:
        return []
    if scope == "pool1":
        rows = db.rows("SELECT code FROM pool WHERE trade_date=? AND pool_type='first_board' LIMIT ?", (d, limit))
    else:
        rows = db.rows("SELECT code FROM pool WHERE trade_date=? AND pool_type='yijiner' LIMIT ?", (d, limit))
    codes = [r["code"] for r in rows]
    data = fetch(codes)
    data.sort(key=lambda x: -(x.get("pct") or -99))
    _CACHE.update({"t": now, "data": data, "scope": (scope, limit)})
    return data
