"""复盘总览：把池子、梯队、持仓、市场温度聚合成一页。"""
import datetime
import random
import zlib

from . import db, market


def _avg(vals):
    vals = [float(v) for v in vals if v is not None]
    return sum(vals) / len(vals) if vals else 0.0


def _date():
    m = db.one("SELECT value FROM meta WHERE key='trade_date'")
    return m["value"] if m else "2026-11-26"


def _temper(score):
    if score < 30:
        return "冰点", "涨停少、跌停多、接力亏钱，先看戏"
    if score < 45:
        return "退潮", "情绪回落，控制仓位，等修复"
    if score < 60:
        return "修复", "局部回暖，试错为主"
    if score < 75:
        return "发酵", "主线扩散，可积极参与"
    return "高潮", "情绪过热，注意兑现"


def _allow(score):
    if score < 30:
        return "0-10%", "只允许 ETF / 一篮子；禁买前期强势股、禁打板"
    if score < 45:
        return "10-30%", "小仓位试错，不打高位板"
    if score < 60:
        return "30-50%", "可做首板 / 一进二，控制单票"
    if score < 75:
        return "50-70%", "主线明确，可加大仓位"
    return "70-100%", "高潮期，注意次日兑现"


def _trade_stats():
    """交易统计与「持仓」页同源：模拟盘状态 + 实时价。"""
    try:
        from . import simtrade, market
        ps = simtrade.positions()
        if not ps:
            # 已清仓：显示已实现盈亏（现金 - 本金）
            a = simtrade.account() or {}
            cap = float(a.get("capital") or 99160)
            cash = float(a.get("cash") or 0)
            realized = round(cash - cap, 2)
            orders = db.rows("SELECT side,code,amount FROM sim_orders ORDER BY id")
            bought = {}
            wins = closed = 0
            for o in orders:
                if o["side"] == "buy":
                    bought[o["code"]] = o["amount"]
                elif o["code"] in bought:
                    closed += 1
                    if o["amount"] > bought.pop(o["code"]):
                        wins += 1
            return {"positions": 0, "total_pv": 0.0, "total_pnl": realized,
                    "pnl_pct": round(realized / cap * 100, 2) if cap else 0.0,
                    "win_rate": round(wins / closed * 100, 1) if closed else 0.0,
                    "cash": round(cash, 2), "realized": realized}
        mv = pnl = cost_sum = 0.0
        wins = 0
        for p in ps:
            vol = float(p["shares"] or 0)
            cost = float(p["cost"] or 0)
            price = market.live_price(p["code"]) or cost
            mv += price * vol
            pnl += (price - cost) * vol - price * vol * 0.00008 - cost * vol * 0.00008
            cost_sum += cost * vol
            if price > cost:
                wins += 1
        return {"positions": len(ps), "code": ps[0]["code"], "name": ps[0].get("name") or "",
                "price": round(market.live_price(ps[0]["code"]) or 0, 2), "total_pv": round(mv, 2),
                "total_pnl": round(pnl, 2),
                "pnl_pct": round(pnl / cost_sum * 100, 2) if cost_sum else 0.0,
                "win_rate": round(wins / len(ps) * 100, 1)}
    except Exception:
        pos = db.rows("SELECT pos.code,s.name,pos.volume,pos.cost,s.price FROM positions pos "
                      "JOIN stocks s ON s.code=pos.code")
        if not pos:
            return {"positions": 0, "total_pv": 0.0, "total_pnl": 0.0, "pnl_pct": 0.0, "win_rate": 0.0}
        mv = sum(float(p["volume"]) * float(p["price"]) for p in pos)
        pnl = sum(float(p["volume"]) * (float(p["price"]) - float(p["cost"])) for p in pos)
        wins = len([p for p in pos if float(p["price"]) > float(p["cost"])])
        return {"positions": len(pos), "total_pv": round(mv, 2), "total_pnl": round(pnl, 2),
                "pnl_pct": round(pnl / (mv - pnl) * 100, 2) if (mv - pnl) else 0,
                "win_rate": round(wins / len(pos) * 100, 1)}


def build_review(date=""):
    d = date or _date()
    stocks = db.rows("SELECT code,name,sector,price,prev_close,pct,turnover,amount,market FROM stocks")
    total = len(stocks) or 1
    lu = [s for s in stocks if float(s["pct"]) >= 9.8]
    ld = [s for s in stocks if float(s["pct"]) <= -9.8]
    up = [s for s in stocks if float(s["pct"]) > 0]
    down = [s for s in stocks if float(s["pct"]) < 0]
    # 市场宽度 / 指数：优先实时行情（东财），失败回退样例
    mk = market.fetch_market()
    if mk:
        indexes = mk["indexes"]
        up_m, down_m, flat_m = mk["up"], mk["down"], mk["flat"]
        amount, amount_sh, amount_sz = mk["amount"], mk["amount_sh"], mk["amount_sz"]
        market_time, market_source = mk["updated_at"], mk["source"]
        market_date = mk["date"]
    else:
        indexes = [
            {"name": "上证", "value": 3350.12, "change": -68.32, "pct": -2.03},
            {"name": "深证", "value": 10500.0, "change": -350.0, "pct": -3.24},
            {"name": "创业板", "value": 2200.0, "change": -96.0, "pct": -4.19},
            {"name": "科创", "value": 1100.0, "change": -59.0, "pct": -5.12},
        ]
        up_m, down_m, flat_m = 586, 4925, 123
        amount, amount_sh, amount_sz = 13924.0, 6000.0, 7924.0
        market_time, market_source = "", "sample"
        market_date = ""
    # 东财拿不到宽度时，用本地股票表兜底（避免全 0）
    if not (up_m + down_m + flat_m):
        up_m = len([s for s in stocks if float(s["pct"]) > 0])
        down_m = len([s for s in stocks if float(s["pct"]) < 0])
        flat_m = len(stocks) - up_m - down_m
        if up_m + down_m + flat_m:
            market_source = market_source or "local"
    if amount <= 0:
        try:
            amount = round(sum(float(s.get("amount") or 0) for s in stocks) / 1e8, 0)
        except Exception:
            pass
    total_m = up_m + down_m + flat_m
    red_rate = up_m / total_m if total_m else 0
    big_loss = 0.0
    avg_index = (sum(x["pct"] for x in indexes) / len(indexes)) if indexes else 0.0

    ladder = db.rows("SELECT code,name,sector,board_count,seal_time,open_times,gain "
                     "FROM ladder WHERE trade_date=? ORDER BY board_count DESC, seal_time", (d,))
    lad = market.current_ladder()
    if lad and lad.get("items"):
        ladder = lad["items"]
    elif mk and mk.get("ladder"):
        ladder = mk["ladder"]
    theme_ladder = mk["ladder"] if (mk and mk.get("ladder")) else ladder
    height = max([int(x["board_count"]) for x in ladder] or [0])
    first = len([x for x in ladder if int(x["board_count"]) == 1])
    two = len([x for x in ladder if int(x["board_count"]) >= 2])
    broken = len([x for x in ladder if int(x["open_times"] or 0) > 0])
    gate_limit_up = mk["limit_up"] if (mk and mk.get("limit_up") is not None) else len(lu)
    gate_limit_down = mk["limit_down"] if (mk and mk.get("limit_down") is not None) else len(ld)
    gate_broken = mk["broken"] if (mk and mk.get("broken") is not None) else broken
    gate_height = mk["max_board"] if (mk and mk.get("max_board")) else height
    gate_first = mk["first_board"] if (mk and mk.get("first_board") is not None) else first
    gate_two = mk["two_plus"] if (mk and mk.get("two_plus") is not None) else two
    promotion = gate_two / (gate_first + gate_two) if (gate_first + gate_two) else 0

    score = 50 + (red_rate - 0.5) * 80 + avg_index * 2 + gate_height * 1.5
    score = max(0.0, min(100.0, round(score, 1)))
    label, desc = _temper(score)
    allow, allow_desc = _allow(score)
    premium = round((score - 50) * 0.06, 2)

    groups = {}
    for x in ladder:
        groups.setdefault(int(x["board_count"]), []).append(x)
    ladder_groups = [{"board_count": k, "stocks": groups[k]} for k in sorted(groups, reverse=True)]

    leaders_by_sector = {x["sector"]: x for x in (mk.get("leaders") or [])} if mk else {}
    sec = {}
    for x in theme_ladder:
        sec.setdefault(x["sector"], []).append(x)
    themes = [{"sector": k, "count": len(v), "stocks": [s["name"] for s in v[:6]],
               "leader": leaders_by_sector.get(k)}
              for k, v in sorted(sec.items(), key=lambda kv: -len(kv[1]))][:12]

    dragon = mk.get("dragon") if (mk and mk.get("dragon")) else []
    if not dragon:
        rng = random.Random(zlib.crc32(d.encode()))
        for s in sorted(lu, key=lambda x: -float(x["amount"] or 0))[:8]:
            dragon.append({
                "code": s["code"], "name": s["name"], "sector": s["sector"],
                "pct": round(float(s["pct"]), 2),
                "amount": round(float(s["amount"] or 0) / 1e8, 2),
                "net": round(float(s["amount"] or 0) / 1e8 * rng.uniform(-0.05, 0.09), 2),
                "reason": "样例",
            })

    note = db.one("SELECT content FROM review_notes WHERE date=?", (d,))
    trade = _trade_stats()

    return {
        "date": d,
        "gate": {
            "score": score, "label": label, "position_limit": score,
            "allow": allow, "allow_desc": allow_desc,
            "note": "4/7 指标为实时值，收盘后会被修订（平均偏差约 10 分）",
            "limit_up": gate_limit_up, "limit_down": gate_limit_down, "broken": gate_broken,
            "height": gate_height, "first_board": gate_first, "two_plus": gate_two,
        },
        "emotion": {
            "score": score, "label": label, "desc": desc,
            "indexes": indexes,
            "amount": round(amount, 0),
            "amount_sh": round(amount_sh, 0) if amount_sh is not None else None,
            "amount_sz": round(amount_sz, 0) if amount_sz is not None else None,
            "up": up_m, "down": down_m, "flat": flat_m,
            "updated_at": market_time, "source": market_source, "market_date": market_date,
        },
        "temperature": {
            "limit_up": gate_limit_up, "limit_down": gate_limit_down, "broken": gate_broken,
            "height": gate_height, "promotion": round(promotion * 100, 1),
            "premium": premium, "red_rate": round(red_rate * 100, 1),
            "big_loss": round(big_loss * 100, 1),
        },
        "ladder": ladder_groups,
        "themes": themes,
        "dragon": dragon,
        "dragon_date": mk.get("dragon_date") if mk else "",
        "note": note["content"] if note else "",
        "trade": trade,
    }


def save_note(date, content):
    d = date or _date()
    now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    db.run("INSERT OR REPLACE INTO review_notes(date,content,updated_at) VALUES(?,?,?)",
           (d, content, now))
    return {"ok": True, "date": d}
