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


_MAP_CACHE = {"t": 0.0, "date": "", "data": {}, "n": -1}
_CNT_CACHE = {}
_MAP_TTL = 120


def _full_map(date):
    """一次性批量算出该日全市场的占比，避免逐只查询（每条 2 次 SQL -> 2 条聚合 SQL）。"""
    now = time.time()
    iso0 = date if "-" in date else "%s-%s-%s" % (date[:4], date[4:6], date[6:])
    global _CNT_CACHE
    _now0 = time.time()
    if _CNT_CACHE.get("d") == iso0 and _now0 - _CNT_CACHE.get("t", 0) < 30:
        cnt = _CNT_CACHE["n"]
    else:
        cnt = (db.one("SELECT COUNT(*) n FROM bt_min WHERE time LIKE ? || '%'", (iso0,)) or {}).get("n", 0)
        _CNT_CACHE = {"d": iso0, "t": _now0, "n": cnt}
    if (_MAP_CACHE["date"] == date and _MAP_CACHE.get("n") == cnt
            and now - _MAP_CACHE["t"] < _MAP_TTL):
        return _MAP_CACHE["data"]
    iso = date if "-" in date else "%s-%s-%s" % (date[:4], date[4:6], date[6:])
    hands = {}
    # 取每只股票当日第一根分钟线（有的源首根是 09:31 而不是 09:30）
    sql = ("SELECT code, volume FROM ("
           "  SELECT code, volume, ROW_NUMBER() OVER (PARTITION BY code ORDER BY time) rn"
           "  FROM bt_min WHERE time LIKE ? || '%'"
           ") WHERE rn=1")
    for r in db.rows(sql, (iso,)):
        v = r["volume"] or 0
        if v:
            hands[r["code"]] = v / 100.0
    prev = {}
    for r in db.rows("SELECT code, volume FROM bt_daily WHERE trade_date=("
                     "SELECT MAX(trade_date) FROM bt_daily WHERE trade_date<?)", (date,)):
        pv = (r["volume"] or 0) / 100.0
        if pv > 0:
            prev[r["code"]] = pv
    data = {}
    for c, hand in hands.items():
        pv = prev.get(c, 0)
        if pv > 0 and hand > 0:
            data[c] = round(hand / pv, 4)
    _MAP_CACHE.update({"t": now, "date": date, "data": data, "n": cnt})
    return data


def ratios(codes, date, allow_live=True):
    """返回 {code: 竞价占比(0~1)}，未知的不返回。"""
    m = _full_map(date)
    out = {c: m[c] for c in codes if c in m}
    if out or not allow_live:
        return out
    # 当天没有 09:30 分钟数据（如盘中实时）：退回新浪竞价量估算
    res = {}
    for c in codes:
        v = _CACHE["data"].get((c, date))
        if v is not None and v > 0:
            res[c] = v
    if not res and allow_live:
        live = _sina_auction(codes)
        for c, v in live.items():
            _CACHE["data"][(c, date)] = v
            res[c] = v
    prev = {}
    for r in db.rows("SELECT code, volume FROM bt_daily WHERE trade_date=("
                     "SELECT MAX(trade_date) FROM bt_daily WHERE trade_date<?)", (date,)):
        pv = (r["volume"] or 0) / 100.0
        if pv > 0:
            prev[r["code"]] = pv
    return {c: round(h / prev[c], 4) for c, h in res.items() if prev.get(c, 0) > 0}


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

def ratios_nearest(codes, date):
    """竞价占比：优先当日；当日无分钟数据时向前找最近一个有数据的交易日。

    返回 (map, 实际使用的日期)
    """
    d = date
    for _ in range(6):
        m = _full_map(d)
        if m:
            return {c: m[c] for c in codes if c in m}, d
        row = db.one("SELECT MAX(substr(time,1,10)) d FROM bt_min WHERE substr(time,1,10)<?", (d,))
        if not row or not row["d"]:
            break
        d = row["d"]
    return {}, date
