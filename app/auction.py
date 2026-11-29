# -*- coding: utf-8 -*-
"""9:25 竞价占比：竞价量(手) / 昨日成交量(手)。

取值优先级：
1) 本地 bt_min 首根（09:30）——历史日期/已缓存；
2) 新浪实时行情成交量——交易日 9:25 之后可用（收盘后为全天量，仅盘中有效）。
"""
import time

import requests

from . import db

_CACHE = {"t": 0, "data": {}}
_TTL = 20


def _prev_volume_hand(code, date):
    r = db.one("SELECT volume FROM bt_daily WHERE code=? AND trade_date<? ORDER BY trade_date DESC LIMIT 1",
               (code, date))
    return ((r or {}).get("volume") or 0) / 100.0


def _from_bt_min(code, date):
    r = db.one("SELECT volume FROM bt_min WHERE code=? AND substr(time,1,10)=? ORDER BY time LIMIT 1",
               (code, date))
    v = (r or {}).get("volume") or 0
    return (v / 100.0) if v else None


def _sina_auction(codes):
    out = {}
    for i in range(0, len(codes), 100):
        batch = codes[i:i + 100]
        q = ",".join(("sh" if c.endswith(".SH") else ("sz" if c.endswith(".SZ") else "bj")) + c[:6] for c in batch)
        try:
            r = requests.get("https://hq.sinajs.cn/list=" + q, headers={
                "Referer": "https://finance.sina.com.cn/", "User-Agent": "Mozilla/5.0"}, timeout=5)
            r.encoding = "gbk"
            for line in r.text.splitlines():
                if '="' not in line:
                    continue
                head, val = line.split('="', 1)
                parts = val.rstrip('";').split(",")
                if len(parts) < 9:
                    continue
                sym = head.split("hq_str_")[-1]
                code = sym[2:] + (".SH" if sym[:2] == "sh" else (".SZ" if sym[:2] == "sz" else ".BJ"))
                try:
                    out[code] = float(parts[8]) / 100.0     # 股 -> 手
                except Exception:
                    continue
        except Exception:
            break
    return out


def ratios(codes, date, allow_live=True):
    """返回 {code: 竞价占比(0~1)}，未知的不返回。"""
    global _CACHE
    now = time.time()
    if now - _CACHE["t"] > _TTL:
        _CACHE = {"t": now, "data": {}}
    res, missing = {}, []
    for c in codes:
        v = _CACHE["data"].get((c, date))
        if v is None:
            v = _from_bt_min(c, date)
        if v is None:
            missing.append(c)
        elif v > 0:
            res[c] = v
    if missing and allow_live:
        live = _sina_auction(missing)
        for c, v in live.items():
            _CACHE["data"][(c, date)] = v
            res[c] = v
    out = {}
    for c, hand in res.items():
        pv = _prev_volume_hand(c, date)
        if pv > 0 and hand > 0:
            out[c] = round(hand / pv, 4)
    return out


def morning_ratios(codes):
    """仅交易日 9:25~9:35 之间返回实时竞价占比，其余时间返回 {}（避免拿全天量误判）。"""
    import datetime as _dt
    now = _dt.datetime.now()
    if now.weekday() >= 5 or not (9 * 60 + 25 <= now.hour * 60 + now.minute <= 9 * 60 + 35):
        return {}
    last = (db.one("SELECT MAX(trade_date) d FROM bt_daily") or {}).get("d")
    if not last:
        return {}
    live = _sina_auction(codes)
    out = {}
    for c, hand in live.items():
        pv = _prev_volume_hand(c, now.strftime("%Y-%m-%d"))
        if pv > 0 and hand > 0:
            out[c] = round(hand / pv, 4)
    return out
