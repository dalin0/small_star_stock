"""QMT 式回测：日线选池（①/② + 首板/连板）+ 1 分钟线撮合买卖。

流程与 QMT首板 一致：
  1. 扫描日 D：池1 = 未涨停 + ①②；池2 = 涨停 + ①② + 近 30 日无涨停
  2. 次日 B：池内候选盘中涨幅 ≥ 9.7% 时买入（已封死的不追）
  3. 次日起：一字板封死持有（开板才卖），非一字竞价直接卖出；
     当天卖出后可按买入策略继续买（竞价卖出的当天即可再买，炸板卖出的要等卖出时点之后）；
     开盘前（竞价）涨幅已 ≥ 9.7% 的票排除，当天不买；
     选池可切换：两者 / 只打首板 / 只打一进二；
     每月最后一个交易日收盘清仓、当月不再开新仓，下月第一个交易日恢复
  4. 全仓、100 股整数倍、双边万 0.8 手续费

数据：StockDB 历史库（日线 / 1 分钟），本地缓存到 bt_daily、bt_min 两张表。
"""
import datetime
import json
import os
import threading
import time

import numpy as np

from . import db, stockdb_source

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RESULT_PATH = os.path.join(BASE, "data", "backtest.json")

FEE_RATE = 0.00008          # 万 0.8 单边
TRIGGER_PCT = 9.7           # 买入触发涨幅（与 QMT v1.0 一致）
SLIPPAGE = 0.0015           # 滑点（单边，0.15%）：买入上滑、卖出下滑
VOL_LIMIT = 0.25            # 单笔买入不超过该分钟成交量的 25%
YIJINER_BONUS = 0.005
YIJINER_MIN_AUCTION_HAND = 90000.0   # 一进二要拿 +0.5%，9:25 竞价量需 > 9 万手
LIMIT_RATIO = 0.10
LIMIT_EPS = 0.005
MIN_PRICE = 3.0
DD_WINDOW, DD_MIN, MA_LINE = 120, 0.15, 60
BOX_N1, BOX_AMP1, BOX_CHG1 = 30, 0.12, 0.10
BOX_N2, BOX_AMP2 = 60, 0.18
MIN_BARS = 61
FIRST_BOARD_LOOKBACK = 30

BT_START = "20260101"
SCHEMA = """
CREATE TABLE IF NOT EXISTS bt_daily (
  code TEXT, trade_date TEXT, open REAL, high REAL, low REAL, close REAL, volume REAL,
  PRIMARY KEY (code, trade_date)
);
CREATE TABLE IF NOT EXISTS bt_min (
  code TEXT, time TEXT, open REAL, high REAL, low REAL, close REAL, volume REAL,
  PRIMARY KEY (code, time)
);
"""
STATUS = {"running": False, "progress": 0, "msg": "空闲", "error": None, "result": None}
_MISS = {"n": 0}   # 分钟数据取不到的次数
_LOCK = threading.Lock()


def init():
    conn = db.connect()
    try:
        conn.executescript(SCHEMA)
        conn.commit()
    finally:
        conn.close()


# ---------------------------------------------------------------- 数据缓存
def daily_ready():
    r = db.one("SELECT COUNT(*) n, COUNT(DISTINCT code) c FROM bt_daily")
    return (r or {}).get("c", 0) >= 3000


def sync_daily(force=False, limit_codes=0):
    """把全部股票的日线灌进 bt_daily（约 3 分钟，首次必跑）。"""
    codes = [x["code"] for x in db.rows("SELECT code FROM stocks ORDER BY code")]
    if limit_codes:
        codes = codes[:limit_codes]
    have = {x["code"] for x in db.rows("SELECT DISTINCT code FROM bt_daily")} if not force else set()
    todo = [c for c in codes if c not in have]
    conn = db.connect()
    done = 0
    try:
        for i, code in enumerate(todo):
            bars = stockdb_source.fetch_kline(code, "1d", 500, "qfq", BT_START)
            if bars:
                conn.execute("DELETE FROM bt_daily WHERE code=?", (code,))
                conn.executemany(
                    "INSERT OR REPLACE INTO bt_daily(code,trade_date,open,high,low,close,volume)"
                    " VALUES(?,?,?,?,?,?,?)",
                    [(code, b["time"], b["open"], b["high"], b["low"], b["close"], b["volume"] or 0)
                     for b in bars if b.get("close") and b.get("time")])
                done += 1
            if (i + 1) % 200 == 0:
                conn.commit()
                STATUS["msg"] = "同步日线 %d/%d" % (i + 1, len(todo))
        # 股票名称/ST 用 stocks 表
        conn.commit()
    finally:
        conn.close()
    return {"codes": done, "total": len(todo)}


def _load_daily():
    """{code: {"dates":[...], "o":np, "h":np, "l":np, "c":np, "v":np}}"""
    conn = db.connect()
    try:
        cur = conn.execute("SELECT code,trade_date,open,high,low,close,volume "
                           "FROM bt_daily ORDER BY code,trade_date")
        out = {}
        cur_code, rows = None, []
        for code, d, o, h, l, c, v in cur:
            if code != cur_code:
                if cur_code and rows:
                    out[cur_code] = _pack(rows)
                cur_code, rows = code, []
            rows.append((d, o, h, l, c, v))
        if cur_code and rows:
            out[cur_code] = _pack(rows)
        return out
    finally:
        conn.close()


def _pack(rows):
    dates = [r[0] for r in rows]
    return {"dates": dates, "idx": {d: i for i, d in enumerate(dates)},
            "o": np.array([r[1] or 0 for r in rows], float),
            "h": np.array([r[2] or 0 for r in rows], float),
            "l": np.array([r[3] or 0 for r in rows], float),
            "c": np.array([r[4] or 0 for r in rows], float),
            "v": np.array([r[5] or 0 for r in rows], float)}


def load_min(code, d0, d1):
    """读 1 分钟线：本地 bt_min 优先；本地没有再走数据源；都拿不到就跳过（计数）。"""
    lo, hi = d0 + " 00:00", d1 + " 23:59"
    rows = db.rows("SELECT time,open,high,low,close,volume FROM bt_min WHERE code=? AND time>=? "
                   "AND time<=? ORDER BY time", (code, lo, hi))
    if rows:
        return [(r["time"], r["open"], r["high"], r["low"], r["close"], r["volume"] or 0) for r in rows]
    try:
        bars = stockdb_source.fetch_kline(code, "1m", 6000, "qfq",
                                          d0.replace("-", ""), d1.replace("-", ""))
    except Exception:
        bars = []
    bars = [b for b in bars if b.get("close")]
    if not bars:
        _MISS["n"] += 1          # 本地没有、数据源也拿不到 -> 跳过（不再抛异常）
        return []
    conn = db.connect()
    try:
        conn.executemany(
            "INSERT OR REPLACE INTO bt_min(code,time,open,high,low,close,volume) VALUES(?,?,?,?,?,?,?)",
            [(code, b["time"], b["open"], b["high"], b["low"], b["close"], b["volume"] or 0) for b in bars])
        conn.commit()
    finally:
        conn.close()
    return [(b["time"], b["open"], b["high"], b["low"], b["close"], b.get("volume") or 0)
            for b in bars if lo <= b["time"] <= hi]


# ---------------------------------------------------------------- 选池
def _types(daily):
    """每只股票逐日的 ①/②/涨停/近30日涨停 布尔数组。"""
    out = {}
    w = np.lib.stride_tricks.sliding_window_view
    for code, d in daily.items():
        c, h, l = d["c"], d["h"], d["l"]
        n = len(c)
        t1 = np.zeros(n, bool)
        t2 = np.zeros(n, bool)
        lim = np.zeros(n, bool)
        had = np.zeros(n, bool)
        if n > 1:
            prev = np.roll(c, 1)
            prev[0] = np.nan
            up = np.round(prev * (1 + LIMIT_RATIO), 2)
            lim = c >= up - 0.004
            lim[0] = False
        if n >= DD_WINDOW + 1:
            hi = w(h, DD_WINDOW).max(axis=1)          # i>=119
            ma = w(c, MA_LINE).mean(axis=1)           # i>=59
            dd = 1 - c[DD_WINDOW - 1:] / np.maximum(hi, 1e-9)
            t1[DD_WINDOW - 1:] = (dd >= DD_MIN) & (c[DD_WINDOW - 1:] < ma[DD_WINDOW - MA_LINE:])
        if n >= BOX_N1 + 1:
            hh = w(h, BOX_N1).max(axis=1)
            ll = np.maximum(w(l, BOX_N1).min(axis=1), 1e-9)
            amp30 = (hh - ll) / ll                     # i>=29
            chg30 = c[BOX_N1:] / np.maximum(c[:-BOX_N1], 1e-9) - 1
            t2[BOX_N1:] |= (amp30[1:] <= BOX_AMP1) & (np.abs(chg30) <= BOX_CHG1)
        if n >= BOX_N2 + 1:
            hh6 = w(h, BOX_N2).max(axis=1)
            ll6 = np.maximum(w(l, BOX_N2).min(axis=1), 1e-9)
            amp60 = (hh6 - ll6) / ll6                  # i>=59
            t2[BOX_N2 - 1:] |= amp60 <= BOX_AMP2
        if lim.any():
            cs = np.concatenate([[0], np.cumsum(lim)])
            for i in np.nonzero(lim)[0]:
                lo = max(0, i - FIRST_BOARD_LOOKBACK)
                had[i] = (cs[i] - cs[lo]) > 0
        out[code] = {"t1": t1, "t2": t2, "lim": lim, "had": had}
    return out


def _blacklist():
    try:
        return {r["code"] for r in db.rows("SELECT code FROM blacklist")}
    except Exception:
        return set()


def _pools(day_idx, daily, types, stocks):
    """扫描日 day 的池1 / 池2。"""
    p1, p2 = [], []
    for code, d in daily.items():
        i = d["idx"].get(day_idx)
        if i is None:
            continue
        info = stocks.get(code)
        if not info or info["is_st"] or "ST" in (info["name"] or "").upper():
            continue
        if float(d["c"][i] or 0) < MIN_PRICE:
            continue
        t = types.get(code)
        if not t:
            continue
        if t["lim"][i]:
            j = i - 1
            if j < 0:
                continue
            if not (t["t1"][j] or t["t2"][j]):
                continue
            if t["had"][i]:
                continue
            p2.append(code)
        else:
            if t["t1"][i] or t["t2"][i]:
                p1.append(code)
    _bl = _blacklist()
    return [c for c in p1 if c not in _bl], [c for c in p2 if c not in _bl]


# ---------------------------------------------------------------- 撮合
def auction_hand(code, day):
    """9:25 集合竞价成交量（手）。数据源为 1 分钟线首根（09:30）的量，单位换算成手。"""
    r = db.one("SELECT volume FROM bt_min WHERE code=? AND time LIKE ? ORDER BY time LIMIT 1",
               (code, day + "%"))
    return float((r or {}).get("volume") or 0) / 100.0


def _limit_price(bars, prev_close):
    """涨停价。复权后前收可能被四舍五入，导致按 1.1 算出的涨停价高 1 分钱；
    当日若长时间贴在比它低 1~2 分、且涨幅≥9.5% 的价位，则以该价位为真实涨停价。"""
    p1 = round(prev_close * (1 + LIMIT_RATIO), 2) if prev_close else 0
    if not bars or not prev_close or p1 <= 0:
        return p1
    mx = max((b[4] or 0) for b in bars)
    if mx <= 0:
        return p1
    gap = p1 - mx
    if 0.005 < gap <= 0.02 and mx / prev_close - 1 >= 0.095:
        hold = sum(1 for b in bars if b[4] and abs(b[4] - mx) < 0.005)
        if hold / float(len(bars)) >= 0.2:
            return round(mx, 2)
    return p1


def _trigger(bars, prev_close, up, not_before=None):
    """盘中涨幅首次达到 9.7% 的分钟；已封死（=涨停价）不追；not_before 之后才可买。
    开盘前（集合竞价）就已达到买入标准的票排除，当天不买。"""
    if not bars or not prev_close:
        return None
    open_px = bars[0][1] or bars[0][4]
    if open_px and open_px / prev_close - 1 >= TRIGGER_PCT / 100.0:
        return None
    for tm, o, h, l, c, *rest in bars:
        if not c or not prev_close:
            continue
        if not_before and tm <= not_before:
            continue
        if c >= up - LIMIT_EPS:
            if o >= up - LIMIT_EPS:
                continue                     # 一字/封死，不挂单
            price = min(up, max(o, round(prev_close * (1 + TRIGGER_PCT / 100.0), 2)))
            hit = {"time": tm, "price": round(price, 2)}
        elif c / prev_close - 1 >= TRIGGER_PCT / 100.0:
            hit = {"time": tm, "price": round(c, 2)}
        else:
            continue
        return hit
    return None


def _gain_at(bars, prev, hm, upto=None):
    """取某个时点（hm 分钟数，自 9:30 起）及之前最后一根 bar。"""
    target = 9 * 60 + 30 + hm
    last = None
    for b in bars:
        hh, mm = int(b[0][11:13]), int(b[0][14:16])
        if hh * 60 + mm <= target:
            last = b
        else:
            break
    return last


def _minute(b):
    return int(b[0][11:13]) * 60 + int(b[0][14:16]) - (9 * 60 + 30)


def _sim_sell(bars, prev_close, up):
    """卖出规则（T+1）。

    - 一字板（开盘即涨停）：封死持有，炸板（跌破涨停价-0.005）全卖；
    - 非一字：集合竞价直接卖出（按开盘价成交）。
    """
    if not bars or not prev_close:
        return {"sold": False, "reason": "无分钟数据"}
    open_px = bars[0][1] or bars[0][4]
    if not open_px:
        return {"sold": False, "reason": "无开盘价"}
    if open_px >= up - LIMIT_EPS:            # 一字板：持有，开板才卖
        for b in bars:
            if b[4] and b[4] < up - LIMIT_EPS:
                return {"sold": True, "time": b[0], "price": round(b[4], 2),
                        "reason": "一字板开板卖出"}
        return {"sold": False, "reason": "一字板封死持有"}
    # 非一字：竞价直接卖出，成交价取开盘价
    return {"sold": True, "time": bars[0][0], "price": round(open_px, 2),
            "reason": "竞价卖出（非一字）", "at_open": True}


# ---------------------------------------------------------------- 主流程
POOL_MODES = ("both", "first", "yijiner", "risk", "yj_ratio", "v2")
YJ_RATIO_MIN, YJ_RATIO_MAX = 0.10, 0.25   # 一进二竞价占比最优区间
RISK_FRAC = 0.5          # 风控版：单票基础仓位
RISK_THROTTLE_DD = 15.0  # 账户回撤达到 15% -> 仓位减半
RISK_RECOVER_DD = 8.0    # 回撤收窄到 8% 以内 -> 恢复




def _run_v2(start, end, capital, max_pos=2):
    """新规则回测（双仓）：
    - 买入：涨幅>=9.7% 触发，挂涨停价；开盘即涨停（一字）当天拉黑；最多同时持有 2 只，每只用一半权益
    - 卖出：次日一字板持有到炸板；非一字 9:24 挂跌停价（按开盘价成交）；月末未封板清仓
    """
    STATUS["msg"] = "计算特征"
    _MISS["n"] = 0
    daily = _load_daily()
    types = _types(daily)
    stocks = {r["code"]: r for r in db.rows("SELECT code,name,is_st FROM stocks")}
    all_days = _trading_days(daily)
    month_end = {all_days[k] for k in range(len(all_days))
                 if k == len(all_days) - 1 or all_days[k][:7] != all_days[k + 1][:7]}
    i0 = next((k for k, d in enumerate(all_days) if d >= start), None)
    if i0 is None:
        raise RuntimeError("起始日期超出数据范围")
    i1 = max(k for k, d in enumerate(all_days) if d <= end)
    days = all_days[max(0, i0 - 1):i1 + 1]

    cash = float(capital)
    pos = {}            # code -> dict(shares, cost, fee, buy_date, buy_time, pool, price)
    orders, curve = [], []
    total = len(days) - 1
    for i in range(total):
        D, B = days[i], days[i + 1]
        # ---------- 卖出 ----------
        for code in list(pos):
            p = pos[code]
            b = daily.get(code); j = b["idx"].get(B) if b else None
            if j is None or j < 1 or not b["c"][j]:
                continue
            prev = b["c"][j - 1]
            bars = load_min(code, B, B)
            up = _limit_price(bars, prev)
            res = _sim_sell(bars, prev, up)
            if res.get("sold"):
                sp = max(0.01, res["price"] * (1 - SLIPPAGE))
                amt = sp * p["shares"]; fee = amt * FEE_RATE
                cash += amt - fee
                pnl = (sp - p["cost"]) * p["shares"] - fee - p["fee"]
                orders.append({**p, "sell_date": B, "sell_time": res["time"][11:16],
                               "sell_price": round(sp, 2), "pnl": round(pnl, 2),
                               "ret": round(pnl / (p["cost"] * p["shares"]) * 100, 2),
                               "reason": res["reason"]})
                del pos[code]
        # 月末清仓
        if B in month_end and pos:
            for code in list(pos):
                p = pos[code]; b = daily.get(code); j = b["idx"].get(B) if b else None
                if j is None or not b["c"][j]:
                    continue
                price = round(b["c"][j] * (1 - SLIPPAGE), 2); amt = price * p["shares"]; fee = amt * FEE_RATE
                cash += amt - fee
                pnl = (price - p["cost"]) * p["shares"] - fee - p["fee"]
                orders.append({**p, "sell_date": B, "sell_time": "15:00", "sell_price": price,
                               "pnl": round(pnl, 2),
                               "ret": round(pnl / (p["cost"] * p["shares"]) * 100, 2),
                               "reason": "月末清仓"})
                del pos[code]
        # ---------- 买入 ----------
        if B not in month_end and len(pos) < max_pos:
            p1, p2 = _pools(D, daily, types, stocks)
            cand = {c: "首板候选" for c in p1}
            cand.update({c: "一进二" for c in p2})
            picks = []
            for code in cand:
                if code in pos:
                    continue
                b = daily.get(code); j = b["idx"].get(B) if b else None
                if j is None or j <= 0:
                    continue
                prev = b["c"][j - 1]; high = b["h"][j]
                if not prev or not high or high / prev - 1 < TRIGGER_PCT / 100:
                    continue
                bars = load_min(code, B, B)
                if not bars:
                    continue
                up = _limit_price(bars, prev)
                tk = _trigger(bars, prev, up)
                if not tk:
                    continue
                pct = b["c"][j] / prev - 1
                bonus = YIJINER_BONUS if (cand[code] == "一进二"
                                          and auction_hand(code, B) > YIJINER_MIN_AUCTION_HAND) else 0.0
                seal = ""
                for x in bars:
                    if x[4] and x[4] >= up - LIMIT_EPS:
                        seal = x[0][11:16]; break
                picks.append({"code": code, "pool": cand[code], **tk, "prev": prev,
                              "seal_time": seal, "eff": round((pct + bonus) * 100, 2)})
            picks.sort(key=lambda x: (x["time"], -x["eff"]))
            bars_of = {}
            for pk in picks:
                if pk["code"] not in bars_of:
                    bars_of[pk["code"]] = load_min(pk["code"], B, B)
            for pk in picks:
                if len(pos) >= max_pos:
                    break
                _up = round(float(pk.get("prev") or 0) * 1.1, 2) or 1e9
                price = round(min(_up, pk["price"] * (1 + SLIPPAGE)), 2)
                mv = 0.0
                for c2, p2 in pos.items():
                    bb = daily.get(c2); jj = bb["idx"].get(B) if bb else None
                    if jj is not None and bb["c"][jj]:
                        mv += bb["c"][jj] * p2["shares"]
                budget = (cash + mv) / max_pos
                lots = int(min(budget, cash) / (price * 100)) if price > 0 else 0
                if lots <= 0:
                    continue
                vol = lots * 100
                # 成交量约束：不超过触发那一分钟成交量的 VOL_LIMIT
                cap = 0
                for _b in bars_of.get(pk["code"], []):
                    if _b[0] == pk["time"]:
                        cap = int((_b[5] if len(_b) > 5 else 0) * VOL_LIMIT)
                        break
                if cap > 0 and vol > cap:
                    vol = max(0, cap // 100 * 100)
                if vol <= 0:
                    continue
                amt = price * vol; fee = amt * FEE_RATE
                if amt + fee > cash:
                    continue
                cash -= amt + fee
                info = stocks.get(pk["code"]) or {}
                pos[pk["code"]] = {"buy_date": B, "buy_time": pk["time"][11:16] + ":00",
                                   "code": pk["code"], "name": info.get("name") or pk["code"],
                                   "pool": pk["pool"], "buy_price": price, "cost": price,
                                   "fee": round(fee, 2), "shares": vol,
                                   "seal_time": pk.get("seal_time") or "",
                                   "trigger_pct": round((price / pk["prev"] - 1) * 100, 2)}
        # ---------- 净值 ----------
        mv = 0.0
        for c3, p3 in pos.items():
            b = daily.get(c3); j = b["idx"].get(B) if b else None
            if j is None and b:
                le = [k for k, d0 in enumerate(b["dates"]) if d0 <= B]
                j = le[-1] if le else None
            if j is not None and b["c"][j]:
                mv += b["c"][j] * p3["shares"]
        equity = cash + mv
        curve.append({"date": B, "equity": round(equity, 2), "pnl": round(equity - capital, 2),
                      "ret": round((equity / capital - 1) * 100, 2)})

    peak, mdd = capital, 0.0
    for p in curve:
        peak = max(peak, p["equity"])
        mdd = max(mdd, (peak - p["equity"]) / peak * 100)
    final = curve[-1]["equity"] if curve else capital
    wins = [o for o in orders if o["pnl"] > 0]
    return {
        "start": curve[0]["date"] if curve else days[0], "end": days[-1], "capital": round(capital, 2),
        "final": round(final, 2), "total_return": round((final / capital - 1) * 100, 2),
        "total_pnl": round(final - capital, 2), "trades": len(orders),
        "win_rate": round(len(wins) / len(orders) * 100, 1) if orders else 0.0,
        "avg_return": round(sum(o["ret"] for o in orders) / len(orders), 2) if orders else 0.0,
        "max_drawdown": round(mdd, 2),
        "max_win": round(max((o["pnl"] for o in orders), default=0), 2),
        "max_loss": round(min((o["pnl"] for o in orders), default=0), 2),
        "profit_factor": None, "orders": orders, "curve": curve, "holding": bool(pos),
        "fee_rate": FEE_RATE, "trigger_pct": TRIGGER_PCT, "slippage": SLIPPAGE, "vol_limit": VOL_LIMIT, "mode": "v2",
        "minute_misses": _MISS["n"], "max_positions": max_pos,
    }


def run(start=None, end=None, capital=100000.0, mode="both"):
    global STATUS
    with _LOCK:
        if STATUS["running"]:
            return {"ok": False, "error": "回测正在运行"}
        STATUS.update(running=True, progress=0, msg="加载日线", error=None, result=None)
    try:
        res = _run_v2(start, end, capital) if mode == "v2" else _run(start, end, capital, mode)
        STATUS.update(result=res, msg="完成", progress=100)
        try:
            with open(RESULT_PATH, "w", encoding="utf-8") as f:
                json.dump(res, f, ensure_ascii=False)
        except Exception:
            pass
        return {"ok": True}
    except Exception as e:
        STATUS.update(error=str(e), msg="失败")
        return {"ok": False, "error": str(e)}
    finally:
        STATUS.update(running=False)


def _trading_days(daily):
    s = set()
    for d in daily.values():
        s.update(d["dates"])
    return sorted(x for x in s if len(x) == 10)


def _run(start, end, capital, mode="both"):
    init()
    if not daily_ready():
        STATUS["msg"] = "首次同步日线（约 3 分钟）"
        sync_daily()
    STATUS["msg"] = "计算特征"
    _MISS["n"] = 0
    daily = _load_daily()
    types = _types(daily)
    stocks = {r["code"]: r for r in db.rows("SELECT code,name,is_st FROM stocks")}
    all_days = _trading_days(daily)
    if not all_days:
        raise RuntimeError("没有日线数据")
    month_end_all = {all_days[k] for k in range(len(all_days))
                     if k == len(all_days) - 1 or all_days[k][:7] != all_days[k + 1][:7]}
    start = start or all_days[0]
    end = end or all_days[-1]
    # start 作为“第一个买入日”：多带上前一个交易日做扫描日
    i0 = next((k for k, d in enumerate(all_days) if d >= start), 0)
    i1 = max(k for k, d in enumerate(all_days) if d <= end)
    days = all_days[max(0, i0 - 1):i1 + 1]
    if len(days) < 2:
        raise RuntimeError("回测区间太短")

    cash = float(capital)
    shares = 0
    cost = 0.0
    pos = None
    orders = []
    curve = []
    peak_eq, throttled = float(capital), False
    total = len(days) - 1
    # 每月最后一个交易日：清仓，且当天不开新仓，等下月第一个交易日再做
    month_end = month_end_all
    for i in range(total):
        D, B = days[i], days[i + 1]
        STATUS.update(progress=int(i / total * 100), msg="回测 %s → %s" % (D, B))

        # 1) 持仓：走卖出决策树；封死则继续持有（过夜），次日重判
        sold_time = None
        if pos:
            pb = daily.get(pos["code"])
            j = pb["idx"].get(B) if pb else None
            if j is not None and j >= 1 and pb["c"][j]:
                prev_close = pb["c"][j - 1]
                bars = load_min(pos["code"], B, B)
                up = _limit_price(bars, prev_close)
                res = _sim_sell(bars, prev_close, up)
                if res.get("sold"):
                    amount = res["price"] * shares
                    fee = amount * FEE_RATE
                    cash += amount - fee
                    pnl = (res["price"] - cost) * shares - fee - pos["fee"]
                    orders.append({**pos, "sell_date": B, "sell_time": res["time"][11:16],
                                   "sell_price": res["price"], "shares": shares,
                                   "pnl": round(pnl, 2),
                                   "ret": round(pnl / (cost * shares) * 100, 2),
                                   "reason": res["reason"]})
                    # 竞价卖出（开盘价成交）当天就可以再买；炸板卖出则要等卖出之后
                    sold_time = None if res.get("at_open") else res["time"]
                    shares, cost, pos = 0, 0.0, None

        # 1.5) 月末最后一个交易日：未卖掉的一律收盘清仓
        if pos and B in month_end:
            pb = daily.get(pos["code"])
            j = pb["idx"].get(B) if pb else None
            if j is not None and j >= 1 and pb["c"][j]:
                price = round(pb["c"][j], 2)
                amount = price * shares
                fee = amount * FEE_RATE
                cash += amount - fee
                pnl = (price - cost) * shares - fee - pos["fee"]
                orders.append({**pos, "sell_date": B, "sell_time": "15:00",
                               "sell_price": price, "shares": shares,
                               "pnl": round(pnl, 2),
                               "ret": round(pnl / (cost * shares) * 100, 2),
                               "reason": "月末清仓"})
                shares, cost, pos = 0, 0.0, None

        # 2) 买入：空仓即找买点（卖出后当天可继续买）；月末不买
        can_buy = (pos is None and B not in month_end)
        p1, p2 = (_pools(D, daily, types, stocks) if can_buy else ([], []))
        if mode == "first":
            p2 = []          # 只打首板
        elif mode == "yijiner":
            p1 = []          # 只打一进二
        elif mode == "risk":
            p2 = []          # 风控版：只打首板
        elif mode == "yj_ratio":
            # 首板照做；一进二只保留竞价占比 10%~25% 的，其余当日不买、也不进排行
            keep = []
            for code in p2:
                b = daily.get(code)
                j = (b or {}).get("idx", {}).get(B)
                if j is None or j < 1:
                    continue
                bars = load_min(code, B, B)
                if not bars:
                    continue
                prev_vol = (b["v"][j - 1] or 0) / 100.0
                hand = auction_hand(code, B)
                if prev_vol <= 0 or hand <= 0:
                    continue
                r = hand / prev_vol
                if YJ_RATIO_MIN <= r <= YJ_RATIO_MAX:
                    keep.append(code)
            p2 = keep
        cand = {}
        for code in p1:
            cand[code] = {"pool": "首板候选", "bonus": 0.0}
        for code in p2:
            cand[code] = {"pool": "一进二", "bonus": 0.0}
        if cand:
            picks = []
            for code, meta in cand.items():
                b = daily.get(code)
                j = b["idx"].get(B) if b else None
                if j is None or j <= 0:
                    continue
                prev_close = b["c"][j - 1]
                high = b["h"][j]
                if not prev_close or not high:
                    continue
                # 当日最高涨幅不到 9.5% 的，不可能触发，直接跳过
                if high / prev_close - 1 < TRIGGER_PCT / 100.0:
                    continue
                bars = load_min(code, B, B)
                if not bars:
                    continue
                up = _limit_price(bars, prev_close)
                t = _trigger(bars, prev_close, up, not_before=sold_time)
                if not t:
                    continue
                pct = b["c"][j] / prev_close - 1
                bonus = meta["bonus"]
                if meta["pool"] == "一进二" and auction_hand(code, B) > YIJINER_MIN_AUCTION_HAND:
                    bonus = YIJINER_BONUS      # 一进二且竞价量过 9 万手才加 0.5%
                seal = ""
                for x in bars:
                    if x[4] and x[4] >= up - LIMIT_EPS:
                        seal = x[0][11:16]
                        break
                picks.append({"code": code, **meta, **t, "prev_close": prev_close, "seal_time": seal,
                              "bonus": bonus,
                              "eff": round((pct + bonus) * 100, 2)})
            if picks:
                picks.sort(key=lambda x: (x["time"], -x["eff"]))
                best = picks[0]
                _up = round(float(best.get("prev_close") or 0) * 1.1, 2) or 1e9
                price = round(min(_up, best["price"] * (1 + SLIPPAGE)), 2)
                frac = 1.0
                if mode == "risk":
                    frac = RISK_FRAC * (0.5 if throttled else 1.0)
                lots = int(cash * frac / (price * 100)) if price > 0 else 0
                if lots > 0:
                    vol = lots * 100
                    _bars = load_min(best["code"], B, B)
                    _cap = 0
                    for _b in _bars:
                        if _b[0] == best["time"]:
                            _cap = int((_b[5] if len(_b) > 5 else 0) * VOL_LIMIT)
                            break
                    if _cap > 0 and vol > _cap:
                        vol = max(0, _cap // 100 * 100)
                    if vol <= 0:
                        lots = 0
                    amount = price * vol
                    fee = amount * FEE_RATE
                    if amount + fee <= cash:
                        cash -= amount + fee
                        shares, cost = vol, price
                        info = stocks.get(best["code"]) or {}
                        pos = {"buy_date": B, "buy_time": best["time"][11:16] + ":00",
                               "code": best["code"],
                               "name": info.get("name") or best["code"], "pool": best["pool"],
                               "buy_price": price, "fee": round(fee, 2),
                               "seal_time": best.get("seal_time") or "",
                               "trigger_pct": round((price / best["prev_close"] - 1) * 100, 2)}

        # 3) 收盘净值
        mv = 0.0
        if pos:
            b = daily.get(pos["code"])
            j = b["idx"].get(B) if b else None
            if j is None and b:
                le = [i for i, d0 in enumerate(b["dates"]) if d0 <= B]
                j = le[-1] if le else None
            if j is not None and b["c"][j]:
                mv = b["c"][j] * shares
        equity = cash + mv
        peak_eq = max(peak_eq, equity)
        dd_now = (peak_eq - equity) / peak_eq * 100 if peak_eq else 0
        if mode == "risk":
            if dd_now >= RISK_THROTTLE_DD:
                throttled = True
            elif dd_now <= RISK_RECOVER_DD:
                throttled = False
        curve.append({"date": B, "equity": round(equity, 2),
                      "pnl": round(equity - capital, 2),
                      "ret": round((equity / capital - 1) * 100, 2)})

    open_pos = None
    if pos:
        b = daily.get(pos["code"])
        j = None
        if b:
            le = [i for i, d0 in enumerate(b["dates"]) if d0 <= days[-1]]
            j = le[-1] if le else None
        last_px = b["c"][j] if (b is not None and j is not None) else cost
        pnl = (last_px - cost) * shares - pos["fee"]
        open_pos = {**pos, "sell_date": "", "sell_time": "", "sell_price": round(last_px, 2),
                    "shares": shares, "pnl": round(pnl, 2),
                    "ret": round(pnl / (cost * shares) * 100, 2) if cost else 0,
                    "reason": "回测结束仍持有（按收盘价计）"}
        orders.append(open_pos)

    wins = [o for o in orders if o["pnl"] > 0]
    losses = [o for o in orders if o["pnl"] <= 0]
    peak, mdd = capital, 0.0
    for p in curve:
        peak = max(peak, p["equity"])
        mdd = max(mdd, (peak - p["equity"]) / peak * 100)
    final = curve[-1]["equity"] if curve else capital
    return {
        "start": curve[0]["date"] if curve else days[0], "end": days[-1], "capital": round(capital, 2),
        "final": round(final, 2), "total_return": round((final / capital - 1) * 100, 2),
        "total_pnl": round(final - capital, 2),
        "trades": len(orders),
        "win_rate": round(len(wins) / len(orders) * 100, 1) if orders else 0.0,
        "avg_return": round(sum(o["ret"] for o in orders) / len(orders), 2) if orders else 0.0,
        "max_drawdown": round(mdd, 2),
        "max_win": round(max((o["pnl"] for o in orders), default=0), 2),
        "max_loss": round(min((o["pnl"] for o in orders), default=0), 2),
        "fee_rate": FEE_RATE, "trigger_pct": TRIGGER_PCT, "slippage": SLIPPAGE, "vol_limit": VOL_LIMIT, "holding": bool(open_pos), "mode": mode,
        "minute_misses": _MISS["n"],
        "yj_ratio_range": [YJ_RATIO_MIN, YJ_RATIO_MAX] if mode == "yj_ratio" else None,
        "risk_params": ({"frac": RISK_FRAC, "throttle_dd": RISK_THROTTLE_DD,
                         "recover_dd": RISK_RECOVER_DD} if mode == "risk" else None),
        "yijiner_bonus": YIJINER_BONUS, "yijiner_min_hand": YIJINER_MIN_AUCTION_HAND,
        "curve": curve, "orders": orders,
        "generated_at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }
