# -*- coding: utf-8 -*-
"""新浪 K 线源：日线 + 1/5/15/30/60 分钟（单次最多 1023 根）。

比腾讯更稳（我们本来就在用新浪行情），用作第二顺位数据源。
  https://quotes.sina.cn/cn/api/json_v2.php/CN_MarketDataService.getKLineData
      ?symbol=sh600000&scale=240&ma=no&datalen=320
  scale: 240=日  1/5/15/30/60=分钟
"""
import json

import requests

_HEAD = {"User-Agent": "Mozilla/5.0", "Referer": "https://finance.sina.com.cn/"}
_NO_PROXY = {"http": None, "https": None}
_SCALE = {"1d": 240, "1m": 1, "5m": 5, "15m": 15, "30m": 30, "60m": 60}
MAX_LEN = 1023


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


def kline(code, period="1d", count=320):
    scale = _SCALE.get(period)
    if not scale:
        return []
    n = min(int(count or 320), MAX_LEN)
    url = "https://quotes.sina.cn/cn/api/json_v2.php/CN_MarketDataService.getKLineData"
    params = {"symbol": _sym(code), "scale": scale, "ma": "no", "datalen": n}
    try:
        r = requests.get(url, params=params, headers=_HEAD, timeout=8, proxies=_NO_PROXY)
        rows = r.json()
    except Exception:
        return []
    if not isinstance(rows, list):
        return []
    out = []
    for row in rows:
        try:
            d = str(row.get("day") or "")
            if not d:
                continue
            out.append({
                "date": d[:10] if scale == 240 else d[:16],
                "open": float(row["open"]), "high": float(row["high"]),
                "low": float(row["low"]), "close": float(row["close"]),
                "volume": float(row.get("volume") or 0),
            })
        except Exception:
            continue
    return out


def daily(code, count=320):
    return kline(code, "1d", count)


def minute(code, period="1m", count=320):
    return kline(code, period, count)
