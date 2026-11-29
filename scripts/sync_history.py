#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把 StockDB 的日线历史同步进项目的 bt_daily 表（回测用）。

用法：
    python scripts/sync_history.py                # 默认 2019-01-01 至今，全部主板
    python scripts/sync_history.py --start 20150101
    python scripts/sync_history.py --codes 600519.SH 000001.SZ

说明：
- 日线来自 ../stockdb（LGDB，127.0.0.1:7899），覆盖 2019 年至今；
- 1 分钟线由回测按需抓取并缓存到 bt_min（StockDB 只有 2025-01 起的分钟数据）；
- 重复执行会覆盖已有日期的数据。
"""
import argparse
import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)

from app import db, stockdb_source as sdb  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", default="20190101")
    ap.add_argument("--end", default="")
    ap.add_argument("--codes", nargs="*", default=None)
    ap.add_argument("--source", default="auto",
                    choices=["auto", "stockdb", "em", "tdx"],
                    help="数据源：auto=stockdb,em,tdx 依次尝试")
    args = ap.parse_args()
    if args.source != "auto":
        os.environ["DATA_SOURCES"] = args.source

    db.init_db()
    conn = db.connect()
    conn.execute("""CREATE TABLE IF NOT EXISTS bt_daily (
      code TEXT, trade_date TEXT, open REAL, high REAL, low REAL, close REAL, volume REAL,
      PRIMARY KEY (code, trade_date))""")
    conn.commit()

    codes = args.codes or [r["code"] for r in db.rows("SELECT code FROM stocks ORDER BY code")]
    print("同步 %d 只，%s 起" % (len(codes), args.start), flush=True)
    n = 0
    for i, code in enumerate(codes, 1):
        bars = sdb.fetch_kline(code, "1d", 3000, "none", args.start, args.end or "20991231")
        if bars:
            conn.executemany(
                "INSERT OR REPLACE INTO bt_daily(code,trade_date,open,high,low,close,volume)"
                " VALUES(?,?,?,?,?,?,?)",
                [(code, b["time"], b["open"], b["high"], b["low"], b["close"], b["volume"] or 0)
                 for b in bars if b.get("close")])
            n += 1
        if i % 300 == 0:
            conn.commit()
            print("进度 %d/%d" % (i, len(codes)), flush=True)
    conn.commit()
    conn.close()
    row = db.one("SELECT COUNT(*) n, COUNT(DISTINCT code) c, MIN(trade_date) a, MAX(trade_date) b FROM bt_daily")
    print("完成：%d 只入库，表内 %s" % (n, row), flush=True)


if __name__ == "__main__":
    main()
