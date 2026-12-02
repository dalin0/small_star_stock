# -*- coding: utf-8 -*-
"""腾讯行情源：日/周/月 K（含前复权/后复权）+ 分钟 K。

完全独立于 StockDB，用作第二数据源。
  日线：https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param=sh600000,day,,,320,qfq
  分钟：https://ifzq.gtimg.cn/appstock/app/kline/mkline?param=sh600000,m5,,320
"""
import json

import requests

_HEAD = {"User-Agent": "Mozilla/5.0", "Referer": "https://gu.qq.com/"}
_NO_PROXY = {"http": None, "https": None}
_MIN_MAP = {"1m": "m1", "5m": "m5", "15m": "m15", "30m": "m30", "60m": "m60"}
_DAY_MAP = {"1d": "day", "1w": "week", "1M": "month"}


def _sym(code):
    c = str(code).upper().replace(".SH", "").replace(".SZ", "").replace(".BJ", "")[:6]
    if c.startswith(("6", "5", "9")):
        return "sh" + c
    if c.startswith(("4", "8")):
        return "bj" + c
    return "sz" + c


def _full(code):
    s = _sym(code)
    return s[2:] + (".SH" if s.startswith("sh") else (".SZ" if s.startswith("sz") else ".BJ"))


def _num(v):
    try:
        return float(v)
    except Exception:
        return 0.0


def daily(code, period="1d", fq="qfq", count=320, start=None, end=None):
    """日/周/月线。fq: qfq / hfq / none"""
    p = _DAY_MAP.get(period)
    if not p:
        return []
    f = "" if (fq or "none") in ("none", "", None) else fq
    sym = _sym(code)
    url = "https://web.ifzq.gtimg.cn/appstock/app/fqkline/get"
    params = {"param": "%s,%s,,,%d,%s" % (sym, p, int(count), f)}
    try:
        r = requests.get(url, params=params, headers=_HEAD, timeout=8, proxies=_NO_PROXY)
        data = (r.json() or {}).get("data") or {}
        node = data.get(sym) or {}
        rows = node.get("%s%s" % (f, p)) or node.get(p) or []
    except Exception:
        return []
    out = []
    for row in rows:
        if len(row) < 6:
            continue
        d = str(row[0])
        o, c, h, l, v = _num(row[1]), _num(row[2]), _num(row[3]), _num(row[4]), _num(row[5])
        if not c:
            continue
        out.append({"date": d, "open": o, "high": h, "low": l, "close": c, "volume": v})
    if start:
        s = start.replace("-", "")
        out = [b for b in out if b["date"].replace("-", "") >= s]
    if end:
        e = end.replace("-", "")
        out = [b for b in out if b["date"].replace("-", "") <= e]
    return out


def minute(code, period="1m", count=320):
    p = _MIN_MAP.get(period)
    if not p:
        return []
    sym = _sym(code)
    url = "https://ifzq.gtimg.cn/appstock/app/kline/mkline"
    params = {"param": "%s,%s,,%d" % (sym, p, int(count))}
    try:
        r = requests.get(url, params=params, headers=_HEAD, timeout=8, proxies=_NO_PROXY)
        data = (r.json() or {}).get("data") or {}
        node = data.get(sym) or {}
        rows = node.get(p) or []
    except Exception:
        return []
    out = []
    for row in rows:
        if len(row) < 6:
            continue
        t = str(row[0])
        if len(t) == 12:      # 202612020931
            t = "%s-%s-%s %s:%s" % (t[:4], t[4:6], t[6:8], t[8:10], t[10:12])
        out.append({"date": t, "open": _num(row[1]), "close": _num(row[2]),
                    "high": _num(row[3]), "low": _num(row[4]), "volume": _num(row[5])})
    return out


def kline(code, period="1d", fq="qfq", count=320, start=None, end=None):
    if period in _DAY_MAP:
        return daily(code, period, fq, count, start, end)
    return minute(code, period, count)
