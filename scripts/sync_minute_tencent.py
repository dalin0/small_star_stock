#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""用腾讯行情补本地 1 分钟线（不依赖 StockDB）。

每天 15:20 跑一次，把当天全市场的 1 分钟线补进 bt_min；
有了它，竞价占比等指标就能持续积累。

用法：
    python3 scripts/sync_minute_tencent.py                 # 全市场
    python3 scripts/sync_minute_tencent.py --limit 200      # 只跑前 200 只（测试）
    python3 scripts/sync_minute_tencent.py --codes 603608,600000
"""
import argparse
import datetime
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import db, tencent  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--codes", default="")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--sleep", type=float, default=0.05)
    args = ap.parse_args()

    if args.codes:
        codes = [c.strip() for c in args.codes.split(",") if c.strip()]
    else:
        codes = [r["code"] for r in db.rows("SELECT code FROM stocks ORDER BY code")]
    if args.limit:
        codes = codes[:args.limit]

    n, t0, dates = 0, time.time(), set()
    print("补 1 分钟线：%d 只（写入腾讯返回的全部近期数据）" % len(codes), flush=True)
    conn = db.connect()
    for i, code in enumerate(codes, 1):
        full = tencent._full(code)
        try:
            bars = tencent.minute(code, "1m", 320)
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
                              round(float(b.get("volume") or 0) * 100, 0)))
                n += 1
                ok += 1
            except Exception:
                pass
        if i % 200 == 0:
            conn.commit()
            print("  进度 %d/%d 写入 %d 行 用时 %.0fs" % (i, len(codes), n, time.time() - t0), flush=True)
        time.sleep(args.sleep)
    conn.commit()
    conn.close()
    print("完成：写入 %d 行，覆盖日期 %s，用时 %.0fs"
          % (n, ",".join(sorted(dates))[:80], time.time() - t0))


if __name__ == "__main__":
    main()
