#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""用 StockDB 的 1 分钟线补齐「首封时间 / 炸板次数」，并回填梯队的价量。

scan_pools 在没有实时涨停池时，会用确定性随机生成 seal_time / open_times。
本脚本对某个交易日的涨停股（ladder + 池2），用当日 1 分钟线反推：

    涨停价 = round(昨收 × 1.1, 2)
    首封   = 第一根「收盘 >= 涨停价 - 0.005」的分钟
    炸板   = 首封之后，收盘跌回涨停价以下的次数

用法：
    python scripts/enrich_stockdb.py                 # 默认 meta.trade_date
    python scripts/enrich_stockdb.py --date 20261127
"""
import argparse
import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
sys.path.insert(0, os.path.normpath(os.path.join(BASE, "..", "stockdb", "pybao")))

from app import db  # noqa: E402

EPS = 0.005


def _yyyy_mm_dd(d8):
    return "%s-%s-%s" % (d8[:4], d8[4:6], d8[6:8])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", default="")
    args = ap.parse_args()

    date8 = args.date or (db.one("SELECT value FROM meta WHERE key='trade_date'") or {}).get("value", "")
    if not date8 or len(str(date8)) != 8:
        raise SystemExit("缺少交易日（meta.trade_date=%r）" % date8)
    date8 = str(date8)

    from stock_sdk import StockDBClient
    client = StockDBClient()

    lad = db.rows("SELECT code, seal_time, open_times, gain FROM ladder WHERE trade_date=?", (date8,))
    pool2 = db.rows("SELECT code FROM pool WHERE pool_type='yijiner' AND trade_date=?", (date8,))
    codes = []
    for r in lad:
        codes.append(r["code"])
    for r in pool2:
        codes.append(r["code"])
    codes = sorted(set(codes))
    print("交易日 %s：需要补秒的涨停股 %d 只（ladder %d / 池2 %d）"
          % (date8, len(codes), len(lad), len(pool2)), flush=True)

    stock = {r["code"]: r for r in db.rows("SELECT code, price, prev_close, pct, amount, turnover FROM stocks")}
    seal_map = {}
    for i, full in enumerate(codes, 1):
        s = stock.get(full)
        if not s or not s["prev_close"]:
            continue
        six = full.split(".")[0]
        try:
            bars = client.get_data(six, start=date8, end=date8, frequency="1m", fq=None)
        except Exception:
            bars = []
        if not bars:
            continue
        limit = round(float(s["prev_close"]) * 1.1, 2)
        seal, broke = "", 0
        started = sealed = False
        for b in bars:
            c = float(b.get("close") or 0)
            if not c:
                continue
            t = str(b.get("date") or "").ljust(14, "0")
            if c >= limit - EPS:
                if started and not sealed:
                    broke += 1          # 跌回涨停价下方后再次封板 = 一次炸板
                sealed = True
                started = True
                if not seal:
                    seal = "%s:%s:%s" % (t[8:10], t[10:12], t[12:14])
            else:
                sealed = False
        seal_map[full] = (seal, broke)
        if i % 100 == 0:
            print("  %d/%d" % (i, len(codes)), flush=True)

    n_hit = 0
    for full, (seal, broke) in seal_map.items():
        if not seal:
            continue
        n_hit += 1
        db.run("UPDATE pool SET seal_time=?, open_times=? WHERE code=? AND trade_date=? "
               "AND pool_type='yijiner'", (seal, broke, full, date8))
        db.run("UPDATE ladder SET seal_time=?, open_times=? WHERE code=? AND trade_date=?",
               (seal, broke, full, date8))

    # 梯队价量回填（涨跌幅 / 现价 / 成交额 / 换手）
    for r in db.rows("SELECT id, code FROM ladder WHERE trade_date=?", (date8,)):
        s = stock.get(r["code"])
        if not s:
            continue
        db.run("UPDATE ladder SET gain=?, price=?, amount=?, turnover=? WHERE id=?",
               (round(float(s["pct"] or 0) / 100.0, 4), s["price"],
                round(float(s["amount"] or 0) / 1e8, 2), s["turnover"], r["id"]))

    print("完成：匹配 %d 只，其中 %d 只拿到真实首封；梯队价量已回填"
          % (len(seal_map), n_hit), flush=True)



if __name__ == "__main__":
    main()
