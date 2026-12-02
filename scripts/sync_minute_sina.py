#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""用新浪 K 线补本地 1 分钟数据（覆盖最近约 4 个交易日）。

竞价占比依赖"当日第一根分钟线"，所以把池内股票的近几天 1m 补全即可。

用法：
    python3 scripts/sync_minute_sina.py                # 池内股票
    python3 scripts/sync_minute_sina.py --all          # 全市场
    python3 scripts/sync_minute_sina.py --codes 603608,600000
"""
import argparse
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import db, sina_kline  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--codes", default="")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--sleep", type=float, default=0.15)
    args = ap.parse_args()

    if args.codes:
        codes = [c.strip() for c in args.codes.split(",") if c.strip()]
    elif args.all:
        codes = [r["code"] for r in db.rows("SELECT code FROM stocks ORDER BY code")]
    else:
        codes = [r["code"] for r in db.rows(
            "SELECT DISTINCT code FROM pool WHERE trade_date>=? ORDER BY code",
            ((db.one("SELECT MAX(trade_date) d FROM pool") or {}).get("d"),))]
    if args.limit:
        codes = codes[:args.limit]

    print("补 1 分钟线：%d 只" % len(codes), flush=True)
    n, dates, t0 = 0, set(), time.time()
    conn = db.connect()
    for i, code in enumerate(codes, 1):
        full = sina_kline._full(code)
        try:
            bars = sina_kline.minute(code, "1m", 1023)
        except Exception:
            bars = []
        for b in bars:
            tt = str(b.get("date") or "")[:16]
            if not tt:
                continue
            dates.add(tt[:10])
            try:
                conn.execute("INSERT OR REPLACE INTO bt_min(code,time,open,high,low,close,volume)"
                             " VALUES(?,?,?,?,?,?,?)",
                             (full, tt, b["open"], b["high"], b["low"], b["close"],
                              round(float(b.get("volume") or 0), 0)))
                n += 1
            except Exception:
                pass
        if i % 200 == 0:
            conn.commit()
            print("  进度 %d/%d 写入 %d 行 用时 %.0fs" % (i, len(codes), n, time.time() - t0), flush=True)
        time.sleep(args.sleep)
    conn.commit()
    conn.close()
    print("完成：写入 %d 行，覆盖 %s，用时 %.0fs"
          % (n, ",".join(sorted(dates))[:90], time.time() - t0))


if __name__ == "__main__":
    main()
