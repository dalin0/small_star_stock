#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把 free-stockdb（LGDB，127.0.0.1:7899）的数据灌进项目本地库。

写入：
  - stocks   ：代码/名称/板块/ST/价量/换手/PE/PB/市值
  - klines   ：period='1d'（扫描用，volume 统一为「手」）
  - bt_daily ：回测用日线（volume 保持「股」，与 backtest 口径一致）
  - meta     ：trade_date / built_at

用法：
    python scripts/sync_stockdb.py --start 20241201 --limit 50          # 小样本试跑
    python scripts/sync_stockdb.py --start 20241201 --scan               # 全市场 + 重建选股池
    python scripts/sync_stockdb.py --start 20241201 --skip-bt            # 只更新扫描数据

前提：../stockdb/stockdb.exe 已启动并监听 7899。

注意：本 SDK 的 get_data 只传 start 会被当作「精确单日」查询，因此这里始终同时传 end。
"""
import argparse
import datetime
import os
import sys
import time

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
STOCKDB_PYBAO = os.path.normpath(os.path.join(BASE, "..", "stockdb", "pybao"))
sys.path.insert(0, STOCKDB_PYBAO)

from app import db  # noqa: E402


def suffix(code):
    c = str(code)
    if c.startswith("6"):
        return ".SH"
    if c.startswith(("0", "3")):
        return ".SZ"
    if c.startswith(("4", "8")) or c.startswith("92"):
        return ".BJ"
    if c.startswith("900"):
        return ".SH"
    return ""


def _f(v):
    try:
        return float(v)
    except Exception:
        return None


def _d8(v):
    s = str(v or "")
    return s[:8] if len(s) >= 8 else s


def _iso(v):
    s = _d8(v)
    return "%s-%s-%s" % (s[:4], s[4:6], s[6:8]) if len(s) == 8 else s


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", default="20241201", help="起始日 YYYYMMDD")
    ap.add_argument("--end", default="20991231", help="结束日 YYYYMMDD")
    ap.add_argument("--limit", type=int, default=0, help="只处理前 N 只（试跑用）")
    ap.add_argument("--scan", action="store_true", help="写完后重建池1/池2/梯队")
    ap.add_argument("--skip-bt", action="store_true", help="不写 bt_daily")
    ap.add_argument("--all-boards", action="store_true",
                    help="包含创业板/科创板/北交所（默认只主板，与 Tushare 同步范围一致）")
    args = ap.parse_args(argv)

    MAIN_PREFIXES = ("600", "601", "603", "605", "000", "001", "002", "003")

    def in_scope(code):
        return args.all_boards or str(code)[:3] in MAIN_PREFIXES

    from stock_sdk import StockDBClient, bk

    client = StockDBClient()
    by_prefix = client.rd.get("股票代码").do()
    codes = []
    for _p, arr in (by_prefix or {}).items():
        for c in arr:
            if suffix(c) and in_scope(c):
                codes.append(str(c))
    codes = sorted(set(codes))
    if args.limit:
        codes = codes[:args.limit]
    print("股票数 %d，区间 %s~%s" % (len(codes), args.start, args.end), flush=True)

    sector = {}
    try:
        for board in bk.get(None, category=1):
            for s in board.get("symbols", []) or []:
                sector[str(s)] = board.get("name") or ""
        print("申万一级映射 %d 只" % len(sector), flush=True)
    except Exception as e:
        print("板块映射失败（板块留空）：%s" % e, flush=True)

    db.run("DELETE FROM klines WHERE period='1d'")
    db.run("DELETE FROM stocks")
    if not args.skip_bt:
        db.run("DELETE FROM bt_daily")

    conn = db.connect()
    now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    latest = ""
    n_codes = 0
    n_bars = 0
    t0 = time.time()
    kbuf, bbuf, sbuf = [], [], []

    try:
        for i, code in enumerate(codes, 1):
            try:
                rows = client.get_data(code, start=args.start, end=args.end,
                                       frequency="1d", fq=None)
            except Exception:
                rows = []
            if not rows:
                continue
            full = code + suffix(code)
            market = suffix(code).lstrip(".")
            last = rows[-1]
            for r in rows:
                d8 = _d8(r.get("date"))
                if not d8:
                    continue
                vol = _f(r.get("volume")) or 0.0
                amt = _f(r.get("amount")) or 0.0
                kbuf.append((full, "1d", _iso(d8), _f(r.get("open")), _f(r.get("high")),
                             _f(r.get("low")), _f(r.get("close")), vol / 100.0, amt,
                             _f(r.get("turnover"))))
                if not args.skip_bt:
                    bbuf.append((full, _iso(d8), _f(r.get("open")), _f(r.get("high")),
                                 _f(r.get("low")), _f(r.get("close")), vol))
            ld8 = _d8(last.get("date"))
            if ld8 > latest:
                latest = ld8
            sbuf.append((
                full, str(last.get("name") or code), market, sector.get(code) or "其他",
                1 if last.get("is_st") else 0,
                _f(last.get("close")) or 0.0, _f(last.get("pre_close")) or 0.0,
                _f(last.get("pct_chg")) or 0.0, (_f(last.get("volume")) or 0.0) / 100.0,
                _f(last.get("amount")) or 0.0, _f(last.get("turnover")) or 0.0,
                _f(last.get("pe_ttm")) or 0.0, _f(last.get("pb")) or 0.0,
                (_f(last.get("total_mv")) or 0.0) / 1e8, (_f(last.get("float_mv")) or 0.0) / 1e8,
                now,
            ))
            n_codes += 1
            n_bars += len(rows)

            if len(kbuf) >= 40000:
                conn.executemany("INSERT OR REPLACE INTO klines(code,period,time,open,high,low,close,"
                                 "volume,amount,turnover) VALUES(?,?,?,?,?,?,?,?,?,?)", kbuf)
                kbuf = []
            if len(bbuf) >= 40000:
                conn.executemany("INSERT OR REPLACE INTO bt_daily(code,trade_date,open,high,low,close,"
                                 "volume) VALUES(?,?,?,?,?,?,?)", bbuf)
                bbuf = []
            if len(sbuf) >= 500:
                conn.executemany("INSERT OR REPLACE INTO stocks(code,name,market,sector,is_st,price,"
                                 "prev_close,pct,volume,amount,turnover,pe,pb,market_cap,float_cap,"
                                 "updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", sbuf)
                sbuf = []
            if i % 200 == 0:
                conn.commit()
                print("  %d/%d  bars=%d  %.0fs" % (i, len(codes), n_bars, time.time() - t0), flush=True)

        for buf, sql in (
            (kbuf, "INSERT OR REPLACE INTO klines(code,period,time,open,high,low,close,volume,amount,"
                   "turnover) VALUES(?,?,?,?,?,?,?,?,?,?)"),
            (bbuf, "INSERT OR REPLACE INTO bt_daily(code,trade_date,open,high,low,close,volume)"
                   " VALUES(?,?,?,?,?,?,?)"),
            (sbuf, "INSERT OR REPLACE INTO stocks(code,name,market,sector,is_st,price,prev_close,pct,"
                   "volume,amount,turnover,pe,pb,market_cap,float_cap,updated_at)"
                   " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)"),
        ):
            if buf:
                conn.executemany(sql, buf)
        conn.commit()
    finally:
        conn.close()

    if latest:
        db.run("INSERT OR REPLACE INTO meta(key,value) VALUES('trade_date',?)", (latest,))
    db.run("INSERT OR REPLACE INTO meta(key,value) VALUES('built_at',?)", (now,))
    print("完成：%d 只、%d 根日线、%.0fs、trade_date=%s"
          % (n_codes, n_bars, time.time() - t0, latest), flush=True)

    if args.scan:
        from app import strategy
        res = strategy.scan_pools()
        print("选股池：%s" % res, flush=True)


if __name__ == "__main__":
    main()
