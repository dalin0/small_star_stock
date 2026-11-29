# -*- coding: utf-8 -*-
"""我的操作记录：买入/卖出留痕 + 自动补充当日盘面特征。

记录时自动快照：板块、当日涨幅、量比、9:25 竞价量（手）、封板时间、
板块资金动向、板块内排名与龙头。价格与K线来自本地库（bt_daily / bt_min）。
"""
import datetime

from . import db, localkline

LIMIT_EPS = 0.005


def init():
    db.run("""CREATE TABLE IF NOT EXISTS my_trades (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      trade_date TEXT, trade_time TEXT, side TEXT, code TEXT, name TEXT,
      price REAL, shares INTEGER, amount REAL, fee REAL, pnl REAL, pnl_pct REAL,
      note TEXT, sector TEXT, pct REAL, amount_yi REAL, auction_hand REAL,
      vol_ratio REAL, seal_time TEXT, strength TEXT, sector_flow TEXT,
      sector_rank INTEGER, sector_count INTEGER, leader_code TEXT, leader_name TEXT,
      created_at TEXT)""")
    db.run("""CREATE TABLE IF NOT EXISTS my_style (
      id INTEGER PRIMARY KEY CHECK (id=1), content TEXT, updated_at TEXT)""")
    return True


def _stock(code):
    return db.one("SELECT code,name,sector,is_st FROM stocks WHERE code=?", (code,))


def _limit_pct(code, is_st):
    c = str(code or "")
    if is_st:
        return 5.0
    if c.startswith(("300", "301", "688")):
        return 20.0
    if c.startswith(("8", "4", "92")):
        return 30.0
    return 10.0


def context(code, date):
    """当日盘面特征：涨幅、量比、竞价量、封板时间、板块资金、板块内排名、龙头。"""
    st = _stock(code)
    name = (st or {}).get("name") or code
    sector = (st or {}).get("sector") or "未分类"
    is_st = bool((st or {}).get("is_st"))
    bars = localkline.daily(code, end=date, limit=40)
    if not bars:
        return {"code": code, "name": name, "sector": sector, "ok": False}
    today = bars[-1]
    prev = bars[-2] if len(bars) > 1 else None
    pct = ((today["close"] / prev["close"] - 1) * 100) if prev and prev["close"] else 0.0
    vols = [b["volume"] for b in bars[-6:-1]]
    vol_ratio = (today["volume"] / (sum(vols) / len(vols))) if vols and sum(vols) else None
    lim = _limit_pct(code, is_st)
    limit_up = pct >= lim - 0.35

    # 9:25 竞价量 + 封板时间（需要 1 分钟数据）
    auction_hand, seal_time = None, ""
    mins = localkline.minute(code, "1m", start=date, end=date)
    if mins:
        auction_hand = round(mins[0]["volume"] / 100.0, 0)
        up = round(prev["close"] * (1 + lim / 100), 2) if prev else 0
        for b in mins:
            if b["close"] and up and b["close"] >= up - LIMIT_EPS:
                seal_time = b["time"][11:16]
                break

    # 板块资金：同板块当日成交量 vs 前 5 日均量（"其他"视为未归类，不做板块统计）
    classified = sector not in ("未分类", "其他", "")
    flow, rank, total, leader = ("—" if not classified else ""), None, None, ("", "")
    members = db.rows("SELECT code,name FROM stocks WHERE sector=?", (sector,)) if classified else []
    if classified and not (3 <= len(members) <= 400):
        members = []
    if members:
        tot_today, tot_prev = 0.0, 0.0
        best = []
        for m in members:
            mb = localkline.daily(m["code"], end=date, limit=7)
            if not mb:
                continue
            t = mb[-1]
            tot_today += t["volume"]
            if len(mb) >= 6:
                tot_prev += sum(x["volume"] for x in mb[-6:-1]) / 5
            mp = ((t["close"] / mb[-2]["close"] - 1) * 100) if len(mb) > 1 and mb[-2]["close"] else 0
            best.append((mp, m["code"], m["name"]))
        if tot_prev > 0:
            r = tot_today / tot_prev
            flow = "放量 %.1f 倍" % r if r >= 1.2 else ("缩量 %.1f 倍" % r if r <= 0.8 else "平量")
        best.sort(reverse=True)
        total = len(best)
        for i, (mp, mc, mn) in enumerate(best, 1):
            if mc == code:
                rank = i
                break
        if best:
            leader = (best[0][1], best[0][2])

    # 强度：涨幅 + 量比 + 是否封板
    score = 0
    if pct >= 9: score += 3
    elif pct >= 5: score += 2
    elif pct >= 2: score += 1
    elif pct <= -5: score -= 2
    if vol_ratio and vol_ratio >= 2: score += 2
    elif vol_ratio and vol_ratio >= 1.2: score += 1
    if seal_time: score += 2
    strength = "强" if score >= 5 else ("中" if score >= 2 else "弱")

    # 当日全市场排名（按涨幅）
    ds = db.rows("SELECT DISTINCT trade_date FROM bt_daily WHERE trade_date<=? ORDER BY trade_date DESC LIMIT 2", (date,))
    market_rank = market_count = None
    if len(ds) == 2:
        d1, d0 = ds[0]["trade_date"], ds[1]["trade_date"]
        q = db.rows("""SELECT t.code AS code, (t.close / p.close - 1) * 100 AS pct
                       FROM bt_daily t JOIN bt_daily p ON p.code=t.code AND p.trade_date=?
                       WHERE t.trade_date=? AND p.close>0 ORDER BY pct DESC""", (d0, d1))
        market_count = len(q)
        for i, r in enumerate(q, 1):
            if r["code"] == code:
                market_rank = i
                break

    return {
        "ok": True, "code": code, "name": name, "sector": sector,
        "market_rank": market_rank, "market_count": market_count,
        "date": today["time"], "close": today["close"], "pct": round(pct, 2),
        "amount_yi": round(today["volume"] * today["close"] / 1e8, 2),
        "vol_ratio": round(vol_ratio, 2) if vol_ratio else None,
        "auction_hand": auction_hand, "seal_time": seal_time,
        "limit_up": limit_up, "strength": strength,
        "sector_flow": flow, "sector_rank": rank, "sector_count": total,
        "leader_code": leader[0] if leader else "", "leader_name": leader[1] if leader else "",
    }


def add(data):
    init()
    code = (data.get("code") or "").strip()
    date = (data.get("date") or "").strip() or db.one("SELECT MAX(trade_date) d FROM bt_daily")["d"]
    side = (data.get("side") or "buy").strip()
    price = float(data.get("price") or 0)
    shares = int(data.get("shares") or 0)
    ctx = context(code, date)
    amount = round(price * shares, 2)
    fee = round(amount * 0.00008, 2)
    conn = db.connect()
    cur = conn.execute(
        """INSERT INTO my_trades(trade_date,trade_time,side,code,name,price,shares,amount,fee,note,
           sector,pct,amount_yi,auction_hand,vol_ratio,seal_time,strength,sector_flow,
           sector_rank,sector_count,leader_code,leader_name,created_at)
           VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (date, data.get("time") or "", side, code, ctx.get("name") or code, price, shares, amount, fee,
         data.get("note") or "", ctx.get("sector"), ctx.get("pct"), ctx.get("amount_yi"),
         ctx.get("auction_hand"), ctx.get("vol_ratio"), ctx.get("seal_time"), ctx.get("strength"),
         ctx.get("sector_flow"), ctx.get("sector_rank"), ctx.get("sector_count"),
         ctx.get("leader_code"), ctx.get("leader_name"), datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")))
    conn.commit()
    tid = cur.lastrowid
    conn.close()
    recalc()
    return tid


def recalc():
    """按 FIFO 配对买卖，计算盈亏（同一代码：先买后卖）。"""
    conn = db.connect()
    rows = conn.execute("SELECT * FROM my_trades ORDER BY trade_date, trade_time, id").fetchall()
    books = {}
    for r in rows:
        r = dict(r)
        if r["side"] == "buy":
            per_fee = (r["fee"] or 0) / r["shares"] if r["shares"] else 0
            books.setdefault(r["code"], []).append({"shares": r["shares"], "price": r["price"],
                                                    "fee_ps": per_fee, "id": r["id"]})
        else:
            left = r["shares"]
            cost = 0.0
            buy_fee = 0.0
            matched = 0
            q = books.get(r["code"]) or []
            while left > 0 and q:
                lot = q[0]
                take = min(left, lot["shares"])
                cost += take * lot["price"]
                buy_fee += take * lot["fee_ps"]
                matched += take
                lot["shares"] -= take
                left -= take
                if lot["shares"] <= 0:
                    q.pop(0)
            if matched:
                pnl = round((r["price"] - cost / matched) * matched - r["fee"] - buy_fee, 2)
                pnl_pct = round((r["price"] / (cost / matched) - 1) * 100, 2)
                conn.execute("UPDATE my_trades SET pnl=?, pnl_pct=? WHERE id=?", (pnl, pnl_pct, r["id"]))
    conn.commit()
    conn.close()


def items(limit=200, code=None, date=None):
    init()
    sql = "SELECT * FROM my_trades WHERE 1=1"
    args = []
    if code:
        sql += " AND code=?"
        args.append(code)
    if date:
        sql += " AND trade_date=?"
        args.append(date)
    sql += " ORDER BY trade_date DESC, trade_time DESC, id DESC LIMIT ?"
    args.append(int(limit))
    return [dict(r) for r in db.rows(sql, tuple(args))]


def remove(tid):
    db.run("DELETE FROM my_trades WHERE id=?", (tid,))
    recalc()
    return True


def stats():
    init()
    rows = items(2000)
    closed = [r for r in rows if r["side"] == "sell" and r["pnl"] is not None]
    wins = [r for r in closed if r["pnl"] > 0]
    return {
        "total": len(rows),
        "buys": sum(1 for r in rows if r["side"] == "buy"),
        "sells": sum(1 for r in rows if r["side"] == "sell"),
        "closed": len(closed),
        "win_rate": round(len(wins) / len(closed) * 100, 1) if closed else 0,
        "total_pnl": round(sum(r["pnl"] for r in closed), 2),
        "avg_pnl": round(sum(r["pnl"] for r in closed) / len(closed), 2) if closed else 0,
        "avg_win": round(sum(r["pnl"] for r in wins) / len(wins), 2) if wins else 0,
        "avg_loss": round(sum(r["pnl"] for r in closed if r["pnl"] <= 0) /
                          max(1, len([r for r in closed if r["pnl"] <= 0])), 2),
    }


def style_get():
    init()
    r = db.one("SELECT content, updated_at FROM my_style WHERE id=1")
    return {"content": (r or {}).get("content") or "", "updated_at": (r or {}).get("updated_at") or ""}


def style_set(content):
    init()
    db.run("INSERT OR REPLACE INTO my_style(id,content,updated_at) VALUES(1,?,?)",
           (content, datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")))
    return True


def curve(capital=100000.0):
    """按已平仓交易生成收益曲线：equity = 本金 + 累计已实现盈亏。"""
    init()
    rows = db.rows("SELECT trade_date, pnl FROM my_trades WHERE pnl IS NOT NULL ORDER BY trade_date, trade_time, id")
    by = {}
    for r in rows:
        if r["trade_date"]:
            by[r["trade_date"]] = by.get(r["trade_date"], 0.0) + float(r["pnl"] or 0)
    dates = sorted(by)
    cum = 0.0
    curve, peak, mdd = [], capital, 0.0
    peak_d, trough_d = "", ""
    for d in dates:
        cum += by[d]
        eq = capital + cum
        if eq > peak:
            peak, peak_d = eq, d
        dd = (peak - eq) / peak * 100 if peak else 0
        if dd > mdd:
            mdd, trough_d = dd, d
        curve.append({"date": d, "pnl": round(by[d], 2), "cum": round(cum, 2),
                      "equity": round(eq, 2), "ret": round((eq / capital - 1) * 100, 2)})
    return {"capital": capital, "curve": curve, "total_pnl": round(cum, 2),
            "total_return": round((capital + cum) / capital * 100 - 100, 2),
            "max_drawdown": round(mdd, 2), "peak_date": peak_d, "trough_date": trough_d,
            "days": len(curve)}
