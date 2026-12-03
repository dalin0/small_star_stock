# -*- coding: utf-8 -*-
"""模拟盘自动交易（对齐 QMT v1.0）

买入：次日涨幅 ≥9.7% 挂涨停价；开盘即一字 → 当天拉黑；最多同时持 2 只，每只用剩余资金的一半
卖出：9:24 判一字（非一字开盘卖）；一字持有到炸板或封单 <2000 万（9:30 后）；月末 14:55 未封板清仓
数据：持仓 sim_pos / 账户 sim_account / 成交 sim_orders / 每日净值 equity
"""
import datetime
import threading
import time

from . import db, market, engine, risk

SEAL_MIN = 2e7          # 封单 <2000 万卖出
TRIGGER = 9.7
OPEN_SKIP = 9.7
LOT = 100
FEE = 0.00008
MAX_POS = 2
SCAN_SEC = 30
WATCH_SEC = 8
EPS = 0.005

_lock = threading.Lock()
_last_scan = {"t": 0.0}


def init():
    db.run("""CREATE TABLE IF NOT EXISTS sim_account (
      id INTEGER PRIMARY KEY CHECK (id=1), cash REAL, capital REAL)""")
    db.run("""CREATE TABLE IF NOT EXISTS sim_pos (
      code TEXT PRIMARY KEY, name TEXT, shares INTEGER, cost REAL,
      entry_date TEXT, open_date TEXT, sealed INTEGER)""")
    db.run("""CREATE TABLE IF NOT EXISTS sim_orders (
      id INTEGER PRIMARY KEY AUTOINCREMENT, trade_date TEXT, trade_time TEXT,
      side TEXT, code TEXT, name TEXT, price REAL, volume INTEGER, amount REAL, reason TEXT,
      pct REAL)""")
    for col in ("pct REAL",):
        try:
            db.run("ALTER TABLE sim_orders ADD COLUMN " + col)
        except Exception:
            pass
    try:
        db.run("ALTER TABLE sim_pos ADD COLUMN entry_pct REAL")
    except Exception:
        pass
    if not db.one("SELECT id FROM sim_account WHERE id=1"):
        db.run("INSERT INTO sim_account(id,cash,capital) VALUES(1,0,99160)")
    # 老版本单持仓迁移：只做一次，迁移后清空 sim_state，避免卖出后又“复活”
    try:
        done = db.one("SELECT value FROM meta WHERE key='sim_migrated'")
        if not done:
            st = db.one("SELECT * FROM sim_state WHERE id=1")
            if st and (st.get("code") or "").strip() and not db.one("SELECT code FROM sim_pos"):
                db.run("INSERT INTO sim_pos(code,name,shares,cost,entry_date,open_date,sealed)"
                       " VALUES(?,?,?,?,?,'',0)",
                       (st["code"], st["name"], int(st["volume"] or 0), float(st["cost"] or 0),
                        st["entry_date"] or ""))
            db.run("INSERT OR REPLACE INTO meta(key,value) VALUES('sim_migrated','1')")
    except Exception:
        pass


def account():
    init()
    return db.one("SELECT * FROM sim_account WHERE id=1") or {"cash": 0, "capital": 99160}


def positions():
    init()
    return [dict(r) for r in db.rows("SELECT * FROM sim_pos ORDER BY entry_date")]


def state():
    """兼容旧接口：返回第一只持仓 + 现金。"""
    ps = positions()
    a = account()
    p = ps[0] if ps else {}
    return {"code": p.get("code") or "", "name": p.get("name") or "",
            "volume": p.get("shares") or 0, "cost": p.get("cost") or 0,
            "entry_date": p.get("entry_date") or "", "cash": a.get("cash") or 0,
            "capital": a.get("capital") or 99160, "count": len(ps)}


def _log(date, hm, side, code, name, price, vol, reason, pct=None):
    db.run("INSERT INTO sim_orders(trade_date,trade_time,side,code,name,price,volume,amount,reason,pct)"
           " VALUES(?,?,?,?,?,?,?,?,?,?)",
           (date, hm, side, code, name, price, vol, round(price * vol, 2), reason,
            round(float(pct), 2) if pct is not None else None))


def _sell(p, price, reason, pct=None):
    today = datetime.date.today().strftime("%Y-%m-%d")
    hm = datetime.datetime.now().strftime("%H:%M:%S")
    vol = int(p["shares"])
    amt = price * vol
    fee = amt * FEE
    _log(today, hm, "sell", p["code"], p["name"], round(price, 2), vol, reason, pct)
    db.run("UPDATE sim_account SET cash = cash + ? WHERE id=1", (round(amt - fee, 2),))
    db.run("DELETE FROM sim_pos WHERE code=?", (p["code"],))
    print("[模拟卖出] %s %s %.2f x%d  %s" % (p["code"], p["name"], price, vol, reason), flush=True)
    try:
        rebuild_equity()
    except Exception:
        pass


def _buy(code, name, q, budget, reason, pct=None):
    price = float(q.get("price") or 0)
    if price <= 0 or budget <= 0:
        return
    vol = int(budget / (price * (1 + FEE)) / LOT) * LOT
    while vol > 0 and price * vol * (1 + FEE) > budget:
        vol -= LOT
    if vol <= 0:
        return
    today = datetime.date.today().strftime("%Y-%m-%d")
    hm = datetime.datetime.now().strftime("%H:%M:%S")
    amt = price * vol
    fee = amt * FEE
    _log(today, hm, "buy", code, name, round(price, 2), vol, reason, pct)
    db.run("UPDATE sim_account SET cash = cash - ? WHERE id=1", (round(amt + fee, 2),))
    db.run("INSERT OR REPLACE INTO sim_pos(code,name,shares,cost,entry_date,open_date,sealed,entry_pct)"
           " VALUES(?,?,?,?,?,'',0,?)",
           (code, name, vol, round(price, 2), today,
            round(float(pct), 2) if pct is not None else None))
    print("[模拟买入] %s %s %.2f x%d  %s" % (code, name, price, vol, reason), flush=True)
    try:
        rebuild_equity()
    except Exception:
        pass


def _pools():
    d = (db.one("SELECT MAX(trade_date) d FROM pool") or {}).get("d")
    if not d:
        return []
    return db.rows("SELECT p.code, s.name, p.pool_type FROM pool p LEFT JOIN stocks s ON s.code=p.code"
                   " WHERE p.trade_date=?", (d,))


def _month_end(now):
    import calendar
    last = calendar.monthrange(now.year, now.month)[1]
    d = now.date()
    for i in range(0, 5):
        x = d + datetime.timedelta(days=i)
        if x.month != d.month:
            return False
        if x.weekday() < 5 and x.day <= last:
            if x == d:
                continue
            return False
    return True


def tick():
    with _lock:
        init()
        if not engine.is_on():
            return
        now = datetime.datetime.now()
        if now.weekday() >= 5:
            return
        hm = now.hour * 100 + now.minute
        if hm < 925 or hm > 1500:
            return
        today = now.strftime("%Y-%m-%d")

        # ---------- 卖出 ----------
        for p in positions():
            q = market._sina_quotes([p["code"]]).get(p["code"]) or {}
            price = float(q.get("price") or 0) or float(q.get("open") or 0)
            prev = float(q.get("prev_close") or 0)
            if price <= 0 or prev <= 0:
                continue
            up = round(prev * 1.1, 2)
            at_limit = price >= up - EPS
            if p.get("open_date") != today:
                if hm < 925:          # 9:25 集合竞价撮合后即可判定
                    continue
                # 行情还没走到 9:25（新浪仍是昨日/盘前数据）就等下一轮，避免用错价格判定
                qt = str(q.get("time") or "")
                if qt and qt < "09:25:00":
                    if time.time() - _last_scan.get("wait", 0) > 60:
                        _last_scan["wait"] = time.time()
                        print("[模拟盘] 等待 9:25 竞价行情（当前快照时间 %s）" % qt, flush=True)
                    continue
                if not at_limit:
                    _sell(p, price, "9:24 非一字 → 开盘卖出", q.get("pct"))
                    continue
                db.run("UPDATE sim_pos SET open_date=?, sealed=1 WHERE code=?", (today, p["code"]))
                continue
            if not at_limit:
                _sell(p, price, "炸板（%.2f < 涨停%.2f）" % (price, up), q.get("pct"))
                continue
            seal = float(q.get("bid1_vol") or 0) * up
            if hm >= 930 and 0 < seal < SEAL_MIN:
                _sell(p, up, "封单%.0f万 < 2000万" % (seal / 1e4))

        # ---------- 月末清仓 ----------
        if hm >= 1455 and _month_end(now):
            for p in positions():
                q = market._sina_quotes([p["code"]]).get(p["code"]) or {}
                price = float(q.get("price") or 0)
                prev = float(q.get("prev_close") or 0)
                if price > 0 and prev > 0 and price < round(prev * 1.1, 2) - EPS:
                    _sell(p, price, "月末未封板清仓", q.get("pct"))

        if hm in (925, 930, 1000, 1130, 1400, 1455):
            print("[模拟盘] 心跳 %02d:%02d 持仓 %d 只" % (hm // 100, hm % 100, len(positions())), flush=True)

        # ---------- 买入 ----------
        ps = positions()
        if len(ps) >= MAX_POS or hm < 930 or hm > 1455:
            _snapshot_equity()
            return
        if time.time() - _last_scan["t"] < SCAN_SEC:
            _snapshot_equity()
            return
        _last_scan["t"] = time.time()
        _ok, _why, _ = risk.check(float(account()["capital"]))
        if not _ok:
            print("[模拟盘] 风控拦截：%s" % _why, flush=True)
            return
        rows = _pools()
        if not rows:
            return
        bl = {r["code"] for r in db.rows("SELECT code FROM blacklist")}
        held = {p["code"] for p in ps}
        codes = [r["code"] for r in rows if r["code"] not in bl and r["code"] not in held]
        best = None
        for i in range(0, len(codes), 80):
            for c, q in market._sina_quotes(codes[i:i + 80]).items():
                pct = q.get("pct")
                op = q.get("open_pct")
                if pct is None or not (TRIGGER <= float(pct) < TRIGGER + 0.1):
                    continue
                if op is not None and float(op) >= OPEN_SKIP:
                    continue
                if best is None or float(pct) > best[0]:
                    best = (float(pct), c, q)
        if not best and time.time() - _last_scan.get("log", 0) > 300:
            _last_scan["log"] = time.time()
            print("[模拟盘] 已扫描 %d 只，暂无 9.7%% 触发候选" % len(codes), flush=True)
        if best:
            code = best[1]
            name = next((r["name"] for r in rows if r["code"] == code), code)
            a = account()
            slots = MAX_POS - len(ps)
            budget = float(a["cash"]) / max(1, slots)
            _buy(code, name, best[2], budget, "触发9.7% 未封死", best[2].get("pct"))
        _snapshot_equity()


def _snapshot_equity():
    """盘中滚动更新当日净值点（同一日期覆盖）。"""
    try:
        ps = positions()
        mv = 0.0
        for p in ps:
            q = market._sina_quotes([p["code"]]).get(p["code"]) or {}
            price = float(q.get("price") or 0) or float(p["cost"])
            mv += price * int(p["shares"])
        cash = float(account()["cash"])
        today = datetime.datetime.now().strftime("%Y-%m-%d")
        total = round(mv + cash, 2)
        row = db.one("SELECT trade_date FROM equity WHERE trade_date=?", (today,))
        pnl = round(total - float(account()["capital"]), 2)
        if row:
            db.run("UPDATE equity SET total_asset=?,market_value=?,cash=?,pnl=? WHERE trade_date=?",
                   (total, round(mv, 2), round(cash, 2), pnl, today))
        else:
            db.run("INSERT INTO equity(trade_date,total_asset,cash,market_value,pnl) VALUES(?,?,?,?,?)",
                   (today, total, round(cash, 2), round(mv, 2), pnl))
    except Exception:
        pass


def rebuild_equity(start="2025-01-01"):
    """按 sim_orders 重放，生成每日净值（买入/卖出用成交价，其余按当日收盘价）。"""
    orders = [dict(r) for r in db.rows(
        "SELECT * FROM sim_orders WHERE trade_date>=? ORDER BY trade_date, trade_time", (start,))]
    if not orders:
        return 0
    capital = float((account() or {}).get("capital") or 99160)
    cash = capital
    pos = {}
    first = orders[0]["trade_date"]
    days = {r["trade_date"] for r in db.rows(
        "SELECT DISTINCT trade_date FROM bt_daily WHERE trade_date>=? ORDER BY trade_date", (first,))}
    days |= {o["trade_date"] for o in orders}      # 含当日成交但日线还没更新的日期
    days = sorted(days)
    by_day = {}
    for o in orders:
        by_day.setdefault(o["trade_date"], []).append(o)
    out = []
    for d in days:
        for o in by_day.get(d, []):
            if o["side"] == "buy":
                cash -= o["amount"] * (1 + FEE)
                pos[o["code"]] = pos.get(o["code"], 0) + int(o["volume"])
            else:
                cash += o["amount"] * (1 - FEE)
                pos[o["code"]] = pos.get(o["code"], 0) - int(o["volume"])
                if pos[o["code"]] <= 0:
                    pos.pop(o["code"], None)
        mv = 0.0
        for code, vol in pos.items():
            r = db.one("SELECT close FROM bt_daily WHERE code=? AND trade_date<=? "
                       "ORDER BY trade_date DESC LIMIT 1", (code, d))
            if r and r["close"]:
                mv += float(r["close"]) * vol
        total = round(cash + mv, 2)
        out.append((d, total, round(cash, 2), round(mv, 2), round(total - capital, 2)))
    db.run("DELETE FROM equity")
    for row in out:
        db.run("INSERT INTO equity(trade_date,total_asset,cash,market_value,pnl) VALUES(?,?,?,?,?)", row)
    return len(out)


def start():
    init()
    try:
        rebuild_equity()
    except Exception as e:
        print("[模拟盘] 启动重建净值失败:", e, flush=True)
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

def orders_with_pnl(limit=500):
    """成交流水 + 盈亏：
       · 卖出：已实现盈亏（FIFO）
       · 买入：该笔买入最终/当前的盈亏（已平仓为已实现，未平仓为浮动）
    """
    rows = [dict(r) for r in db.rows(
        "SELECT id,trade_date,trade_time,side,code,name,price,volume,amount,reason,pct "
        "FROM sim_orders ORDER BY id")]
    lots = {}          # code -> [[vol, price, buy_id], ...]
    buy_pnl = {}       # buy_id -> pnl
    out = []
    for r in rows:
        pnl = None
        pnl_ratio = None
        kind = None
        if r["side"] == "buy":
            lots.setdefault(r["code"], []).append([int(r["volume"]), float(r["price"]), r["id"]])
        else:
            left, cost = int(r["volume"]), 0.0
            q = lots.get(r["code"]) or []
            while left > 0 and q:
                vol, px, bid_ = q[0]
                take = min(vol, left)
                part = take * px * (1 + FEE)
                cost += part
                buy_pnl[bid_] = buy_pnl.get(bid_, 0.0) + (float(r["amount"]) * take / int(r["volume"])) * (1 - FEE) - part
                left -= take
                if take == vol:
                    q.pop(0)
                else:
                    q[0][0] = vol - take
            if left == 0:
                pnl = round(float(r["amount"]) * (1 - FEE) - cost, 2)
                pnl_ratio = round(pnl / cost * 100, 2) if cost else None
                kind = "realized"
        out.append({
            "id": r["id"], "trade_date": r["trade_date"], "trade_time": r["trade_time"],
            "code": r["code"], "name": r["name"], "side": r["side"],
            "price": r["price"], "volume": r["volume"], "amount": r["amount"],
            "pnl": pnl, "pnl_pct": pnl_ratio, "pnl_kind": kind,
            "note": r["reason"] or "", "pct": r.get("pct"),
        })
    # 买入行：按「买入当天收盘」计算当天收益
    for row in out:
        if row["side"] != "buy":
            continue
        vol, px = int(row["volume"]), float(row["price"])
        r = db.one("SELECT close FROM bt_daily WHERE code=? AND trade_date=?",
                   (row["code"], row["trade_date"]))
        close = float((r or {}).get("close") or 0)
        if close > 0:
            p = round((close - px) * vol - close * vol * FEE - px * vol * FEE, 2)
            row["pnl"] = p
            row["pnl_pct"] = round(p / (px * vol) * 100, 2) if px * vol else None
            row["pnl_kind"] = "buyday"
    out.reverse()
    return out[:int(limit)]


def scan_candidates(limit=15):
    """按买入策略扫一遍候选（只读，不下单），用于盘中/盘后核对。"""
    rows = _pools()
    if not rows:
        return {"ok": False, "reason": "选股池为空", "items": []}
    bl = {r["code"] for r in db.rows("SELECT code FROM blacklist")}
    held = {p["code"] for p in positions()}
    codes = [r["code"] for r in rows if r["code"] not in bl and r["code"] not in held]
    items = []
    for i in range(0, len(codes), 80):
        for c, q in market._sina_quotes(codes[i:i + 80]).items():
            pct = q.get("pct")
            op = q.get("open_pct")
            if pct is None:
                continue
            if TRIGGER <= float(pct) < TRIGGER + 0.1:
                if op is not None and float(op) >= OPEN_SKIP:
                    continue
                name = next((r["name"] for r in rows if r["code"] == c), c)
                items.append({"code": c, "name": name, "price": q.get("price"),
                              "pct": round(float(pct), 2), "open_pct": op})
    items.sort(key=lambda x: -x["pct"])
    return {"ok": True, "reason": "", "scanned": len(codes), "items": items[:int(limit)]}
