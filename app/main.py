"""Small Star Stock —— 股票后台面板监控系统（FastAPI 后端）。"""
import csv
import threading
import datetime
import io
import json
import random
import zlib
from contextlib import asynccontextmanager

import pandas as pd
from fastapi import Body, FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import db, seed, strategy, review, tushare_source, market, news as news_source

BASE = db.os.path.dirname(db.os.path.dirname(db.os.path.abspath(__file__)))
STATIC = db.os.path.join(BASE, "static")


@asynccontextmanager
async def lifespan(app):
    db.init_db()
    seed.seed()
    yield


app = FastAPI(title="Small Star Stock", lifespan=lifespan)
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
@app.get("/api/pool/first-board")
def pool_first_board(date: str = ""):
    d = date or latest_date()
    return db.rows(
        "SELECT p.rank,p.code,s.name,s.sector,s.price,s.pct,p.turnover,p.pullback,p.box30,p.box60,"
        "p.trigger,p.priority FROM pool p JOIN stocks s ON s.code=p.code "
        "WHERE p.pool_type='first_board' AND p.trade_date=? ORDER BY p.priority DESC, p.rank", (d,))


@app.get("/api/pool/yijiner")
def pool_yijiner(date: str = ""):
    d = date or latest_date()
    return db.rows(
        "SELECT p.rank,p.code,s.name,s.sector,s.price,s.pct,p.turnover,p.seal_time,p.open_times,"
        "p.vol_ratio FROM pool p JOIN stocks s ON s.code=p.code "
        "WHERE p.pool_type='yijiner' AND p.trade_date=? ORDER BY p.seal_time, p.vol_ratio DESC", (d,))


# ============================== 盘中排行 ==============================
@app.get("/api/rank/live")
def rank_live():
    data = strategy.rank_buy(100000.0)
    data["updated_at"] = datetime.datetime.now().strftime("%H:%M:%S")
    return data


@app.post("/api/strategy/scan")
def strategy_scan():
    return strategy.scan_pools()


@app.get("/api/strategy/buy-signals")
def strategy_buy_signals():
    return strategy.rank_buy(100000.0)


@app.get("/api/strategy/sell-signals")
def strategy_sell_signals():
    return strategy.sell_signals()


@app.get("/api/doji/scan")
def doji_scan():
    return strategy.scan_doji()


@app.get("/api/doji/pending")
def doji_pending():
    return strategy.scan_doji_pending()


@app.get("/api/news")
def news_list(limit: int = 60, force: int = 0):
    return news_source.fetch_news(limit, force=bool(force))


@app.post("/api/data/sync")
def data_sync(days: int = 130):
    if tushare_source.STATUS["running"]:
        return {"ok": False, "message": "同步进行中"}
    threading.Thread(target=tushare_source.sync, args=(days,), daemon=True).start()
    return {"ok": True, "message": "已开始同步 Tushare"}


@app.get("/api/data/sync/status")
def data_sync_status():
    return tushare_source.STATUS


# ============================== 持仓 ==============================
@app.get("/api/positions")
def positions():
    rows = db.rows(
        "SELECT pos.code,s.name,s.sector,s.price,s.prev_close,s.pct,s.turnover,"
        "pos.volume,pos.available,pos.cost FROM positions pos JOIN stocks s ON s.code=pos.code")
    total_mv = 0.0
    total_cost = 0.0
    out = []
    for r in rows:
        mv = float(r["volume"]) * float(r["price"])
        cost = float(r["volume"]) * float(r["cost"])
        pnl = mv - cost
        total_mv += mv
        total_cost += cost
        out.append(dict(r, market_value=round(mv, 2), cost_value=round(cost, 2),
                        pnl=round(pnl, 2),
                        pnl_pct=round((pnl / cost * 100) if cost else 0, 2)))
    for r in out:
        r["weight"] = round((r["market_value"] / total_mv * 100) if total_mv else 0, 2)
        r["available_pct"] = round((float(r["available"]) / float(r["volume"]) * 100) if float(r["volume"]) else 0, 1)
    sells = {s["code"]: s for s in strategy.sell_signals()}
    for r in out:
        s = sells.get(r["code"], {})
        r["sell_decision"] = s.get("decision", "")
        r["sell_reason"] = s.get("reason", "")
    cash = 50000.0
    return {
        "summary": {
            "total_mv": round(total_mv, 2),
            "total_cost": round(total_cost, 2),
            "total_pnl": round(total_mv - total_cost, 2),
            "total_pnl_pct": round(((total_mv - total_cost) / total_cost * 100) if total_cost else 0, 2),
            "cash": cash,
            "total_asset": round(total_mv + cash, 2),
            "position_pct": round((total_mv / (total_mv + cash) * 100) if (total_mv + cash) else 0, 1),
        },
        "list": out,
    }


# ============================== 策略 ==============================
class StrategyIn(BaseModel):
    name: str
    side: str = "buy"
    description: str = ""
    content: str = ""
    enabled: int = 1


@app.get("/api/strategies")
def list_strategies():
    return db.rows("SELECT * FROM strategies ORDER BY side, id")


@app.post("/api/strategies")
def create_strategy(item: StrategyIn):
    now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    sid = db.run("INSERT INTO strategies(name,side,description,content,enabled,updated_at) "
                 "VALUES(?,?,?,?,?,?)", (item.name, item.side, item.description, item.content, item.enabled, now))
    return db.one("SELECT * FROM strategies WHERE id=?", (sid,))


@app.put("/api/strategies/{sid}")
def update_strategy(sid: int, item: StrategyIn):
    now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    db.run("UPDATE strategies SET name=?,side=?,description=?,content=?,enabled=?,updated_at=? WHERE id=?",
           (item.name, item.side, item.description, item.content, item.enabled, now, sid))
    return db.one("SELECT * FROM strategies WHERE id=?", (sid,))


@app.delete("/api/strategies/{sid}")
def delete_strategy(sid: int):
    db.run("DELETE FROM strategies WHERE id=?", (sid,))
    return {"ok": True}


# ============================== 涨停梯队 ==============================
@app.get("/api/ladder")
def ladder(date: str = ""):
    mk = market.fetch_market()
    if mk and mk.get("ladder"):
        rows = mk["ladder"]
        groups = {}
        for r in rows:
            groups.setdefault(int(r["board_count"]), []).append(r)
        ordered = [{"board_count": k, "stocks": groups[k]} for k in sorted(groups, reverse=True)]
        sec = {}
        for r in rows:
            sec[r["sector"]] = sec.get(r["sector"], 0) + 1
        sectors = [{"sector": k, "count": v} for k, v in sorted(sec.items(), key=lambda kv: -kv[1])]
        return {"date": mk.get("date", ""), "groups": ordered, "sectors": sectors, "source": "eastmoney"}

    d = date or latest_date()
    rows = db.rows("SELECT code,name,board_count,sector,seal_time,open_times,gain "
                   "FROM ladder WHERE trade_date=? ORDER BY board_count DESC, seal_time", (d,))
    groups = {}
    for r in rows:
        groups.setdefault(r["board_count"], []).append(r)
    ordered = [{"board_count": k, "stocks": groups[k]} for k in sorted(groups, reverse=True)]
    sec = {}
    for r in rows:
        sec[r["sector"]] = sec.get(r["sector"], 0) + 1
    sectors = [{"sector": k, "count": v} for k, v in sorted(sec.items(), key=lambda kv: -kv[1])]
    return {"date": d, "groups": ordered, "sectors": sectors, "source": "db"}


@app.post("/api/ladder/refresh")
def ladder_refresh():
    market.clear_cache()
    return {"ok": True, "message": "已刷新实时涨停池"}


# ============================== 股票 / 历史数据 ==============================
@app.get("/api/stocks")
def stocks(q: str = ""):
    if q:
        return db.rows("SELECT code,name,sector,price,pct,is_st FROM stocks "
                       "WHERE code LIKE ? OR name LIKE ? ORDER BY code LIMIT 60", ("%" + q + "%", "%" + q + "%"))
    return db.rows("SELECT code,name,sector,price,pct,is_st FROM stocks ORDER BY code")


@app.get("/api/stock/{code}")
def stock_profile(code: str):
    s = _stock(code)
    s["periods"] = ["1d", "1w", "1M", "1m", "5m", "15m", "30m"]
    return s


@app.get("/api/kline")
def kline(code: str, period: str = "1d", limit: int = 240):
    _stock(code)
    return {"code": code, "period": period, "bars": _kline(code, period, limit)}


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


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("app.main:app", host="127.0.0.1", port=8008, reload=False)
