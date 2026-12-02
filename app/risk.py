# -*- coding: utf-8 -*-
"""交易风控（借鉴 vnpy RiskManager）

规则：
  1. 单日最大亏损（占总资产 %）→ 触发后当天停止开新仓
  2. 连续亏损笔数上限 → 触发后当天停止开新仓
  3. 单票最大占比 → 买入时限制单笔金额
配置存在 meta 表，可在页面调整。
"""
import datetime

from . import db

DEFAULTS = {"daily_loss_limit": 5.0, "max_streak_loss": 3, "max_single_pct": 100.0}


def _get(key):
    r = db.one("SELECT value FROM meta WHERE key=?", ("risk_" + key,))
    if not r:
        return DEFAULTS[key]
    try:
        return float(r["value"])
    except Exception:
        return DEFAULTS[key]


def config():
    return {k: _get(k) for k in DEFAULTS}


def set_config(d):
    for k, v in (d or {}).items():
        if k in DEFAULTS:
            db.run("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)", ("risk_" + k, str(v)))
    return config()


def _orders_today():
    today = datetime.date.today().strftime("%Y-%m-%d")
    return db.rows("SELECT side,code,name,price,volume,amount FROM sim_orders WHERE trade_date=?", (today,))


def stats():
    """当日已实现盈亏与连续亏损笔数（按卖出记录顺序）。"""
    rows = _orders_today()
    buys, pnl, streak, closed = {}, 0.0, 0, []
    for o in rows:
        if o["side"] == "buy":
            buys[o["code"]] = o["amount"]
        elif o["code"] in buys:
            p = o["amount"] - buys[o["code"]]
            pnl += p
            closed.append(round(p, 2))
            del buys[o["code"]]
    for p in reversed(closed):
        if p < 0:
            streak += 1
        else:
            break
    return {"realized_pnl": round(pnl, 2), "closed": len(closed), "loss_streak": streak}


def check(capital=99160.0):
    """返回 (ok, reason, detail)"""
    cfg = config()
    st = stats()
    limit = -abs(float(capital) * cfg["daily_loss_limit"] / 100.0)
    if st["realized_pnl"] <= limit:
        return False, "当日亏损 %.2f 已达上限 %.1f%%" % (st["realized_pnl"], cfg["daily_loss_limit"]), st
    if cfg["max_streak_loss"] and st["loss_streak"] >= int(cfg["max_streak_loss"]):
        return False, "连续亏损 %d 笔，暂停开仓" % st["loss_streak"], st
    return True, "", st
