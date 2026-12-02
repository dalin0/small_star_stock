# -*- coding: utf-8 -*-
"""炸板率统计：近 N 年，当日最高价触及涨停价、收盘低于涨停价 → 记一次炸板。

炸板率 = 炸板次数 / 区间内交易天数
数据源：本地 bt_daily（2019-01-01 起）
"""
import datetime

from . import db

START = "2019-01-01"
LIMIT_EPS = 0.005


def init():
    db.run("""CREATE TABLE IF NOT EXISTS zhaban_stats (
      code TEXT PRIMARY KEY, days INTEGER, zhaban INTEGER, rate REAL, updated_at TEXT)""")


def _limit_ratio(is_st):
    return 0.05 if is_st else 0.10


def compute(codes=None):
    """计算并写入 zhaban_stats；codes 为空则算池内全部股票。"""
    init()
    conn = db.connect()
    if codes is None:
        d = (db.one("SELECT MAX(trade_date) d FROM pool") or {}).get("d")
        codes = [r["code"] for r in db.rows(
            "SELECT DISTINCT code FROM pool WHERE trade_date=?", (d,))] if d else []
    codes = list(dict.fromkeys(codes))
    if not codes:
        return 0
    st_map = {r["code"]: r["is_st"] for r in db.rows("SELECT code,is_st FROM stocks")}
    now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    n = 0
    for i in range(0, len(codes), 200):
        part = codes[i:i + 200]
        marks = ",".join("?" * len(part))
        rows = conn.execute(
            "SELECT code,high,close FROM bt_daily WHERE code IN (" + marks + ") AND trade_date>=? "
            "ORDER BY code,trade_date", tuple(part) + (START,)).fetchall()
        from collections import defaultdict
        by = defaultdict(list)
        for r in rows:
            by[r["code"]].append((r["high"], r["close"]))
        for code, bars in by.items():
            ratio = _limit_ratio(st_map.get(code, 0))
            days = zb = 0
            prev = None
            for high, close in bars:
                if prev and prev > 0 and high and close:
                    up = round(prev * (1 + ratio), 2)
                    days += 1
                    if high >= up - LIMIT_EPS and close < up - LIMIT_EPS:
                        zb += 1
                if close:
                    prev = close
            if days:
                conn.execute("INSERT OR REPLACE INTO zhaban_stats(code,days,zhaban,rate,updated_at)"
                             " VALUES(?,?,?,?,?)", (code, days, zb, round(zb / days * 100, 2), now))
                n += 1
    conn.commit()
    conn.close()
    return n


def refresh():
    return compute()


def get_map(codes=None):
    """返回 {code: rate}"""
    init()
    if codes:
        marks = ",".join("?" * len(codes))
        rows = db.rows("SELECT code,rate FROM zhaban_stats WHERE code IN (" + marks + ")", tuple(codes))
    else:
        rows = db.rows("SELECT code,rate FROM zhaban_stats")
    return {r["code"]: r["rate"] for r in rows}
