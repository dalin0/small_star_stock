# -*- coding: utf-8 -*-
"""行情录制（借鉴 vnpy DataRecorder）

盘中按固定间隔把关注池的实时快照落盘：
  tick_record  逐笔快照（5 档买一 + 成交量额）
  live_min     由 tick 合成的 1 分钟线
关注范围：池2 + 持仓 + 黑名单之外的全部，默认只录池2与持仓（数据量小、最有用）。
"""
import datetime
import threading
import time

from . import db, feed, simtrade
from .bargen import BarGenerator

CFG = {"enabled": True, "interval": 10, "scope": "yijiner+pos"}

_STARTED = False
_STAT = {"last": "", "ticks": 0, "bars": 0}


def init():
    db.run("""CREATE TABLE IF NOT EXISTS tick_record (
      code TEXT, ts TEXT, price REAL, pct REAL, bid1_vol REAL, volume REAL, amount REAL,
      PRIMARY KEY (code, ts))""")
    db.run("""CREATE TABLE IF NOT EXISTS live_min (
      code TEXT, minute TEXT, open REAL, high REAL, low REAL, close REAL, volume REAL,
      PRIMARY KEY (code, minute))""")


def _on_bar(bar):
    db.run("INSERT OR REPLACE INTO live_min(code,minute,open,high,low,close,volume)"
           " VALUES(?,?,?,?,?,?,?)",
           (bar["code"], bar["minute"], bar["open"], bar["high"], bar["low"],
            bar["close"], bar["volume"]))
    _STAT["bars"] += 1


_bg = BarGenerator(on_bar=_on_bar)


def watch_codes():
    codes = []
    if "yijiner" in CFG["scope"]:
        d = (db.one("SELECT MAX(trade_date) d FROM pool") or {}).get("d")
        if d:
            codes += [r["code"] for r in db.rows(
                "SELECT code FROM pool WHERE trade_date=? AND pool_type='yijiner'", (d,))]
    for p in simtrade.positions():
        if p["code"] not in codes:
            codes.append(p["code"])
    return codes


def tick_once():
    if not CFG["enabled"]:
        return 0
    now = datetime.datetime.now()
    if now.weekday() >= 5:
        return 0
    hm = now.hour * 100 + now.minute
    if hm < 925 or hm > 1500:
        return 0
    codes = watch_codes()
    if not codes:
        return 0
    qs = feed.quotes(codes, ttl=0)     # 强制新数据
    ts = now.strftime("%Y-%m-%d %H:%M:%S")
    n = 0
    conn = db.connect()
    try:
        for code, q in qs.items():
            conn.execute("INSERT OR REPLACE INTO tick_record(code,ts,price,pct,bid1_vol,volume,amount)"
                         " VALUES(?,?,?,?,?,?,?)",
                         (code, ts, q["price"], q["pct"], q.get("bid1_vol") or 0,
                          q.get("volume") or 0, q.get("amount") or 0))
            n += 1
            _bg.update(code, q.get("time") or now.strftime("%H:%M:%S"), q["price"],
                       volume=0, amount=0)
        conn.commit()
    finally:
        conn.close()
    _STAT["ticks"] += n
    _STAT["last"] = ts
    return n


def status():
    return {"enabled": CFG["enabled"], "interval": CFG["interval"],
            "watch": len(watch_codes()), "last": _STAT["last"],
            "ticks": _STAT["ticks"], "bars": _STAT["bars"],
            "tick_rows": (db.one("SELECT COUNT(*) n FROM tick_record") or {}).get("n", 0),
            "bar_rows": (db.one("SELECT COUNT(*) n FROM live_min") or {}).get("n", 0)}


def start():
    global _STARTED
    if _STARTED:
        return
    _STARTED = True
    init()

    def loop():
        while True:
            try:
                tick_once()
            except Exception as e:
                print("[录制] 异常:", e, flush=True)
            time.sleep(max(3, int(CFG["interval"])))
    threading.Thread(target=loop, daemon=True, name="recorder").start()
    print("[录制] 行情录制线程已启动", flush=True)
