"""真实数据同步：日线走 Tushare；股票列表优先 Tushare，限频时回退新浪（含名称/PE/PB/市值/换手）。"""
import datetime
import json
import os
import threading
import time

import requests
import tushare as ts

from . import config, db

MAIN_PREFIXES = ("600", "601", "603", "605", "000", "001", "002", "003")
STATUS = {"running": False, "progress": 0, "message": "", "error": "", "trade_date": ""}
_LOCK = threading.Lock()
_DATA = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data")
_BASIC_CACHE = os.path.join(_DATA, "stock_basic.json")
_HEADERS = {"Referer": "https://finance.sina.com.cn/", "User-Agent": "Mozilla/5.0"}


def _pro():
    return ts.pro_api(config.TUSHARE_TOKEN)


def _main_board(code):
    return code[:3] in MAIN_PREFIXES


def _f(v):
    try:
        return float(v)
    except Exception:
        return None


def _retry(fn, tries=2):
    last = None
    for _ in range(tries):
        try:
            return fn()
        except Exception as e:
            last = e
            wait = 65 if "频率超限" in str(e) else 3
            STATUS["message"] = f"接口限频，等待 {wait}s 后重试…"
            time.sleep(wait)
    raise last


def _sina_basic():
    out = []
    page = 1
    while page <= 80:
        try:
            r = requests.get(
                "https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/Market_Center.getHQNodeData",
                params={"page": page, "num": 100, "sort": "symbol", "asc": 1,
                        "node": "hs_a", "symbol": "", "_s_r_a": "page"},
                headers=_HEADERS, timeout=6,
            )
            arr = r.json()
        except Exception:
            break
        if not arr:
            break
        for x in arr:
            sym = x.get("symbol", "")
            code = x.get("code", "")
            if not code or code[:3] not in MAIN_PREFIXES:
                continue
            if sym.startswith("sh"):
                ts_code, market = code + ".SH", "SH"
            elif sym.startswith("sz"):
                ts_code, market = code + ".SZ", "SZ"
            else:
                continue
            out.append({
                "ts_code": ts_code, "name": x.get("name", ""), "industry": "",
                "market": market,
                "price": _f(x.get("trade")), "pct": _f(x.get("changepercent")),
                "pe": _f(x.get("per")), "pb": _f(x.get("pb")),
                "market_cap": (_f(x.get("mktcap")) or 0) / 10000,
                "float_cap": (_f(x.get("nmc")) or 0) / 10000,
                "turnover": _f(x.get("turnoverratio")) or 0,
            })
        if len(arr) < 100:
            break
        page += 1
    return out


def _stock_basic(pro):
    if os.path.exists(_BASIC_CACHE) and time.time() - os.path.getmtime(_BASIC_CACHE) < 86400:
        with open(_BASIC_CACHE, encoding="utf-8") as f:
            return json.load(f)
    rows = None
    try:
        df = pro.stock_basic(exchange="", list_status="L",
                             fields="ts_code,name,industry,market,list_date")
        rows = [{"ts_code": r.ts_code, "name": r.name, "industry": r.industry or "",
                 "market": "SH" if r.ts_code.endswith(".SH") else "SZ"}
                for r in df.itertuples(index=False)]
    except Exception as e:
        if "频率超限" not in str(e):
            raise
        STATUS["message"] = "stock_basic 限频，改用新浪列表…"
    if not rows:
        rows = _sina_basic()
    os.makedirs(_DATA, exist_ok=True)
    with open(_BASIC_CACHE, "w", encoding="utf-8") as f:
        json.dump(rows, f, ensure_ascii=False)
    return rows


def sync(days=130):
    with _LOCK:
        if STATUS["running"]:
            return
        STATUS.update(running=True, progress=0, message="获取股票列表…", error="", trade_date="")
    try:
        pro = _pro()
        sb = _stock_basic(pro)
        meta = {r["ts_code"]: r for r in sb if _main_board(r["ts_code"])}
        if not meta:
            raise RuntimeError("股票列表为空")
        old_sectors = {r["code"]: r["sector"] for r in db.rows("SELECT code,sector FROM stocks")}

        STATUS["message"] = f"股票 {len(meta)} 只，开始拉日线…"
        db.run("DELETE FROM klines")
        last = {}
        found = 0
        latest = None
        d = datetime.date.today()
        guard = 0
        while found < days and guard < days * 4:
            guard += 1
            if d.weekday() < 5:
                ds = d.strftime("%Y%m%d")
                df = _retry(lambda: pro.daily(trade_date=ds))
                if len(df):
                    found += 1
                    if latest is None:
                        latest = ds
                    rows = []
                    for r in df.itertuples(index=False):
                        if r.ts_code not in meta:
                            continue
                        rows.append((r.ts_code, "1d", ds, r.open, r.high, r.low, r.close,
                                     r.vol, r.amount * 1000, 0))
                        if r.ts_code not in last:
                            last[r.ts_code] = r
                    if rows:
                        db.executemany(
                            "INSERT OR REPLACE INTO klines(code,period,time,open,high,low,close,volume,amount,turnover) "
                            "VALUES(?,?,?,?,?,?,?,?,?,?)", rows)
                    STATUS["progress"] = int(found / days * 88)
                    STATUS["message"] = f"日线 {found}/{days}（{ds}，{len(rows)} 只）"
                    time.sleep(0.35)
            d -= datetime.timedelta(days=1)
        if not latest:
            raise RuntimeError("未取到任何交易日数据")

        STATUS["message"] = "获取最新换手 / 估值 / 市值…"
        basic = {}
        try:
            bdf = pro.daily_basic(trade_date=latest,
                                  fields="ts_code,turnover_rate,pe,pb,total_mv,circ_mv")
            for r in bdf.itertuples(index=False):
                basic[r.ts_code] = r
        except Exception:
            pass

        now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        stock_rows = []
        for code, r in last.items():
            m = meta[code]
            b = basic.get(code)
            turnover = float(b.turnover_rate) if b and b.turnover_rate is not None else float(m.get("turnover") or 0)
            pe = float(b.pe) if b and b.pe is not None else m.get("pe")
            pb = float(b.pb) if b and b.pb is not None else m.get("pb")
            mcap = float(b.total_mv) / 10000 if b and b.total_mv is not None else float(m.get("market_cap") or 0)
            fcap = float(b.circ_mv) / 10000 if b and b.circ_mv is not None else float(m.get("float_cap") or 0)
            sector = m.get("industry") or old_sectors.get(code) or "其他"
            stock_rows.append((
                code, m["name"], m["market"], sector,
                1 if ("ST" in m["name"].upper() or "退" in m["name"]) else 0,
                r.close, r.pre_close, r.pct_chg, r.vol, r.amount * 1000,
                turnover, pe, pb, mcap, fcap, now,
            ))
        db.run("DELETE FROM stocks")
        db.executemany(
            "INSERT OR REPLACE INTO stocks(code,name,market,sector,is_st,price,prev_close,pct,volume,amount,"
            "turnover,pe,pb,market_cap,float_cap,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            stock_rows)
        db.run("INSERT OR REPLACE INTO meta(key,value) VALUES('trade_date',?)", (latest,))
        db.run("INSERT OR REPLACE INTO meta(key,value) VALUES('built_at',?)", (now,))
        STATUS["message"] = "重建首板池 / 梯队…"
        from . import strategy
        strategy.scan_pools()
        STATUS.update(running=False, progress=100, trade_date=latest,
                      message=f"完成：{len(stock_rows)} 只股票，{latest} 日线已入库")
    except Exception as e:
        STATUS.update(running=False, error=str(e)[:300], message="同步失败")
    finally:
        STATUS["running"] = False
