# -*- coding: utf-8 -*-
"""模拟盘自动交易：按当前策略在盘中自动卖出/买入，并写入持仓、成交、净值。

规则（与 QMT 脚本一致）：
- 一字板（现价=涨停）：封单 <1000 万 → 卖出；≥1000 万 → 持有
- 持有中开板（跌破涨停价-0.005）→ 立即卖出
- 非一字（含次日开盘）→ 卖出
- 空仓且 9:30~14:55：池内涨幅 ≥9.7% 且 <9.8%（未封死）、开盘<9.7% → 全仓买入最接近涨停的一只
- 月末最后交易日 14:55 后未封板 → 清仓
"""
import datetime
import threading
import time

from . import db, market

SEAL_MIN = 1e7           # 封单 1000 万
LOT = 100
FEE = 0.00008
SCAN_SEC = 30            # 买入扫描间隔
WATCH_SEC = 8            # 持仓监控间隔

_lock = threading.Lock()
_last_scan = {"t": 0.0}


def init():
    db.run("""CREATE TABLE IF NOT EXISTS sim_state (
      id INTEGER PRIMARY KEY CHECK (id=1),
      code TEXT, name TEXT, volume INTEGER, cost REAL, entry_date TEXT,
      sold_date TEXT, cash REAL, capital REAL)""")
    db.run("""CREATE TABLE IF NOT EXISTS sim_orders (
      id INTEGER PRIMARY KEY AUTOINCREMENT, trade_date TEXT, trade_time TEXT,
      side TEXT, code TEXT, name TEXT, price REAL, volume INTEGER, amount REAL, reason TEXT)""")
    r = db.one("SELECT * FROM sim_state WHERE id=1")
    if not r:
        db.run("INSERT INTO sim_state(id,code,name,volume,cost,entry_date,sold_date,cash,capital)"
               " VALUES(1,'603608.SH','天创股份',6700,14.80,'2026-11-27','',0,99160)")
    return True


def state():
    return db.one("SELECT * FROM sim_state WHERE id=1") or {}


def _quote(code):
    q = market._sina_quotes([code]).get(code)
    return q or {}


def _limit_of(q):
    prev = float(q.get("prev_close") or 0)
    return round(prev * 1.1, 2) if prev else 0.0


def _log(date, hm, side, code, name, price, vol, reason):
    db.run("INSERT INTO sim_orders(trade_date,trade_time,side,code,name,price,volume,amount,reason)"
           " VALUES(?,?,?,?,?,?,?,?,?)",
           (date, hm, side, code, name, price, vol, round(price * vol, 2), reason))


def _sell(st, q, reason):
    price = float(q.get("price") or 0)
    up = _limit_of(q)
    if up and price >= up - 0.005:
        price = up                     # 涨停价卖出
    vol = int(st["volume"] or 0)
    if vol <= 0 or price <= 0:
        return
    today = datetime.date.today().strftime("%Y-%m-%d")
    _log(today, datetime.datetime.now().strftime("%H:%M:%S"), "sell", st["code"], st["name"], round(price, 2), vol, reason)
    cash = float(st["cash"] or 0) + price * vol * (1 - FEE)
    db.run("UPDATE sim_state SET code='',name='',volume=0,cost=0,sold_date=?,cash=? WHERE id=1",
           (today, round(cash, 2)))
    db.run("DELETE FROM positions")
    print("[模拟卖出] %s %s %.2f x%d  %s" % (st["code"], st["name"], price, vol, reason), flush=True)


def _buy(st, q, code, name, reason):
    price = float(q.get("price") or 0)
    cash = float(st.get("cash") or 0) or float(st.get("capital") or 99160)
    if price <= 0:
        return
    lots = int(cash / (price * LOT))
    if lots <= 0:
        return
    vol = lots * LOT
    if vol * price * (1 + FEE) > cash:
        vol -= LOT
    if vol <= 0:
        return
    today = datetime.date.today().strftime("%Y-%m-%d")
    _log(today, datetime.datetime.now().strftime("%H:%M:%S"), "buy", code, name, round(price, 2), vol, reason)
    db.run("UPDATE sim_state SET code=?,name=?,volume=?,cost=?,entry_date=?,sold_date='',cash=0 WHERE id=1",
           (code, name, vol, round(price, 2), today))
    db.run("DELETE FROM positions")
    db.run("INSERT INTO positions(code,volume,available,cost,updated_at) VALUES(?,?,?,?,?)",
           (code, vol, vol, round(price, 2), datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")))
    print("[模拟买入] %s %s %.2f x%d  %s" % (code, name, price, vol, reason), flush=True)


def _pools():
    d = (db.one("SELECT MAX(trade_date) d FROM pool") or {}).get("d")
    if not d:
        return []
    return db.rows("SELECT p.code, s.name FROM pool p LEFT JOIN stocks s ON s.code=p.code WHERE p.trade_date=?", (d,))


def tick():
    """执行一次判断（线程每几秒调用）。"""
    with _lock:
        init()
        now = datetime.datetime.now()
        if now.weekday() >= 5:
            return
        hm = now.hour * 100 + now.minute
        if hm < 925 or hm > 1459:
            return
        st = state()
        today = now.strftime("%Y-%m-%d")

        # ---------- 卖出 ----------
        if st.get("code") and st.get("sold_date") != today:
            q = _quote(st["code"])
            price = float(q.get("price") or 0)
            up = _limit_of(q)
            if price > 0 and up > 0:
                at_limit = price >= up - 0.005
                if at_limit:
                    seal = float(q.get("bid1_vol") or 0) * up
                    if seal < SEAL_MIN:
                        _sell(st, q, "一字板 封单%.0f万 < 1000万" % (seal / 1e4))
                else:
                    # 非一字 或 开板
                    _sell(st, q, "非一字/开板 卖出（现价%.2f 涨停%.2f）" % (price, up))

        # ---------- 买入 ----------
        st = state()
        if st.get("code") or hm < 930 or hm > 1455:
            return
        if time.time() - _last_scan["t"] < SCAN_SEC:
            return
        _last_scan["t"] = time.time()
        rows = _pools()
        if not rows:
            return
        codes = [r["code"] for r in rows]
        best = None
        for i in range(0, len(codes), 80):
            qs = market._sina_quotes(codes[i:i + 80])
            for c, q in qs.items():
                p = q.get("pct")
                op = q.get("open_pct")
                if p is None:
                    continue
                if not (9.7 <= float(p) < 9.8):
                    continue
                if op is not None and float(op) >= 9.7:
                    continue
                if best is None or float(p) > best[0]:
                    best = (float(p), c, q)
        if best:
            _p, code, q = best
            name = next((r["name"] for r in rows if r["code"] == code), code)
            _buy(st, q, code, name, "触发9.7% 未封死")


def start():
    init()
    def loop():
        while True:
            try:
                tick()
            except Exception as e:
                print("[模拟盘] tick 异常:", e, flush=True)
            time.sleep(WATCH_SEC)
    t = threading.Thread(target=loop, daemon=True, name="simtrade")
    t.start()
    print("[模拟盘] 自动交易线程已启动", flush=True)
    return t
