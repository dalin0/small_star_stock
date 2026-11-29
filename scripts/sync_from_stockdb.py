#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""从 StockDB 手动同步数据到项目本地库（仅在需要更新时运行，平时项目不依赖 StockDB）。

用法：
    # 1) 日线（默认全部主板，2019 起）
    python scripts/sync_from_stockdb.py daily
    python scripts/sync_from_stockdb.py daily --start 20240101 --end 20261127

    # 2) 分钟线（只补回测候选日，最省空间）
    python scripts/sync_from_stockdb.py minute --start 2025-01-01 --end 2026-11-27
    python scripts/sync_from_stockdb.py minute --mode all --start 2026-11-01 --end 2026-11-27

    # 3) 股票清单（全市场，含创业板/科创板/北交所）
    python scripts/sync_from_stockdb.py stocks

前提：stockdb 服务已在 127.0.0.1:7899 运行（stockdb.app 或 stockdb-server -d）。
"""
import argparse
import os
import sys
import time

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)

from app import db, stockdb_source as sdb  # noqa: E402

FQ = "none"


def sync_daily(start, end, codes):
    conn = db.connect()
    conn.execute("""CREATE TABLE IF NOT EXISTS bt_daily (
      code TEXT, trade_date TEXT, open REAL, high REAL, low REAL, close REAL, volume REAL,
      PRIMARY KEY (code, trade_date))""")
    conn.commit()
    rows = []
    t0 = time.time()
    for i, code in enumerate(codes, 1):
        bars = sdb._from_stockdb(code, "1d", 3000, FQ, start, end)
        if bars:
            rows.extend([(code, b["time"], b["open"], b["high"], b["low"], b["close"], b["volume"] or 0)
                         for b in bars if b.get("close")])
        if i % 200 == 0:
            conn.executemany("INSERT OR REPLACE INTO bt_daily(code,trade_date,open,high,low,close,volume)"
                             " VALUES(?,?,?,?,?,?,?)", rows)
            rows = []
            conn.commit()
            print("  日线 %d/%d  %.0fs" % (i, len(codes), time.time() - t0), flush=True)
    if rows:
        conn.executemany("INSERT OR REPLACE INTO bt_daily(code,trade_date,open,high,low,close,volume)"
                         " VALUES(?,?,?,?,?,?,?)", rows)
    conn.commit()
    conn.close()
    print("日线完成", db.one("SELECT COUNT(*) n, COUNT(DISTINCT code) c, MAX(trade_date) b FROM bt_daily"))


def sync_minute(start, end, mode):
    from app import backtest as bt
    conn = db.connect()
    conn.execute("""CREATE TABLE IF NOT EXISTS bt_min (
      code TEXT, time TEXT, open REAL, high REAL, low REAL, close REAL, volume REAL,
      PRIMARY KEY (code, time))""")
    conn.commit()
    if mode == "all":
        pairs = set()
        for r in db.rows("SELECT DISTINCT code FROM bt_daily"):
            pairs.add(r["code"])
    else:
        daily = bt._load_daily()
        types = bt._types(daily)
        stocks = {r["code"]: r for r in db.rows("SELECT code,name,is_st FROM stocks")}
        days = [d for d in bt._trading_days(daily) if start <= d <= end]
        pairs = set()
        for k in range(len(days) - 1):
            D, B = days[k], days[k + 1]
            p1, p2 = bt._pools(D, daily, types, stocks)
            for c in set(p1) | set(p2):
                pairs.add(c)
        print("候选股票 %d 只，按日抓取 1 分钟" % len(pairs), flush=True)
    t0 = time.time()
    n = 0
    for code in sorted(pairs):
        if mode == "all":
            rng = [(start, end)]
        else:
            rng = [(start, end)]
        for d0, d1 in rng:
            bars = sdb._from_stockdb(code, "1m", 6000, FQ, d0.replace("-", ""), d1.replace("-", ""))
            if not bars:
                continue
            conn.executemany("INSERT OR REPLACE INTO bt_min(code,time,open,high,low,close,volume)"
                             " VALUES(?,?,?,?,?,?,?)",
                             [(code, b["time"], b["open"], b["high"], b["low"], b["close"], b["volume"] or 0)
                              for b in bars if b.get("close")])
            n += len(bars)
        if len(pairs) and n and n % 200000 < 6000:
            conn.commit()
            print("  1m 已写入 %d 行  %.0fs" % (n, time.time() - t0), flush=True)
    conn.commit()
    conn.close()
    print("分钟完成", db.one("SELECT COUNT(*) n, COUNT(DISTINCT code) c FROM bt_min"))


def sync_stocks():
    rows = sdb.all_stocks()
    if not rows:
        print("未取到股票清单（stockdb 是否在运行？）")
        return
    conn = db.connect()
    for s in rows:
        conn.execute("INSERT OR IGNORE INTO stocks(code,name,market,is_st) VALUES(?,?,?,?)",
                     (s["code"], s.get("name") or s["code"], s["code"].split(".")[-1], 1 if s.get("is_st") else 0))
    conn.commit()
    conn.close()
    print("股票清单", db.one("SELECT COUNT(*) n FROM stocks"))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("what", choices=["daily", "minute", "stocks"])
    ap.add_argument("--start", default="20190101")
    ap.add_argument("--end", default=time.strftime("%Y%m%d"))
    ap.add_argument("--mode", default="pool", choices=["pool", "all"], help="minute: pool=只补回测候选日")
    ap.add_argument("--codes", nargs="*", default=None)
    args = ap.parse_args()

    s = args.start if "-" not in args.start else args.start
    if args.what == "daily":
        codes = args.codes or [r["code"] for r in db.rows("SELECT code FROM stocks ORDER BY code")]
        print("日线 %d 只 %s~%s" % (len(codes), args.start, args.end), flush=True)
        sync_daily(args.start, args.end, codes)
    elif args.what == "minute":
        s0 = args.start if "-" in args.start else "%s-%s-%s" % (args.start[:4], args.start[4:6], args.start[6:8])
        e0 = args.end if "-" in args.end else "%s-%s-%s" % (args.end[:4], args.end[4:6], args.end[6:8])
        sync_minute(s0, e0, args.mode)
    else:
        sync_stocks()


if __name__ == "__main__":
    main()
