#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""用腾讯行情补本地日线（不依赖 StockDB）。

用法：
    python3 scripts/sync_tencent.py --days 10              # 补最近 10 天（全部股票）
    python3 scripts/sync_tencent.py --days 30 --codes 603608,600000
    python3 scripts/sync_tencent.py --days 5 --limit 300    # 只跑前 300 只（测试）
"""
import argparse
import datetime
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import db, tencent, sina_kline  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=10)
    ap.add_argument("--codes", default="")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--sleep", type=float, default=0.25)
    args = ap.parse_args()

    if args.codes:
        codes = [c.strip() for c in args.codes.split(",") if c.strip()]
    else:
        codes = [r["code"] for r in db.rows("SELECT code FROM stocks ORDER BY code")]
    if args.limit:
        codes = codes[:args.limit]

    mx = (db.one("SELECT MAX(trade_date) d FROM bt_daily") or {}).get("d") or "2019-01-01"
    cutoff = (datetime.date.today() - datetime.timedelta(days=max(10, args.days * 2))).strftime("%Y-%m-%d")
    print("本地最新日线 %s，回补起点 %s，待处理 %d 只" % (mx, cutoff, len(codes)))
    total, t0, err = 0, time.time(), 0
    for i, code in enumerate(codes, 1):
        bars = []
        try:
            bars = sina_kline.daily(code, 1023)
        except Exception:
            bars = []
        if not bars:
            try:
                bars = tencent.daily(code, "1d", "none", count=max(30, args.days + 10))
            except Exception:
                bars = []
        if not bars:
            err += 1
        for b in bars:
            if not cutoff or b["date"] >= cutoff:
                db.run("INSERT OR REPLACE INTO bt_daily(code,trade_date,open,high,low,close,volume)"
                       " VALUES(?,?,?,?,?,?,?)",
                       (code, b["date"], b["open"], b["high"], b["low"], b["close"],
                        round(float(b.get("volume") or 0) * 100, 0)))
                total += 1
        if i % 200 == 0:
            print("  进度 %d/%d  新增 %d 条  用时 %.0fs" % (i, len(codes), total, time.time() - t0), flush=True)
        time.sleep(args.sleep)

    newmx = (db.one("SELECT MAX(trade_date) d FROM bt_daily") or {}).get("d")
    print("完成：新增 %d 条，失败 %d 只，日线最新 %s，用时 %.0f 秒"
          % (total, err, newmx, time.time() - t0))


if __name__ == "__main__":
    main()
