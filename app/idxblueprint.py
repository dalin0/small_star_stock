# -*- coding: utf-8 -*-
"""指数蓝图（本地版）：不依赖 StockDB，用本地日线 + 市值/成交额权重重算板块指数。

口径：
  · 基期 1000 点，起点往前取 days 个交易日
  · 权重：等权(eq) / 流通市值(float_cap) / 总市值(market_cap) / 成交额(amount)
  · 每日指数 = 前一日指数 × (1 + Σ w_i × r_i)，权重在基期固定（不再平衡）
  · 停牌（当日无成交）按 0 收益处理
"""
import datetime

from . import db

WEIGHTS = {"eq": "等权", "fc": "流通市值加权", "mc": "总市值加权", "amt": "成交额加权"}


def _dates(days, total=None):
    """取最近 N 个交易日；末尾剔除覆盖不足（<80%）的日期，避免只用少数票算指数。"""
    rows = db.rows("SELECT trade_date d, COUNT(*) n FROM bt_daily GROUP BY trade_date "
                   "ORDER BY trade_date DESC LIMIT ?", (int(days) + 12,))
    if not rows:
        return []
    need = int((total or 3000) * 0.8)
    good = [r["d"] for r in rows if r["n"] >= need]
    dates = sorted(good[: int(days) + 1])
    return dates


def _members():
    out = []
    for r in db.rows("SELECT code,name,sector,market_cap,float_cap,amount FROM stocks"):
        if not r["sector"]:
            continue
        out.append(r)
    return out


def _weights(members, mode):
    w = {}
    for m in members:
        if mode == "fc":
            v = float(m["float_cap"] or 0)
        elif mode == "mc":
            v = float(m["market_cap"] or 0)
        elif mode == "amt":
            v = float(m["amount"] or 0)
        else:
            v = 1.0
        w[m["code"]] = v
    s = sum(w.values())
    if s <= 0:
        n = len(w) or 1
        return {c: 1.0 / n for c in w}
    return {c: v / s for c, v in w.items()}


def _series(codes, dates, weights):
    """返回 [(date, value)]，基期 1000。"""
    if not codes or len(dates) < 2:
        return []
    marks = ",".join("?" * len(codes))
    rows = db.rows("SELECT code,trade_date,close FROM bt_daily WHERE trade_date>=? AND code IN (" + marks + ")",
                   tuple([dates[0]] + list(codes)))
    close = {}
    for r in rows:
        if r["close"]:
            close.setdefault(r["code"], {})[r["trade_date"]] = float(r["close"])
    val = 1000.0
    out = [(dates[0], round(val, 2))]
    last = {}
    for c in codes:
        series = close.get(c) or {}
        if dates[0] in series:
            last[c] = series[dates[0]]
    for i in range(1, len(dates)):
        d1 = dates[i]
        acc, wsum = 0.0, 0.0
        for c in codes:
            series = close.get(c) or {}
            p1 = series.get(d1)
            p0 = last.get(c)
            if p1 is None:
                continue                      # 停牌：当日收益按 0 处理
            if p0 is None:
                last[c] = p1                   # 新上市/缺基期：从今天开始计入
                continue
            acc += weights.get(c, 0) * (p1 / p0 - 1.0)
            wsum += weights.get(c, 0)
            last[c] = p1
        if wsum > 0:
            val *= (1 + acc / wsum)
        out.append((d1, round(val, 2)))
    return out


def _pct(series, n):
    if len(series) <= n:
        return None
    a = series[-1][1]
    b = series[-1 - n][1]
    return round((a / b - 1) * 100, 2) if b else None


def build(days=60, mode="eq", min_members=5):
    members0 = _members()
    dates = _dates(days, total=len(members0))
    if len(dates) < 2:
        return {"days": 0, "mode": mode, "boards": [], "all": None}
    members = members0
    by_sector = {}
    for m in members:
        by_sector.setdefault(m["sector"], []).append(m)

    boards = []
    for sector, ms in by_sector.items():
        if len(ms) < int(min_members):
            continue
        codes = [m["code"] for m in ms]
        w = _weights(ms, mode)
        s = _series(codes, dates, w)
        if len(s) < 2:
            continue
        boards.append({
            "name": sector, "count": len(ms),
            "pct1": _pct(s, 1), "pct5": _pct(s, 5), "pct20": _pct(s, 20),
            "value": s[-1][1], "series": s,
        })

    w_all = _weights(members, mode)
    s_all = _series([m["code"] for m in members], dates, w_all)
    allx = {"name": "全市场", "count": len(members),
            "pct1": _pct(s_all, 1), "pct5": _pct(s_all, 5), "pct20": _pct(s_all, 20),
            "value": s_all[-1][1] if s_all else None, "series": s_all}
    boards.sort(key=lambda b: -(b["pct1"] or -99))
    return {"days": len(dates) - 1, "mode": mode, "dates": dates,
            "all": allx, "boards": boards, "weight_name": WEIGHTS.get(mode, mode)}


def summary(days=60, mode="eq"):
    d = build(days, mode)
    return {"mode": d["mode"], "weight_name": d["weight_name"], "days": d["days"],
            "all": {k: v for k, v in (d["all"] or {}).items() if k != "series"},
            "boards": [{k: v for k, v in b.items() if k != "series"} for b in d["boards"]]}


def board(name, days=60, mode="eq"):
    d = build(days, mode)
    if name in ("全市场", "ALL"):
        return d["all"]
    for b in d["boards"]:
        if b["name"] == name:
            return b
    return None
