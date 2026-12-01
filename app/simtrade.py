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
      sold_date TEXT, cash REAL, capital REAL,
      open_date TEXT, sealed INTEGER, buy_date TEXT)""")
    db.run("""CREATE TABLE IF NOT EXISTS seal_live (
      code TEXT, trade_date TEXT, last_seal TEXT, opens INTEGER, at_limit INTEGER,
      PRIMARY KEY (code, trade_date))""")
    db.run("""CREATE TABLE IF NOT EXISTS sim_orders (
      id INTEGER PRIMARY KEY AUTOINCREMENT, trade_date TEXT, trade_time TEXT,
      side TEXT, code TEXT, name TEXT, price REAL, volume INTEGER, amount REAL, reason TEXT)""")
    r = db.one("SELECT * FROM sim_state WHERE id=1")
    if not r:
        db.run("INSERT INTO sim_state(id,code,name,volume,cost,entry_date,sold_date,cash,capital,open_date,sealed,buy_date)"
               " VALUES(1,'603608.SH','天创股份',6700,14.80,'2026-11-27','',0,99160,'',0,'')")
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

        # ---------- 卖出（每天只在开盘判定一次；之后只在开板时卖） ----------
        if st.get("code") and st.get("sold_date") != today:
            q = _quote(st["code"])
            price = float(q.get("price") or 0)
            up = _limit_of(q)
            if price > 0 and up > 0:
                at_limit = price >= up - 0.005
                if st.get("open_date") != today:
                    # 开盘判定：9:30 后做一次
                    if hm >= 930:
                        seal = float(q.get("bid1_vol") or 0) * up
                        if at_limit and seal <= 0 and hm < 940:
                            return          # 买一数据还没出来，稍后再判
                        if at_limit:
                            if seal > 0 and seal < SEAL_MIN:
                                _sell(st, q, "一字板 封单%.0f万 < 1000万" % (seal / 1e4))
                            else:
                                db.run("UPDATE sim_state SET open_date=?, sealed=1 WHERE id=1", (today,))
                        else:
                            _sell(st, q, "非一字 开盘卖（现价%.2f 涨停%.2f）" % (price, up))
                else:
                    # 已判定：只有封过板、现在开板才卖
                    if int(st.get("sealed") or 0) == 1 and not at_limit:
                        _sell(st, q, "开板卖出（现价%.2f 涨停%.2f）" % (price, up))
                    elif at_limit and not int(st.get("sealed") or 0):
                        db.run("UPDATE sim_state SET sealed=1 WHERE id=1")

        # ---------- 买入（空仓 + 今天还没买过 + 9:30~14:55） ----------
        st = state()
        if st.get("code") or hm < 930 or hm > 1455:
            return
        if st.get("buy_date") == today:
            return
        if time.time() - _last_scan["t"] < SCAN_SEC:
            return
        _last_scan["t"] = time.time()
        rows = _pools()
        if not rows:
            return
        _bl = {r["code"] for r in db.rows("SELECT code FROM blacklist")}
        if _bl:
            rows = [r for r in rows if r["code"] not in _bl]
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
                track_seals()
            except Exception as e:
                print("[模拟盘] tick 异常:", e, flush=True)
            time.sleep(WATCH_SEC)
    t = threading.Thread(target=loop, daemon=True, name="simtrade")
    t.start()
    print("[模拟盘] 自动交易线程已启动", flush=True)
    return t


def track_seals():
    """跟踪涨停票的实时封板状态：记录最后一次回到涨停的时间 + 炸板次数。"""
    now = datetime.datetime.now()
    if now.weekday() >= 5:
        return
    hm = now.hour * 100 + now.minute
    if hm < 930 or hm > 1500:
        return
    today8 = now.strftime("%Y%m%d")
    today_dash = now.strftime("%Y-%m-%d")
    codes = [r["code"] for r in db.rows("SELECT code FROM ladder WHERE trade_date=?", (today8,))]
    if not codes:
        return
    now_s = now.strftime("%H:%M:%S")
    for i in range(0, len(codes), 80):
        qs = market._sina_quotes(codes[i:i + 80])
        for code, q in qs.items():
            price = float(q.get("price") or 0)
            prev = float(q.get("prev_close") or 0)
            if price <= 0 or prev <= 0:
                continue
            up = round(prev * 1.1, 2)
            # 离开涨停用 2 分钱判定，避免价格在涨停价附近抖动被误判为反复炸板
            at = 1 if price >= up - 0.005 else (0 if price < up - 0.02 else None)
            if at is None:
                continue
            row = db.one("SELECT at_limit,opens,last_seal FROM seal_live WHERE code=? AND trade_date=?",
                         (code, today_dash))
            if not row:
                # 首次观察：不把当前时间当成封板时间（可能早就封了）
                db.run("INSERT INTO seal_live(code,trade_date,last_seal,opens,at_limit) VALUES(?,?,?,?,?)",
                       (code, today_dash, "", 0, at))
                continue
            if at == 1 and row["at_limit"] == 0:
                db.run("UPDATE seal_live SET at_limit=1,last_seal=?,opens=opens+1 WHERE code=? AND trade_date=?",
                       (now_s, code, today_dash))
            elif at == 0 and row["at_limit"] == 1:
                db.run("UPDATE seal_live SET at_limit=0 WHERE code=? AND trade_date=?", (code, today_dash))
