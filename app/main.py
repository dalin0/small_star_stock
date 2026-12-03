"""Small Star Stock —— 股票后台面板监控系统（FastAPI 后端）。"""
import csv
import os
import threading
import datetime
import io
import json
import time
import random
import zlib
from contextlib import asynccontextmanager

import pandas as pd
from fastapi import Body, FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import db, seed, strategy, review, tushare_source, market, news as news_source, scheduler, stockdb_source, backtest, mytrade, auction, simtrade, zhaban, tickfeed, orderbook, engine, recorder, risk, multi_kline, tencent, idxblueprint, sina_kline

BASE = db.os.path.dirname(db.os.path.dirname(db.os.path.abspath(__file__)))
STATIC = db.os.path.join(BASE, "static")


@asynccontextmanager
async def lifespan(app):
    db.init_db()
    seed.seed()
    scheduler.start()
    simtrade.start()
    recorder.start()

    def _warm():
        """启动后后台预热：涨停梯队、竞价占比、池内报价，避免首屏卡顿。"""
        import time as _t
        try:
            market.fetch_market()
        except Exception:
            pass
        try:
            d = (db.one("SELECT MAX(trade_date) d FROM bt_daily") or {}).get("d")
            if d:
                auction.ratios([], d, allow_live=False)
                auction._full_map(d)
        except Exception:
            pass
        try:
            codes = [r["code"] for r in db.rows("SELECT code FROM stocks")]
            market._sina_quotes(codes)
        except Exception:
            pass
        import requests as _rq
        time.sleep(3)          # 等 uvicorn 真正监听
        for path in ("/api/rank/live?limit=50", "/api/pool/first-board?limit=500",
                     "/api/pool/yijiner", "/api/doji/pending", "/api/doji/scan"):
            try:
                _rq.get("http://127.0.0.1:8008" + path, timeout=90,
                        proxies={"http": None, "https": None})
            except Exception:
                pass
        print("[预热] 完成", flush=True)

    threading.Thread(target=_warm, daemon=True, name="warmup").start()
    yield


app = FastAPI(title="Small Star Stock", lifespan=lifespan)

_CACHE_PATHS = {"/api/pool/first-board", "/api/pool/yijiner", "/api/doji/pending",
                "/api/doji/scan", "/api/rank/live"}
_POOL_CACHE = {}


@app.middleware("http")
async def _cache_mw(request, call_next):
    """选股类 GET：20 秒内直出；20~180 秒返回旧数据并后台刷新（切页面永远秒开）。"""
    if request.method != "GET" or request.url.path not in _CACHE_PATHS:
        return await call_next(request)
    key = (request.url.path, request.url.query)
    now = time.time()
    hit = _POOL_CACHE.get(key)
    if hit:
        age = now - hit[0]
        if age < 20:
            return Response(content=hit[1], media_type=hit[2], headers={"X-Cache": "HIT"})
        if age < 180:
            def _bg():
                import asyncio
                try:
                    asyncio.run(_refresh(key, request.url.path, request.url.query))
                except Exception:
                    pass
            threading.Thread(target=_bg, daemon=True).start()
            return Response(content=hit[1], media_type=hit[2],
                            headers={"X-Cache": "STALE", "X-Age": "%.0f" % age})
    resp = await call_next(request)
    body = b"".join([c async for c in resp.body_iterator])
    ctype = resp.headers.get("content-type", "application/json")
    _POOL_CACHE[key] = (now, body, ctype)
    if len(_POOL_CACHE) > 40:
        for k in list(_POOL_CACHE)[:20]:
            _POOL_CACHE.pop(k, None)
    return Response(content=body, media_type=ctype)


async def _refresh(key, path, query):
    """后台刷新一次缓存（直接走内部函数，避免再发 HTTP）。"""
    from urllib.parse import parse_qs
    qs = parse_qs(query or "")
    args = {k: v[0] for k, v in qs.items()}
    if path == "/api/pool/first-board":
        val = pool_first_board(**{k: (int(v) if k == "limit" else v) for k, v in args.items()})
    elif path == "/api/pool/yijiner":
        val = pool_yijiner(**args)
    elif path == "/api/doji/pending":
        val = doji_pending()
    elif path == "/api/doji/scan":
        val = doji_scan()
    elif path == "/api/rank/live":
        val = rank_live(**{k: (int(v) if k == "limit" else v) for k, v in args.items()})
    else:
        return
    body = json.dumps(val, ensure_ascii=False, default=str).encode()
    _POOL_CACHE[key] = (time.time(), body, "application/json")


app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])


# ============================== 工具 ==============================
def latest_date():
    m = db.one("SELECT value FROM meta WHERE key='trade_date'")
    return m["value"] if m else seed.TRADE_DATE


def market_status():
    now = datetime.datetime.now()
    if now.weekday() >= 5:
        return "休市"
    hm = now.hour * 100 + now.minute
    if 930 <= hm <= 1130 or 1300 <= hm <= 1500:
        return "交易中"
    if hm < 930:
        return "盘前"
    return "已收盘"


def _resample(daily, period):
    df = pd.DataFrame(daily)
    if df.empty:
        return []
    df["time"] = pd.to_datetime(df["time"])
    df = df.set_index("time")
    rule = {"1w": "W-FRI", "1M": "ME"}[period]
    agg = df.resample(rule).agg({
        "open": "first", "high": "max", "low": "min", "close": "last",
        "volume": "sum", "amount": "sum", "turnover": "last",
    }).dropna(subset=["open"])
    out = []
    for ts, r in agg.iterrows():
        out.append({
            "time": ts.strftime("%Y-%m-%d"),
            "open": round(float(r["open"]), 2), "high": round(float(r["high"]), 2),
            "low": round(float(r["low"]), 2), "close": round(float(r["close"]), 2),
            "volume": float(r["volume"] or 0), "amount": float(r["amount"] or 0),
            "turnover": float(r["turnover"] or 0),
        })
    return out


def _session_times(step, n):
    times = []
    t = datetime.datetime(2026, 11, 26, 9, 30)
    end = datetime.datetime(2026, 11, 26, 15, 0)
    while len(times) < n and t <= end:
        times.append(t.strftime("%H:%M"))
        t += datetime.timedelta(minutes=step)
        if t.hour == 11 and t.minute >= 30:
            t = datetime.datetime(2026, 11, 26, 13, 0)
    return times


def _gen_minute(code, price, period):
    step = {"1m": 1, "5m": 5, "15m": 15, "30m": 30}[period]
    n = 240 if step == 1 else (96 if step == 5 else (32 if step == 15 else 16))
    rng = random.Random(zlib.crc32((code + period).encode()))
    times = _session_times(step, n)
    closes = []
    p = price * (0.97 + rng.random() * 0.02)
    for _ in times:
        p = max(0.3, p * (1 + rng.gauss(0, 0.0009 * step)))
        closes.append(p)
    k = price / closes[-1] if closes else 1
    closes = [c * k for c in closes]
    out = []
    prev = closes[0]
    for i, tm in enumerate(times):
        c = closes[i]
        o = prev
        h = max(o, c) * (1 + abs(rng.gauss(0, 0.001)))
        l = min(o, c) * (1 - abs(rng.gauss(0, 0.001)))
        v = 200 + rng.random() * 4000
        out.append({"time": tm, "open": round(o, 2), "high": round(h, 2),
                    "low": round(l, 2), "close": round(c, 2),
                    "volume": round(v, 0), "amount": round(v * 100 * c, 0), "turnover": 0})
        prev = c
    return out


def _kline(code, period, limit=240):
    if period == "1d":
        rs = db.rows("SELECT time,open,high,low,close,volume,amount,turnover FROM klines "
                     "WHERE code=? AND period='1d' ORDER BY time", (code,))
        return rs[-limit:]
    if period in ("1w", "1M"):
        daily = db.rows("SELECT time,open,high,low,close,volume,amount,turnover FROM klines "
                        "WHERE code=? AND period='1d' ORDER BY time", (code,))
        return _resample(daily, period)[-limit:]
    if period in ("1m", "5m", "15m", "30m"):
        s = db.one("SELECT price FROM stocks WHERE code=?", (code,))
        if not s:
            return []
        return _gen_minute(code, float(s["price"]), period)
    return []


def _stock(code):
    s = db.one("SELECT * FROM stocks WHERE code=?", (code,))
    if not s:
        raise HTTPException(404, "股票不存在")
    return s


# ============================== 概览 ==============================
@app.get("/api/overview")
def overview():
    d = latest_date()
    return {
        "trade_date": d,
        "built_at": (db.one("SELECT value FROM meta WHERE key='built_at'") or {}).get("value", ""),
        "market_status": market_status(),
        "index": {"name": "上证指数", "value": 3350.12, "pct": 0.42},
        "counts": {
            "stocks": (db.one("SELECT COUNT(*) n FROM stocks") or {}).get("n", 0),
            "first_board": (db.one("SELECT COUNT(*) n FROM pool WHERE pool_type='first_board' AND trade_date=?", (d,)) or {}).get("n", 0),
            "yijiner": (db.one("SELECT COUNT(*) n FROM pool WHERE pool_type='yijiner' AND trade_date=?", (d,)) or {}).get("n", 0),
            "ladder": (db.one("SELECT COUNT(*) n FROM ladder WHERE trade_date=?", (d,)) or {}).get("n", 0),
            "positions": (db.one("SELECT COUNT(*) n FROM positions") or {}).get("n", 0),
        },
    }


# ============================== 选股池 ==============================
def _cached(key, ttl, fn):
    """轻量响应缓存：同一 key 在 ttl 秒内直接返回。"""
    now = time.time()
    hit = _POOL_CACHE.get(key)
    if hit and now - hit[0] < ttl:
        return hit[1]
    val = fn()
    _POOL_CACHE[key] = (now, val)
    if len(_POOL_CACHE) > 40:
        for k in list(_POOL_CACHE)[:20]:
            _POOL_CACHE.pop(k, None)
    return val


@app.get("/api/pool/first-board")
def pool_first_board(date: str = "", limit: int = 0):
    # 首板选股池 = 池1（扫描当日未涨停 + ①/②，次日首板候选）
    d = date or strategy._prev_pool_date()
    total = (db.one("SELECT COUNT(*) n FROM pool WHERE pool_type='first_board' AND trade_date=?", (d,)) or {}).get("n", 0)
    sql = ("SELECT p.rank,p.code,s.name,s.sector,s.price,s.pct,p.turnover,p.pullback,p.box30,p.box60,"
           "p.trigger,p.priority FROM pool p JOIN stocks s ON s.code=p.code "
           "WHERE p.pool_type='first_board' AND p.trade_date=? ORDER BY p.priority DESC, p.rank")
    if limit and limit > 0:
        rows = db.rows(sql + " LIMIT ?", (d, min(limit, 2000)))
    else:
        rows = db.rows(sql, (d,))
    codes = [r["code"] for r in rows]
    aratio, _auc_date = auction.ratios_nearest(codes, _d_iso(d))
    if not aratio:
        aratio = auction.morning_ratios(codes)
    _ZB = zhaban.get_map(codes)
    quotes = market._sina_quotes(codes)
    mk = market.fetch_market() or {}
    _now = datetime.datetime.now()
    _hm0 = _now.hour * 100 + _now.minute
    _preopen = 915 <= _hm0 < 925
    _today8 = _now.strftime("%Y%m%d")
    _mk8 = str(mk.get("date") or "").replace("-", "")
    _live = (_now.hour * 100 + _now.minute) >= 930 and _mk8 == _today8
    zt_map = {x["code"]: x for x in (mk.get("ladder") or [])} if _live else {}
    out = []
    for r in rows:
        dct = dict(r)
        q = quotes.get(dct["code"])
        dct["open_pct"] = q["open_pct"] if q else None
        if q:
            dct["pct"] = q["pct"]
        if _preopen:
            dct["pct"] = None
            dct["open_pct"] = None
        hit = zt_map.get(dct["code"])
        _st = market.seal_time_seconds(d, dct["code"], hit["seal_time"] if hit else "")
        if not _st:
            # 池1 是未涨停候选：兜底显示最近一次涨停时间
            row = db.one("SELECT seal_time FROM ladder WHERE code=? AND seal_time<>'' "
                         "ORDER BY trade_date DESC LIMIT 1", (dct["code"],))
            _st = (row or {}).get("seal_time") or ""
        dct["seal_time"] = _norm_seal(_st, int(hit.get("open_times") or 0) if hit else 0)
        dct["open_times"] = int(hit.get("open_times") or 0) if hit else 0
        dct["auc_ratio"] = aratio.get(dct["code"])
        dct["auc_date"] = _auc_date
        _z = _ZB.get(dct["code"]) or {}
        dct["zhaban_rate"] = _z.get("rate")
        dct["seal_rate"] = _z.get("seal_rate")
        dct["touch_rate"] = _z.get("touch_rate")
        dct["level"] = _z.get("level")
        tr = dct.get("trigger") or ""
        dct["both"] = ("①" in tr and "②" in tr)
        out.append(dct)
    # ①+② 同时满足的排最前，其次看涨幅
    out.sort(key=lambda x: (
        0 if x.get("seal_time") else 1,          # 有涨停时间的排前面
        x.get("seal_time") or "99:99:99",         # 按涨停时间升序
        0 if x.get("both") else 1,
        -(x.get("pct") or 0)))
    return {"total": total, "list": out}


@app.get("/api/pool/yijiner")
def pool_yijiner(date: str = ""):
    # 一进二池 = 上一工作日的首板（池2：涨停 + ①②）
    d = date or strategy._prev_pool_date()
    rows = db.rows("SELECT p.rank,p.code,s.name,s.sector,s.price,s.pct,p.turnover,p.vol_ratio,p.trigger "
                   "FROM pool p JOIN stocks s ON s.code=p.code "
                   "WHERE p.pool_type='yijiner' AND p.trade_date=? ORDER BY p.rank", (d,))
    # 上一交易日首板的涨停时间
    lad = {x["code"]: x for x in db.rows(
        "SELECT code,seal_time,open_times FROM ladder WHERE trade_date=?", (d,))}
    codes = [r["code"] for r in rows]
    aratio, _auc_date = auction.ratios_nearest(codes, _d_iso(d))
    if not aratio:
        aratio = auction.morning_ratios(codes)
    qmap = market._sina_quotes(codes)
    _ZB2 = zhaban.get_map(codes)
    _n2 = datetime.datetime.now()
    _hm2b = _n2.hour * 100 + _n2.minute
    _preopen2 = 915 <= _hm2b < 925
    out = []
    for r in rows:
        hit = lad.get(r["code"]) or {}
        q = qmap.get(r["code"]) or {}
        tr = r["trigger"] or ""
        seal = market.seal_time_seconds(d, r["code"], hit.get("seal_time", ""))
        out.append({"rank": r["rank"], "code": r["code"], "name": r["name"], "sector": r["sector"],
                    "price": r["price"], "pct": r["pct"], "turnover": r["turnover"],
                    "seal_time": _norm_seal(seal, int(hit.get("open_times") or 0)),
                    "open_times": int(hit.get("open_times") or 0),
                    "vol_ratio": r["vol_ratio"],
                    "trigger": "一进二", "board_count": 1,
                    "both": ("①" in tr and "②" in tr),
                    "fund": None, "open_pct": q.get("open_pct"),
                    "pct": (q.get("pct") if q.get("pct") is not None else r["pct"]),
                    "auc_ratio": aratio.get(r["code"]),
                    "zhaban_rate": (_ZB2.get(r["code"]) or {}).get("rate"),
                    "seal_rate": (_ZB2.get(r["code"]) or {}).get("seal_rate"),
                    "touch_rate": (_ZB2.get(r["code"]) or {}).get("touch_rate"),
                    "level": (_ZB2.get(r["code"]) or {}).get("level")})
    for r in out:
        if _preopen2:
            r["pct"] = None
            r["open_pct"] = None
    # 先按首板涨停时间，同一时间 ①+② 优先
    out.sort(key=lambda r: (r["seal_time"] or "99:99", 0 if r.get("both") else 1, r["code"]))
    for i, r in enumerate(out):
        r["rank"] = i + 1
    return out


# ============================== 盘中排行 ==============================
_POOL_META = {"t": 0.0, "d": "", "data": {}}


def _pool_meta():
    """每只股票最近一次入池的形态字段（缓存 5 分钟）。"""
    now = time.time()
    d = (db.one("SELECT MAX(trade_date) d FROM pool") or {}).get("d") or ""
    if _POOL_META["d"] == d and now - _POOL_META["t"] < 300:
        return _POOL_META["data"]
    data = {}
    for row in db.rows(
            "SELECT p.code,p.pullback,p.box30,p.box60,p.trigger,p.turnover FROM pool p "
            "JOIN (SELECT code, MAX(trade_date) d FROM pool GROUP BY code) m "
            "  ON p.code=m.code AND p.trade_date=m.d"):
        data[row["code"]] = row
    _POOL_META.update({"t": now, "d": d, "data": data})
    return data


_SHAPE_CACHE = {}


def _shape_meta(code, d):
    """从日线算 回撤/箱30/箱60（池2 未存这些字段时兜底）。"""
    key = (code, d)
    if key in _SHAPE_CACHE:
        return _SHAPE_CACHE[key]
    res = {"pullback": None, "box30": None, "box60": None}
    try:
        rows = db.rows("SELECT high,low,close FROM bt_daily WHERE code=? AND trade_date<=? "
                       "ORDER BY trade_date DESC LIMIT 60", (code, d))
    except Exception:
        rows = []
    if len(rows) >= 30:
        closes = [r["close"] for r in rows if r["close"]]
        if closes:
            res["pullback"] = round((max(closes) - closes[0]) / max(closes), 4) if max(closes) else None
        for n, k in ((30, "box30"), (60, "box60")):
            seg = rows[:n]
            if len(seg) >= n:
                hi = max(r["high"] for r in seg)
                lo = min(r["low"] for r in seg)
                res[k] = round((hi - lo) / lo, 4) if lo else None
    _SHAPE_CACHE[key] = res
    if len(_SHAPE_CACHE) > 5000:
        _SHAPE_CACHE.clear()
    return res


@app.get("/api/rank/live")
def rank_live(limit: int = 0):
    data = strategy.rank_buy(100000.0)
    by_code = {}
    for r in data["list"]:
        if r["code"] not in by_code or r.get("pool") == "yijiner":
            by_code[r["code"]] = r
    items = list(by_code.values())

    # 一进二池是“今天首板”，今天只能算首板；次日 07:00 之后才是今天的一进二
    pool_date = strategy._prev_pool_date()
    label_date = (datetime.datetime.now() - datetime.timedelta(hours=7)).strftime("%Y%m%d")
    yj_next = bool(pool_date and pool_date < label_date)
    yj_label = "一进二" if yj_next else "首板"
    yj_bonus = 0.5 if yj_next else 0.0

    mk = market.fetch_market() or {}
    _now2 = datetime.datetime.now()
    _hm2 = _now2.hour * 100 + _now2.minute
    _mk8b = str(mk.get("date") or "").replace("-", "")
    _live2 = _hm2 >= 930 and _mk8b == _now2.strftime("%Y%m%d")
    zt = {x["code"]: x for x in (mk.get("ladder") or [])} if _live2 else {}
    for r in items:
        hit = zt.get(r["code"])
        if hit:
            r["seal_time"] = _norm_seal(hit["seal_time"], int(hit.get("open_times") or 0))
        else:
            row = db.one("SELECT seal_time,open_times FROM ladder WHERE code=? AND trade_date=?",
                         (r["code"], strategy._prev_pool_date()))
            if not row or not (row or {}).get("seal_time"):
                row = db.one("SELECT seal_time,open_times FROM ladder WHERE code=? AND seal_time<>'' "
                             "ORDER BY trade_date DESC LIMIT 1", (r["code"],))
            r["seal_time"] = _norm_seal((row or {}).get("seal_time") or "",
                                        int((row or {}).get("open_times") or 0))
        if hit:
            lv = db.one("SELECT last_seal,opens FROM seal_live WHERE code=? AND trade_date=?",
                        (r["code"], datetime.datetime.now().strftime("%Y-%m-%d")))
            if lv and lv.get("last_seal"):
                r["seal_time"] = lv["last_seal"]
                r["open_times"] = int(lv.get("opens") or 0)
                r["seal_live"] = True
        r["open_times"] = int(hit.get("open_times") or 0) if hit else 0
        r["open_pct"] = hit.get("open_pct") if hit else None
        r["pct"] = float(r.get("pct") or 0)
        r["pool_label"] = yj_label if r.get("pool") == "yijiner" else "首板"
        r["eff_pct"] = round(float(r["pct"]) + (yj_bonus if r.get("pool") == "yijiner" else 0), 2)
        r["is_limit"] = bool(hit)
        if hit:
            r["fund"] = hit.get("fund")
            r["amount"] = hit.get("amount")
        else:
            row = db.one("SELECT fund,amount FROM ladder WHERE code=? AND trade_date=?",
                         (r["code"], strategy._prev_pool_date()))
            r["fund"] = (row or {}).get("fund")
            r["amount"] = (row or {}).get("amount")
        r["is_leader"] = bool(hit.get("is_leader")) if hit else False

    # 一进二竞价占比不在 10%~25% 的，不进盘中实时排行
    _pd = strategy._prev_pool_date()
    aratio, _auc_date = auction.ratios_nearest([r["code"] for r in items], _d_iso(_pd))
    if not aratio:
        aratio = auction.morning_ratios([r["code"] for r in items])
    # 补齐首板池里的同款指标：炸板率/封板率/活跃度 + 池内形态字段
    _codes_all = [r["code"] for r in items]
    _zb = zhaban.get_map(_codes_all)
    _pool_rows = _pool_meta()
    for r in items:
        r["auc_ratio"] = aratio.get(r["code"])
        _z = _zb.get(r["code"]) or {}
        r["zhaban_rate"] = _z.get("rate")
        r["seal_rate"] = _z.get("seal_rate")
        r["touch_rate"] = _z.get("touch_rate")
        r["level"] = _z.get("level")
        _pr = _pool_rows.get(r["code"]) or {}
        r["pullback"] = _pr.get("pullback")
        r["box30"] = _pr.get("box30")
        r["box60"] = _pr.get("box60")
        if r["pullback"] is None or r["box30"] is None:
            _sm = _shape_meta(r["code"], _pd)
            r["pullback"] = r["pullback"] if r["pullback"] is not None else _sm["pullback"]
            r["box30"] = r["box30"] if r["box30"] is not None else _sm["box30"]
            r["box60"] = r["box60"] if r["box60"] is not None else _sm["box60"]
        if not r.get("trigger"):
            r["trigger"] = _pr.get("trigger")
    items = [r for r in items
             if not (r.get("pool_label") == "一进二" and r.get("auc_ratio") is not None
                     and not (backtest.YJ_RATIO_MIN <= r["auc_ratio"] <= backtest.YJ_RATIO_MAX))]

    items.sort(key=lambda r: (0 if r["seal_time"] else 1,
                              r["seal_time"] or "",
                              -float(r.get("eff_pct") or 0),
                              r["code"]))
    for i, r in enumerate(items):
        r["rank"] = i + 1

    first = sum(1 for r in items if r.get("pool_label") == "首板")
    second = sum(1 for r in items if r.get("pool_label") == "一进二")
    broken = sum(1 for r in items if (r.get("open_times") or 0) > 0)
    total = len(items)

    shown = items[:min(limit, 1000)] if limit and limit > 0 else items

    # 只给要展示的股票取新浪快照，降低刷新压力
    quotes = market._sina_quotes([r["code"] for r in shown])
    for r in shown:
        q = quotes.get(r["code"])
        if not q:
            continue
        # 成交额（亿）与封单（亿）：夜盘/无梯队数据时用实时快照补
        if q.get("amount"):
            r["amount"] = round(float(q["amount"]) / 1e8, 2)
        _up = round(float(q.get("prev_close") or 0) * 1.1, 2)
        if _up and float(q.get("price") or 0) >= _up - 0.005:
            r["fund"] = round(float(q.get("bid1_vol") or 0) * _up / 1e8, 2)
        if q.get("pct") is not None:
            r["pct"] = q["pct"]
            if q.get("open_pct") is not None:
                r["open_pct"] = q["open_pct"]
            r["eff_pct"] = round(float(r["pct"]) + (yj_bonus if r.get("pool") == "yijiner" else 0), 2)

    if 915 <= _hm2 < 925:
        for r in shown:
            r["pct"] = None
            r["open_pct"] = None
            r["eff_pct"] = None
    # 9:30 前是集合竞价/尚未开盘，不产生“买入目标”
    _now_hm = datetime.datetime.now().hour * 100 + datetime.datetime.now().minute
    # 严格按策略：涨幅≥9.7% 触发、未封死（<9.8%）、开盘涨幅<9.7%（开盘已达标不买）
    zt_items = []
    if _now_hm >= 930:
        for r in shown:
            p = r.get("pct")
            op = r.get("open_pct")
            if p is None:
                continue
            try:
                p = float(p)
            except Exception:
                continue
            if p < 9.7 or p >= 9.8:          # 未触发 / 已封死买不到
                continue
            if op is not None and float(op) >= 9.7:   # 开盘已达标，当天不买
                continue
            zt_items.append(r)
    zt_items.sort(key=lambda r: (-float(r.get("pct") or 0), r["code"]))
    target = zt_items[0] if zt_items else None
    # 有持仓未卖出时没有可用仓位，不产生模拟买入
    _bl = {r["code"] for r in db.rows("SELECT code FROM blacklist")}
    if _bl:
        shown = [r for r in shown if r["code"] not in _bl]
        items = [r for r in items if r["code"] not in _bl]
    _ps = simtrade.positions()
    if len(_ps) >= 2:
        target = None
        data["blocked"] = "已满仓（%d/2 只），卖出后才开新仓" % len(_ps)
    elif len(_ps) == 1:
        data["blocked"] = "持仓中（%s %s），仍可再买 1 只" % (_ps[0].get("name") or "", _ps[0]["code"])
    if target is not None and target not in shown:
        shown.append(target)

    for r in items:
        r["is_buy"] = bool(target is not None and r is target)

    data["target"] = ({"code": target["code"], "name": target["name"], "open_pct": target["open_pct"],
                       "pct": target["pct"], "seal_time": target["seal_time"],
                       "eff_pct": target["eff_pct"], "pool_label": target["pool_label"]}
                      if target else None)
    data["updated_at"] = datetime.datetime.now().strftime("%H:%M:%S")
    data["total"] = total
    data["first"] = first
    data["second"] = second
    data["broken"] = broken
    data["list"] = shown
    data["source"] = "strategy"
    return data


@app.get("/api/ladder")
def ladder_view(date: str = ""):
    lad = market.current_ladder()
    if lad and lad.get("items"):
        rows = lad["items"]
        by = {}
        for x in rows:
            by.setdefault(int(x.get("board_count") or 1), []).append(x)
        groups = [{"board_count": k, "stocks": by[k]} for k in sorted(by, reverse=True)]
        sc = {}
        for x in rows:
            sc[x["sector"]] = sc.get(x["sector"], 0) + 1
        sectors = [{"sector": k, "count": v} for k, v in sorted(sc.items(), key=lambda kv: -kv[1])]
        return {"date": lad["date"], "groups": groups, "sectors": sectors,
                "max_board": lad.get("max_board"), "total": len(rows)}
    d = date or latest_date()
    rows = db.rows("SELECT code,name,sector,board_count,seal_time,open_times,gain "
                   "FROM ladder WHERE trade_date=? ORDER BY board_count DESC, seal_time", (d,))
    by = {}
    for x in rows:
        by.setdefault(int(x["board_count"]), []).append(dict(x))
    groups = [{"board_count": k, "stocks": by[k]} for k in sorted(by, reverse=True)]
    sc = {}
    for x in rows:
        sc[x["sector"]] = sc.get(x["sector"], 0) + 1
    sectors = [{"sector": k, "count": v} for k, v in sorted(sc.items(), key=lambda kv: -kv[1])]
    return {"date": d, "groups": groups, "sectors": sectors,
            "max_board": max([int(x["board_count"]) for x in rows] or [0]), "total": len(rows)}


@app.post("/api/ladder/refresh")
def ladder_refresh():
    market.clear_ladder_cache()
    threading.Thread(target=lambda: market.fetch_ladder(force=True), daemon=True).start()
    return {"message": "已开始刷新涨停梯队"}


@app.get("/api/news")
def news_list(limit: int = 60, force: int = 0):
    return news_source.fetch_news(limit=limit, force=bool(force))


@app.get("/api/doji/pending")
def doji_pending():
    return strategy.scan_doji_pending()


@app.get("/api/doji/scan")
def doji_scan():
    return strategy.scan_doji()


_TRIG = {"date": "", "items": []}   # 今日首次达到 9.7% 的记录（时间, 代码）


def _held_name():
    r = db.one("SELECT p.code, s.name FROM positions p LEFT JOIN stocks s ON s.code=p.code WHERE p.volume>0 LIMIT 1")
    if not r:
        return ""
    return "%s %s" % (r["name"] or r["code"], r["code"])


def _d_iso(d):
    """20261130 -> 2026-11-30"""
    s = str(d or "")
    if "-" in s:
        return s
    return "%s-%s-%s" % (s[:4], s[4:6], s[6:8]) if len(s) >= 8 else ""


def _norm_seal(t, open_times=0):
    """09:25:xx 属于集合竞价一字板（交易所公布时间有几秒差异），统一显示 09:25:00；
    炸过板又重封的票保留真实重封时间。"""
    s = str(t or "")
    if not s:
        return s
    if int(open_times or 0) == 0 and s.startswith("09:25"):
        return "09:25:00"
    return s


def _sell_hint(price, prev):
    """按当前策略给出今天的卖出动作提示。"""
    if not price or not prev:
        return "行情未就绪"
    up = round(prev * 1.1, 2)
    if price >= up - 0.005:
        return "一字/封板：封单≥2000万持有、开板即卖；封单<2000万卖出"
    return "非一字：开盘直接卖"


@app.get("/api/sim/candidates")
def api_sim_candidates(limit: int = 15):
    return simtrade.scan_candidates(limit)


@app.get("/api/risk")
def api_risk():
    cfg = risk.config()
    st = risk.stats()
    ok, why, _ = risk.check(float((simtrade.account() or {}).get("capital") or 99160))
    return {"config": cfg, "stats": st, "ok": ok, "reason": why}


@app.post("/api/risk")
def api_risk_set(body: dict):
    return risk.set_config(body or {})


@app.get("/api/recorder")
def api_recorder():
    return recorder.status()


@app.post("/api/recorder")
def api_recorder_set(body: dict):
    if "enabled" in (body or {}):
        recorder.CFG["enabled"] = bool(body["enabled"])
    if "interval" in (body or {}):
        recorder.CFG["interval"] = max(3, int(body["interval"]))
    return recorder.status()


@app.get("/api/live_min")
def api_live_min(code: str = "", limit: int = 240):
    if not code:
        return []
    return [dict(r) for r in db.rows(
        "SELECT minute,open,high,low,close,volume FROM live_min WHERE code=? ORDER BY minute DESC LIMIT ?",
        (code.upper(), limit))]


@app.get("/api/engine")
def api_engine():
    st = engine.status()
    try:
        import os
        import resource
        rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / (1024 * 1024)
    except Exception:
        rss = 0
    ps = simtrade.positions()
    st.update({"mem_mb": round(rss, 1), "positions": len(ps)})
    return st


@app.post("/api/engine")
def api_engine_set(body: dict):
    on = bool(body.get("on"))
    engine.set_on(on)
    return engine.status()


@app.get("/api/positions")
def positions():
    """持仓来自模拟盘（sim_pos），支持多只。"""
    simtrade.init()
    acct = simtrade.account() or {}
    cash = float(acct.get("cash") or 0)
    capital = float(acct.get("capital") or 99160)
    items = []
    total_mv = 0.0
    total_cost = 0.0
    total_fee = 0.0
    plist = simtrade.positions()
    for p in plist:
        code = p["code"]
        q = market._sina_quotes([code]).get(code) or {}
        s = db.one("SELECT name,sector,price,turnover FROM stocks WHERE code=?", (code,)) or {}
        price = market.live_price(code) or float(q.get("price") or 0) or float(s.get("price") or 0) or float(p["cost"])
        prev_px = float(q.get("prev_close") or 0)
        cost = float(p["cost"] or 0)
        vol = float(p["shares"] or 0)
        mv = price * vol
        fee = round(mv * 0.00008, 2)                    # 卖出预估手续费
        buy_fee = round(cost * vol * 0.00008, 2)        # 买入已付手续费
        pnl = (price - cost) * vol - fee - buy_fee
        total_mv += mv
        total_cost += cost * vol
        total_fee += fee
        items.append({
            "code": code, "name": (s or {}).get("name") or p.get("name") or code,
            "sector": (s or {}).get("sector") or "", "volume": vol, "available": vol,
            "cost": cost, "price": price, "market_value": round(mv, 2), "fee": fee,
            "pnl": round(pnl, 2), "pnl_pct": round(pnl / (cost * vol) * 100, 2) if cost * vol else 0,
            "weight": 0.0, "turnover": (s or {}).get("turnover") or 0,
            "entry_date": p.get("entry_date") or "", "entry_pct": p.get("entry_pct"),
            "prev_close": prev_px or None,
            "sell_decision": _sell_hint(price, prev_px),
        })
    total_asset = total_mv + cash
    for it in items:
        it["weight"] = round(it["market_value"] / total_asset * 100, 1) if total_asset > 0 else 0
    total_pnl = total_asset - capital
    return {
        "summary": {
            "total_asset": round(total_asset, 2), "total_mv": round(total_mv, 2),
            "position_pct": round(total_mv / total_asset * 100, 1) if total_asset > 0 else 0,
            "total_pnl": round(total_pnl, 2),
            "total_pnl_pct": round(total_pnl / capital * 100, 2) if capital else 0,
            "total_fee": round(total_fee, 2), "fee_rate": 0.00008, "cash": round(cash, 2),
            "count": len(items),
        },
        "list": items,
    }


@app.get("/api/sim/orders")
def sim_orders(limit: int = 50):
    simtrade.init()
    return [dict(r) for r in db.rows(
        "SELECT * FROM sim_orders ORDER BY id DESC LIMIT ?", (limit,))]


@app.get("/api/sim/state")
def sim_state():
    simtrade.init()
    return simtrade.state()


@app.get("/api/trades")
def trades(limit: int = 300):
    """历史成交：直接读模拟盘成交流水（含已实现盈亏），不再依赖 trades 表。"""
    simtrade.init()
    rows = simtrade.orders_with_pnl(limit)
    if rows:
        return rows
    return [dict(r) for r in db.rows(
        "SELECT id,trade_date,code,name,side,price,volume,amount,pnl,note FROM trades "
        "ORDER BY trade_date DESC, id DESC")]


@app.get("/api/equity")
def equity():
    rows = [dict(r) for r in db.rows(
        "SELECT trade_date,total_asset,cash,market_value,pnl FROM equity ORDER BY trade_date")]
    try:
        s = positions()["summary"]
        today = datetime.datetime.now().strftime("%Y-%m-%d")
        pt = {"trade_date": today, "total_asset": s["total_asset"], "cash": s["cash"],
              "market_value": s["total_mv"], "pnl": s["total_pnl"]}
        if rows and rows[-1]["trade_date"] == today:
            rows[-1] = pt
        else:
            rows.append(pt)
    except Exception:
        pass
    return rows


@app.get("/api/strategies")
def strategies():
    return [dict(r) for r in db.rows(
        "SELECT id,name,side,description,content,enabled,updated_at FROM strategies ORDER BY side, id")]


@app.post("/api/strategies")
def create_strategy(body: dict):
    now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    db.run("INSERT INTO strategies(name,side,description,content,enabled,updated_at) VALUES(?,?,?,?,?,?)",
           (body.get("name") or "", body.get("side") or "buy", body.get("description") or "",
            body.get("content") or "", int(body.get("enabled") or 1), now))
    return {"ok": True}


@app.put("/api/strategies/{sid}")
def update_strategy(sid: int, body: dict):
    now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    db.run("UPDATE strategies SET name=?,description=?,content=?,enabled=?,updated_at=? WHERE id=?",
           (body.get("name") or "", body.get("description") or "", body.get("content") or "",
            int(body.get("enabled") or 0), now, sid))
    return {"ok": True}


@app.delete("/api/strategies/{sid}")
def delete_strategy(sid: int):
    db.run("DELETE FROM strategies WHERE id=?", (sid,))
    return {"ok": True}


@app.get("/api/mytrades")
def mytrades_list(limit: int = 200, code: str = "", date: str = ""):
    return {"items": mytrade.items(limit, code or None, date or None), "stats": mytrade.stats()}


@app.post("/api/mytrades")
def mytrades_add(body: dict):
    tid = mytrade.add(body)
    return {"ok": True, "id": tid}


@app.delete("/api/mytrades/{tid}")
def mytrades_del(tid: int):
    mytrade.remove(tid)
    return {"ok": True}


@app.get("/api/mytrades/curve")
def mytrades_curve(capital: float = 100000.0):
    return mytrade.curve(capital)


@app.get("/api/mytrades/context")
def mytrades_context(code: str, date: str = ""):
    d = date or (db.one("SELECT MAX(trade_date) d FROM bt_daily") or {}).get("d") or ""
    return mytrade.context(code, d)


@app.get("/api/mytrades/style")
def mytrade_style_get():
    return mytrade.style_get()


@app.post("/api/mytrades/style")
def mytrade_style_set(body: dict):
    mytrade.style_set(body.get("content") or "")
    return {"ok": True}


@app.get("/api/orderbook/one")
def api_orderbook_one(code: str = ""):
    code = (code or "").strip().upper()
    if not code:
        return {"item": None}
    items = orderbook.fetch([code])
    return {"item": items[0] if items else None}


@app.get("/api/orderbook")
def api_orderbook(scope: str = "yijiner", limit: int = 40):
    return {"scope": scope, "items": orderbook.snapshot(scope, limit),
            "ts": datetime.datetime.now().strftime("%H:%M:%S")}


@app.get("/last.js")
def last_js():
    from fastapi import Response
    return Response(tickfeed.build(), media_type="application/javascript",
                    headers={"Cache-Control": "no-store"})


@app.get("/api/blacklist")
def blacklist_list():
    return [dict(r) for r in db.rows("SELECT code,name,reason,created_at FROM blacklist ORDER BY created_at DESC")]


@app.post("/api/blacklist")
def blacklist_add(body: dict):
    code = (body.get("code") or "").strip().upper()
    if not code:
        return {"ok": False, "error": "缺少代码"}
    if "." not in code:
        code = code + (".SH" if code.startswith(("6", "9")) else ".SZ")
    s = db.one("SELECT name FROM stocks WHERE code=?", (code,))
    db.run("INSERT OR REPLACE INTO blacklist(code,name,reason,created_at) VALUES(?,?,?,?)",
           (code, (s or {}).get("name") or "", body.get("reason") or "手动加入",
            datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")))
    return {"ok": True, "code": code}


@app.delete("/api/blacklist/{code}")
def blacklist_del(code: str):
    db.run("DELETE FROM blacklist WHERE code=?", (code.upper(),))
    return {"ok": True}


@app.get("/api/datasources")
def datasources_status():
    """各数据源连通性（stockdb / 东财 / 同花顺 / 通达信）。"""
    return {"order": list(stockdb_source.SOURCE_ORDER), "sources": stockdb_source.source_status()}


@app.get("/api/backtest/window")
def backtest_window():
    """可回测区间（1 分钟数据覆盖范围）。"""
    backtest.init()
    r = db.one("SELECT MIN(substr(time,1,10)) a, MAX(substr(time,1,10)) b FROM bt_min") or {}
    if not r.get("a"):
        r = {"a": "2026-10-30", "b": "2026-11-27"}
    daily = db.one("SELECT MIN(trade_date) a, MAX(trade_date) b, COUNT(*) n FROM bt_daily") or {}
    return {"min": r["a"], "max": r["b"],
            "daily_ready": backtest.daily_ready(),
            "daily_rows": daily.get("n") or 0}


@app.post("/api/backtest/run")
def backtest_run(body: dict):
    if backtest.STATUS.get("running"):
        return {"ok": False, "error": "回测正在运行"}
    cap = float(body.get("capital") or 100000)
    start = body.get("start") or None
    end = body.get("end") or None
    mode = body.get("mode") or "both"
    if mode not in backtest.POOL_MODES:
        mode = "both"
    th = threading.Thread(target=backtest.run, daemon=True,
                          kwargs={"start": start, "end": end, "capital": cap, "mode": mode})
    th.start()
    return {"ok": True}


@app.get("/api/backtest/status")
def backtest_status():
    s = backtest.STATUS
    return {"running": s.get("running"), "progress": s.get("progress"),
            "msg": s.get("msg"), "error": s.get("error"),
            "has_result": bool(s.get("result"))}


@app.get("/api/backtest/result")
def backtest_result():
    res = backtest.STATUS.get("result")
    if not res:
        try:
            with open(backtest.RESULT_PATH, encoding="utf-8") as f:
                res = json.load(f)
        except Exception:
            res = None
    if not res:
        return {"ok": False, "error": "还没有回测结果"}
    return res


@app.get("/api/stocks")
def stocks(q: str = "", limit: int = 0, pool: int = 0):
    if pool:
        dates = [r["trade_date"] for r in db.rows(
            "SELECT DISTINCT trade_date FROM pool ORDER BY trade_date DESC LIMIT 2")]
        if not dates:
            return []
        rows = db.rows(
            "SELECT p.code, COALESCE(s.name,'') AS name, COALESCE(s.sector,'') AS sector, "
            "COALESCE(s.price,0) AS price, COALESCE(s.pct,0) AS pct, COALESCE(s.is_st,0) AS is_st, "
            "MAX(p.priority) AS pri FROM pool p LEFT JOIN stocks s ON s.code=p.code "
            "WHERE p.trade_date IN (" + ",".join("?" * len(dates)) + ") "
            "GROUP BY p.code ORDER BY pri DESC, p.code", tuple(dates))
        out = [dict(r) for r in rows]
        for r in out:
            if not r["name"]:
                r["name"] = r["code"]
        return out
    app_rows = db.rows("SELECT code,name,sector,price,pct,is_st FROM stocks")
    by = {}
    for x in app_rows:
        by[x["code"]] = x
        by[x["code"].split(".")[0]] = x
    try:
        src = stockdb_source.all_stocks()
    except Exception:
        src = []
    rows = []
    if src:
        src_codes = set()
        for s in src:
            src_codes.add(s["code"])
            a = by.get(s["code"])
            rows.append(dict(a) if a else {"code": s["code"], "name": s["name"],
                                           "sector": "", "price": 0, "pct": 0, "is_st": 0})
        for x in app_rows:
            if x["code"].split(".")[0] not in src_codes:
                rows.append(dict(x))
    else:
        rows = [dict(x) for x in app_rows]
    rows.sort(key=lambda x: x["code"])
    if q:
        ql = q.upper()
        rows = [r for r in rows if ql in (r["code"] or "").upper() or ql in (r["name"] or "").upper()]
    if limit and limit > 0:
        rows = rows[:min(limit, 2000)]
    return rows


@app.get("/api/stock/{code}")
def stock_profile(code: str):
    s = _stock(code)
    s["periods"] = ["1d", "1w", "1M", "1m", "5m", "15m", "30m", "60m"]
    return s


@app.get("/api/kline_multi")
def kline_multi(code: str, period: str = "1d", fq: str = "qfq",
                start: str = "", end: str = "", limit: int = 0):
    """多周期 K 线：StockDB 优先，失败回落本地（本地无复权）。"""
    bars, source, warn = [], "local", ""
    try:
        bars = stockdb_source.fetch_kline(code, period, limit or 6000, fq or "none",
                                          start.replace("-", "") or None,
                                          end.replace("-", "") or None) or []
        if bars:
            source = "stockdb"
    except Exception:
        bars = []
    if not bars:
        try:
            bars = sina_kline.kline(code, period, limit or 320)
            if bars:
                source = "sina"
                if period != "1d" and (fq or "none") != "none":
                    warn = "分钟线不带复权"
        except Exception:
            bars = []
    if not bars:
        try:
            bars = tencent.kline(code, period, fq or "qfq", limit or 320, start or None, end or None)
            if bars:
                for b in bars:
                    b["volume"] = round(float(b.get("volume") or 0) * 100, 0)
                source = "tencent"
                if period not in ("1d", "1w", "1M") and (fq or "none") != "none":
                    warn = "分钟线不带复权"
        except Exception:
            bars = []
    if not bars:
        try:
            bars = multi_kline.get(code, period, start, end, limit)
            source = "local"
            if (fq or "none") != "none":
                warn = "本地数据无复权，已按不复权返回"
        except Exception as e:
            bars = []
            warn = "本地读取失败：%s" % e
    for b in bars:
        if "date" not in b and "time" in b:
            b["date"] = b["time"]
    return {"code": code, "period": period, "fq": fq, "source": source, "warn": warn, "bars": bars,
            "count": len(bars)}


@app.get("/api/index/blueprint")
def api_index_blueprint(days: int = 60, mode: str = "eq", name: str = "", min_members: int = 5):
    if name:
        b = idxblueprint.board(name, days, mode)
        return b or {}
    return idxblueprint.build(days, mode, min_members)


@app.get("/api/index/summary")
def api_index_summary(days: int = 60, mode: str = "eq"):
    return idxblueprint.summary(days, mode)


@app.get("/api/local_codes")
def local_codes():
    return [r["code"][:6] for r in db.rows("SELECT code FROM stocks ORDER BY code")]


@app.get("/api/kline")
def kline(code: str, period: str = "1d", limit: int = 240):
    bars = []
    try:
        bars = stockdb_source.fetch_kline(code, period, limit)
    except Exception:
        bars = []
    if not bars:
        try:
            bars = sina_kline.kline(code, period, limit or 320)
        except Exception:
            bars = []
    if not bars:
        try:
            bars = tencent.kline(code, period, "qfq", limit or 320)
        except Exception:
            bars = []
    if not bars:
        _stock(code)
        bars = _kline(code, period, limit)
    return {"code": code, "period": period, "bars": bars}


@app.get("/api/ticks")
def ticks(code: str, date: str = ""):
    _stock(code)
    d = date or latest_date()
    return {"code": code, "date": d,
            "list": db.rows("SELECT time,price,volume,amount FROM ticks WHERE code=? AND trade_date=? "
                            "ORDER BY time", (code, d))}


@app.get("/api/export/kline")
def export_kline(code: str, period: str = "1d"):
    _stock(code)
    bars = _kline(code, period, 10000)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["time", "open", "high", "low", "close", "volume", "amount", "turnover"])
    for b in bars:
        w.writerow([b["time"], b["open"], b["high"], b["low"], b["close"],
                    b["volume"], b["amount"], b.get("turnover", 0)])
    return Response(content=buf.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": 'attachment; filename="%s_%s.csv"' % (code, period)})


class ImportIn(BaseModel):
    code: str
    period: str = "1d"
    csv: str


@app.post("/api/import/kline")
def import_kline(payload: ImportIn):
    _stock(payload.code)
    reader = csv.DictReader(io.StringIO(payload.csv))
    good, bad = 0, 0
    for row in reader:
        try:
            t = (row.get("time") or row.get("date") or "").strip()
            if not t:
                continue
            vals = (payload.code, payload.period, t,
                    float(row.get("open") or 0), float(row.get("high") or 0),
                    float(row.get("low") or 0), float(row.get("close") or 0),
                    float(row.get("volume") or 0), float(row.get("amount") or 0),
                    float(row.get("turnover") or 0))
            db.run("INSERT OR REPLACE INTO klines(code,period,time,open,high,low,close,volume,amount,turnover) "
                   "VALUES(?,?,?,?,?,?,?,?,?,?)", vals)
            good += 1
        except Exception:
            bad += 1
    return {"ok": True, "inserted": good, "skipped": bad}


@app.get("/api/export/stocks")
def export_stocks():
    rows = db.rows("SELECT code,name,market,sector,is_st,price,prev_close,pct,turnover,pe,pb,"
                   "market_cap,float_cap FROM stocks ORDER BY code")
    buf = io.StringIO()
    w = csv.writer(buf)
    if rows:
        w.writerow(list(rows[0].keys()))
        for r in rows:
            w.writerow([r[k] for k in r.keys()])
    return Response(content=buf.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": 'attachment; filename="stocks.csv"'})


# ============================== 刷新 ==============================
@app.post("/api/refresh")
def refresh():
    seed.seed()
    return {"ok": True, "time": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "message": "已刷新（本地样例数据，可接 QMT / CSV）"}


# ============================== 复盘总览 ==============================
@app.get("/api/review/overview")
def review_overview(date: str = ""):
    return review.build_review(date)


class NoteIn(BaseModel):
    date: str = ""
    content: str = ""


@app.post("/api/review/note")
def review_note(item: NoteIn):
    return review.save_note(item.date, item.content)


# ============================== 静态 ==============================
@app.get("/")
def index():
    return FileResponse(db.os.path.join(STATIC, "index.html"),
                        headers={"Cache-Control": "no-cache, no-store, must-revalidate"})


app.mount("/static", StaticFiles(directory=STATIC), name="static")

# 指数蓝图（从 stockdb docs 移植，功能与原页一致；数据仍由本机 StockDB 7899 提供）
_ZS = os.path.join(STATIC, "zslt")
if os.path.isdir(_ZS):
    app.mount("/zslt", StaticFiles(directory=_ZS, html=True), name="zslt")

_TK = os.path.join(STATIC, "ticks")
if os.path.isdir(_TK):
    app.mount("/ticks", StaticFiles(directory=_TK, html=True), name="ticks")

_DKB = os.path.join(STATIC, "dkb")
if os.path.isdir(_DKB):
    app.mount("/dkb", StaticFiles(directory=_DKB, html=True), name="dkb")


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("app.main:app", host="127.0.0.1", port=8008, reload=False)
