"""策略引擎：从 QMT首板 的 scan_pool1 / rank_pool1 / buy_pool1 / sell_pool1 移植。

数据为本地 SQLite；日线用于 scan 的 ①②/首板/连板，1 分钟/盘口缺失部分用确定性模拟并标注。
"""
import datetime
import random
import zlib

from . import db, market

# scan_pool1.py 参数
CFG = {
    "DD_WINDOW": 120, "DD_MIN": 0.15, "MA_LINE": 60,
    "BOX_N1": 30, "BOX_AMP1": 0.12, "BOX_CHG1": 0.10,
    "BOX_N2": 60, "BOX_AMP2": 0.18, "MIN_BARS": 61,
    "LIMIT_RATIO": 0.10, "FIRST_BOARD_LOOKBACK": 30,
    "MIN_PRICE": 3.0, "DATA_COUNT": 132,
    # buy_pool1.py 参数
    "TRIGGER_PCT": 9.5, "ASK_MULT": 2.0, "YIJINER_BONUS": 0.005,
    # sell_pool1.py 参数
    "SEAL_AMT_MIN": 1e7, "GAP_MIN": 0.01, "STOP_LOSS": 0.01,
    "WAIT_GAIN": 0.07, "LIMIT_EPS": 0.005,
}


def _prev_pool_date():
    """今天盘中要用的池 = 最近一个交易日之前那一天盘后扫出的池。

    例：2026-11-27（周五）盘中，用的是 2026-11-26 盘后扫出的池1/池2；
    2026-11-27 盘后扫出的池是给下一个交易日（11-30）用的。
    """
    latest = _date()
    row = db.one("SELECT MAX(trade_date) d FROM pool WHERE trade_date < ?", (latest,))
    d = (row or {}).get("d")
    return d or latest


def _date():
    m = db.one("SELECT value FROM meta WHERE key='trade_date'")
    return m["value"] if m else "2026-11-26"


def _bars(code, n=None):
    n = n or CFG["DATA_COUNT"]
    return db.rows("SELECT time,open,high,low,close,volume FROM klines "
                   "WHERE code=? AND period='1d' ORDER BY time", (code,))[-n:]


def _shape(c, h, l):
    out = {"types": [], "dd": None, "ma": None, "amp30": None, "chg30": None,
           "amp60": None, "chg60": None}
    n = len(c)
    if n < CFG["MIN_BARS"]:
        return out
    base = c[-1]
    if base <= 0:
        return out
    if n >= CFG["DD_WINDOW"]:
        hi = max(h[-CFG["DD_WINDOW"]:])
        if hi > 0:
            out["dd"] = 1.0 - base / hi
    if n >= CFG["MA_LINE"]:
        out["ma"] = sum(c[-CFG["MA_LINE"]:]) / CFG["MA_LINE"]

    def box(k):
        if n < k + 1:
            return None, None
        hh, ll = max(h[-k:]), min(l[-k:])
        if ll <= 0:
            return None, None
        b0 = c[-(k + 1)]
        return (hh - ll) / ll, (base / b0 - 1.0) if b0 > 0 else None

    out["amp30"], out["chg30"] = box(CFG["BOX_N1"])
    out["amp60"], out["chg60"] = box(CFG["BOX_N2"])
    t1 = (out["dd"] is not None and out["ma"] is not None
          and out["dd"] >= CFG["DD_MIN"] and base < out["ma"])
    t2a = (out["amp30"] is not None and out["chg30"] is not None
           and out["amp30"] <= CFG["BOX_AMP1"] and abs(out["chg30"]) <= CFG["BOX_CHG1"])
    t2b = (out["amp60"] is not None and out["amp60"] <= CFG["BOX_AMP2"])
    if t1:
        out["types"].append("①")
    if t2a or t2b:
        out["types"].append("②")
    return out


def _had_limit_recent(c, lookback):
    n = len(c)
    k = min(lookback, n - 1)
    for i in range(n - 1 - k, n - 1):
        if i < 1:
            continue
        up = round(c[i - 1] * (1 + CFG["LIMIT_RATIO"]), 2)
        if c[i] >= up - 0.004:
            return True
    return False


def _board_count(c):
    n = len(c)
    cnt, i = 0, n - 1
    while i >= 1:
        if c[i - 1] > 0 and c[i] / c[i - 1] - 1.0 >= 0.095:
            cnt += 1
            i -= 1
        else:
            break
    return max(cnt, 1)


def _rand_seal(code):
    rng = random.Random(zlib.crc32(("seal-" + code).encode()))
    if rng.random() < 0.75:
        t = 9 * 60 + 30 + rng.randint(0, 119)
    else:
        t = 13 * 60 + rng.randint(0, 117)
    return "%02d:%02d" % (t // 60, t % 60)


def _features(code):
    bars = _bars(code)
    if len(bars) < CFG["MIN_BARS"]:
        return None
    c = [b["close"] for b in bars]
    h = [b["high"] for b in bars]
    l = [b["low"] for b in bars]
    v = [b["volume"] for b in bars]
    last, prev = c[-1], c[-2]
    if last <= 0 or prev <= 0:
        return None
    up = round(prev * (1 + CFG["LIMIT_RATIO"]), 2)
    is_limit = last >= up - 0.004
    vol_ratio = None
    if len(v) >= 6:
        base = sum(v[-6:-1]) / 5.0
        if base > 0:
            vol_ratio = v[-1] / base
    sh = _shape(c[:-1], h[:-1], l[:-1]) if is_limit else _shape(c, h, l)
    return {"code": code, "close": last, "prev": prev, "up": up,
            "pct": last / prev - 1.0, "is_limit": is_limit,
            "vol_ratio": vol_ratio, "closes": c,
            "board_count": _board_count(c) if is_limit else 0, **sh}


def scan_pools():
    """按 scan_pool1.py 重建池1（首板候选）与池2（一进二候选）。"""
    date = _date()
    # 已回填过真实首封（HH:MM:SS）的，重扫时保留，避免又被模拟值覆盖
    prev_pool2 = {r["code"]: (r["seal_time"], r["open_times"] or 0) for r in db.rows(
        "SELECT code,seal_time,open_times FROM pool WHERE pool_type='yijiner' AND trade_date=?",
        (date,)) if len(str(r["seal_time"] or "")) >= 8}
    prev_ladder = {r["code"]: r for r in db.rows(
        "SELECT code,seal_time,open_times,fund,amount,is_leader,turnover,price FROM ladder "
        "WHERE trade_date=?", (date,))}
    stocks = db.rows("SELECT code,name,sector,price,prev_close,pct,turnover,is_st FROM stocks")
    pool1, pool2, limits_all = [], [], []
    for s in stocks:
        if s["is_st"] or "ST" in s["name"].upper() or "退" in s["name"]:
            continue
        if float(s["price"]) < CFG["MIN_PRICE"]:
            continue
        f = _features(s["code"])
        if not f:
            continue
        f.update(name=s["name"], sector=s["sector"], price=s["price"],
                 pct=s["pct"], turnover=s["turnover"])
        if f["is_limit"]:
            f["seal_time"] = _rand_seal(s["code"])
            rng = random.Random(zlib.crc32(("opens-" + s["code"]).encode()))
            f["open_times"] = rng.choice([0, 0, 0, 1, 2])
            limits_all.append(f)
            if not f["types"]:
                continue
            if _had_limit_recent(f["closes"], CFG["FIRST_BOARD_LOOKBACK"]):
                continue
            pool2.append(f)
        elif f["types"]:
            pool1.append(f)

    pool1.sort(key=lambda x: -x["pct"])
    pool2.sort(key=lambda x: (x["seal_time"], -(x["vol_ratio"] or 0)))

    db.run("DELETE FROM pool WHERE trade_date=?", (date,))
    for i, f in enumerate(pool1):
        db.run("INSERT INTO pool(pool_type,trade_date,code,rank,gain,turnover,pullback,box30,"
               "box60,trigger,priority) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
               ("first_board", date, f["code"], i + 1, round(f["pct"] / 100.0, 4),
                f["turnover"], f["dd"], f["amp30"], f["amp60"],
                "+".join(f["types"]), None))
    for i, f in enumerate(pool2):
        seal, opens = prev_pool2.get(f["code"], (f["seal_time"], f["open_times"]))
        db.run("INSERT INTO pool(pool_type,trade_date,code,rank,gain,turnover,seal_time,"
               "open_times,vol_ratio,trigger,priority) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
               ("yijiner", date, f["code"], i + 1, round(f["pct"] / 100.0, 4),
                f["turnover"], seal, opens,
                round(f["vol_ratio"], 2) if f["vol_ratio"] else None,
                "+".join(f["types"]), None))

    # 涨停梯队：所有涨停股（含连板），不只池2
    # 15:01 抓过真实涨停池时，把封单/成交额/龙头等实时字段带进落库
    peek = market.peek_ladder()
    zmap = {x["code"]: x for x in ((peek or {}).get("items") or [])}
    db.run("DELETE FROM ladder WHERE trade_date=?", (date,))
    for f in limits_all:
        hit = zmap.get(f["code"]) or {}
        pv = prev_ladder.get(f["code"]) or {}
        if len(str(pv.get("seal_time") or "")) >= 8:
            seal, opens = pv["seal_time"], pv.get("open_times") or 0
        else:
            seal, opens = f["seal_time"], f["open_times"]
        db.run("INSERT INTO ladder(trade_date,code,name,board_count,sector,seal_time,open_times,gain,"
               "fund,amount,is_leader,turnover,price) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
               (date, f["code"], f["name"], f["board_count"], f["sector"],
                seal, opens, round(f["pct"] / 100.0, 4),
                hit.get("fund") or pv.get("fund") or 0,
                hit.get("amount") or pv.get("amount") or 0,
                1 if hit.get("is_leader") else (pv.get("is_leader") or 0),
                hit.get("turnover") or pv.get("turnover") or 0,
                hit.get("price") or pv.get("price") or 0))
    return {"ok": True, "date": date, "first_board": len(pool1), "yijiner": len(pool2)}


def _ask_sum(code):
    """模拟卖一~卖三合计（手）。本地无逐笔盘口，用确定性随机代替。"""
    rng = random.Random(zlib.crc32(("ask-" + code).encode()))
    return rng.randint(100, 6000)


def rank_buy(cash=100000.0):
    """按 buy_pool1.py：首板/一进二一起按有效涨幅排序（一进二 +0.5%，同值优先），并判定可否买。"""
    date = _prev_pool_date()
    fb = db.rows("SELECT p.code,s.name,s.sector,s.price,s.prev_close,s.pct,p.turnover,p.trigger "
                 "FROM pool p JOIN stocks s ON s.code=p.code WHERE p.pool_type='first_board' AND p.trade_date=?", (date,))
    yj = db.rows("SELECT p.code,s.name,s.sector,s.price,s.prev_close,s.pct,p.turnover,p.seal_time,p.open_times,p.vol_ratio "
                 "FROM pool p JOIN stocks s ON s.code=p.code WHERE p.pool_type='yijiner' AND p.trade_date=?", (date,))
    items = []
    for r in fb:
        eff = float(r["pct"]) / 100.0
        items.append(dict(r, pool="first_board", pool_label="首板", eff_pct=round(eff * 100, 2)))
    for r in yj:
        eff = float(r["pct"]) / 100.0 + CFG["YIJINER_BONUS"]
        items.append(dict(r, pool="yijiner", pool_label="一进二", eff_pct=round(eff * 100, 2)))
    items.sort(key=lambda x: (-x["eff_pct"], 0 if x["pool"] == "yijiner" else 1, x["code"]))
    for i, it in enumerate(items):
        it["rank"] = i + 1
        up = round(float(it["prev_close"]) * (1 + CFG["LIMIT_RATIO"]), 2)
        it["up"] = up
        it["max_lots"] = int(cash / up / 100) if up > 0 else 0
        it["ask_sum"] = _ask_sum(it["code"])
        it["near_limit"] = float(it["pct"]) >= CFG["TRIGGER_PCT"]
        it["sealed"] = float(it["pct"]) >= 9.8
        it["buyable"] = (CFG["TRIGGER_PCT"] <= float(it["pct"]) < 9.8
                         and it["max_lots"] > 0 and it["ask_sum"] <= CFG["ASK_MULT"] * it["max_lots"])
        it["dist_limit"] = round(max(0.0, 10.0 - float(it["pct"])), 2)
    return {"updated_at": "", "list": items}


def sim_ask_sum(code):
    return _ask_sum(code)


def sell_signals():
    """按 sell_pool1.py 规则，对持仓给出模拟卖出决策（本地无真实竞价/盘口，用确定性模拟）。"""
    pos = db.rows("SELECT pos.code,s.name,s.price,s.prev_close,s.pct,pos.volume,pos.available,pos.cost "
                  "FROM positions pos JOIN stocks s ON s.code=pos.code")
    out = []
    for p in pos:
        code = p["code"]
        rng = random.Random(zlib.crc32(("sell-" + code).encode()))
        g25 = rng.uniform(-0.03, 0.06)
        v25 = rng.randint(0, 200000)
        is_yizi = g25 >= 0.098
        seal_amt = rng.uniform(0, 3e7)
        p32 = g25 + rng.uniform(-0.02, 0.03)
        p35 = p32 + rng.uniform(-0.02, 0.04)
        p39 = p35 + rng.uniform(-0.02, 0.04)

        if is_yizi:
            if seal_amt < CFG["SEAL_AMT_MIN"]:
                decision, reason = "卖出", "一字板封单 < 1000万"
            else:
                decision, reason = "持有", "一字板封单 ≥ 1000万（开板则卖）"
        elif g25 < CFG["GAP_MIN"]:
            if p32 <= -CFG["STOP_LOSS"]:
                decision, reason = "卖出", "9:32 前跌破 -1%"
            elif p32 <= CFG["GAP_MIN"]:
                decision, reason = "卖出", "9:32 涨幅 ≤ 1%"
            elif p35 < CFG["WAIT_GAIN"]:
                decision, reason = "卖出", "9:35 涨幅 < 7%"
            elif p39 < 0.098:
                decision, reason = "卖出", "9:39 未涨停"
            else:
                decision, reason = "持有", "9:35 ≥7% 且 9:39 未触发卖出"
        else:
            if p35 < CFG["WAIT_GAIN"]:
                decision, reason = "卖出", "9:35 涨幅 < 7%"
            elif p39 < 0.098:
                decision, reason = "卖出", "9:39 未涨停"
            else:
                decision, reason = "持有", "高开且未触发卖出"

        out.append({"code": code, "name": p["name"], "decision": decision, "reason": reason,
                    "g25": round(g25 * 100, 2), "v25": v25,
                    "p32": round(p32 * 100, 2), "p35": round(p35 * 100, 2), "p39": round(p39 * 100, 2),
                    "is_yizi": is_yizi, "seal_amt": round(seal_amt / 10000.0, 0)})
    return out


def _is_red_doji(o, h, l, c):
    """红色十字星：收盘 > 开盘、实体很小、上下影线明显。"""
    if c <= o:
        return False
    rng = h - l
    if rng <= 0 or c <= 0:
        return False
    body = c - o
    if body / c > 0.006:
        return False
    if body > 0.35 * rng:
        return False
    if (h - c) < body * 0.8 or (o - l) < body * 0.8:
        return False
    return True


def scan_doji():
    """十字星首板：连续跌 2/3 天 → 红色十字星 → 1~2 日内首板。"""
    stocks = db.rows("SELECT code,name,sector,price,pct,is_st FROM stocks")
    found = {}
    for s in stocks:
        if s["is_st"] or "ST" in s["name"].upper() or "退" in s["name"]:
            continue
        bars = _bars(s["code"], 80)
        if len(bars) < 40:
            continue
        o = [b["open"] for b in bars]
        h = [b["high"] for b in bars]
        l = [b["low"] for b in bars]
        c = [b["close"] for b in bars]
        n = len(c)
        for i in range(4, n - 1):
            down = 0
            j = i - 1
            while j >= 1 and c[j] < c[j - 1] and down < 3:
                down += 1
                j -= 1
            if down < 2:
                continue
            if not _is_red_doji(o[i], h[i], l[i], c[i]):
                continue
            for k in (i + 1, i + 2):
                if k >= n:
                    break
                if c[k] >= round(c[k - 1] * (1 + CFG["LIMIT_RATIO"]), 2) - 0.004 \
                        and not _had_limit_recent(c[:k], CFG["FIRST_BOARD_LOOKBACK"]):
                    found[s["code"]] = {
                        "code": s["code"], "name": s["name"], "sector": s["sector"],
                        "price": s["price"], "pct": s["pct"], "down_days": down,
                        "doji_date": bars[i]["time"], "board_date": bars[k]["time"],
                        "gap": k - i,
                        "board_pct": round((c[k] / c[k - 1] - 1) * 100, 2),
                        "doji_open": round(o[i], 2), "doji_close": round(c[i], 2),
                        "doji_high": round(h[i], 2), "doji_low": round(l[i], 2),
                    }
                    break
    out = sorted(found.values(), key=lambda x: (x["board_date"], x["code"]), reverse=True)
    return {"count": len(out), "list": out}


def scan_doji_pending():
    """十字星首板待启动：连跌 2/3 天 → 红色十字星（最后 1~2 根内），首板还没出现。"""
    stocks = db.rows("SELECT code,name,sector,price,pct,is_st FROM stocks")
    found = {}
    for s in stocks:
        if s["is_st"] or "ST" in s["name"].upper() or "退" in s["name"]:
            continue
        bars = _bars(s["code"], 60)
        if len(bars) < 30:
            continue
        o = [b["open"] for b in bars]
        h = [b["high"] for b in bars]
        l = [b["low"] for b in bars]
        c = [b["close"] for b in bars]
        n = len(c)
        for i in (n - 1, n - 2):
            if i < 4:
                continue
            down = 0
            j = i - 1
            while j >= 1 and c[j] < c[j - 1] and down < 3:
                down += 1
                j -= 1
            if down < 2:
                continue
            if not _is_red_doji(o[i], h[i], l[i], c[i]):
                continue
            if i == n - 2:
                if c[n - 1] >= round(c[n - 2] * (1 + CFG["LIMIT_RATIO"]), 2) - 0.004:
                    continue
            found[s["code"]] = {
                "code": s["code"], "name": s["name"], "sector": s["sector"],
                "price": s["price"], "pct": s["pct"], "down_days": down,
                "doji_date": bars[i]["time"], "days_since": n - 1 - i,
                "window_left": 2 - (n - 1 - i),
                "doji_open": round(o[i], 2), "doji_close": round(c[i], 2),
                "doji_high": round(h[i], 2), "doji_low": round(l[i], 2),
            }
            break
    out = sorted(found.values(), key=lambda x: (x["days_since"], -x["down_days"], x["code"]))
    return {"count": len(out), "list": out}
