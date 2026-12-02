"""实时行情：东财指数/涨跌家数/成交额 + 涨停池（真实连板）+ 龙虎榜（真实净买入）。"""
import datetime
import time
from collections import defaultdict

import requests

from . import db

_UT = "7eea3edcaed734bea9cbfc24409ed989"
_URL = "https://push2.eastmoney.com/api/qt/ulist.np/get"
_PARAMS = {
    "fltt": 2,
    "secids": "1.000001,0.399001,0.399006,1.000688",
    "fields": "f2,f3,f4,f6,f12,f14,f104,f105,f106",
}
_POOL_URL = "https://push2ex.eastmoney.com/getTopic{}Pool"
_DRAGON_URL = "https://datacenter-web.eastmoney.com/api/data/v1/get"
_HEADERS = {"Referer": "https://quote.eastmoney.com/", "User-Agent": "Mozilla/5.0"}
_CACHE = {"t": 0.0, "data": None}
_TTL = 20.0

# 涨停梯队独立缓存：15:01 的任务只刷新它，不动 _CACHE（实时排行用的行情）
_LADDER = {"t": 0.0, "data": None}


def clear_cache():
    _CACHE["data"] = None
    _CACHE["t"] = 0.0


def clear_ladder_cache():
    _LADDER["t"] = 0.0


def _fetch_pool(kind, date, pagesize=1):
    global _POOL_DOWN_UNTIL
    if time.time() < _POOL_DOWN_UNTIL:
        return {}
    try:
        r = requests.get(_POOL_URL.format(kind), params={
            "ut": _UT, "dpt": "wz.ztzt", "Pageindex": 0,
            "pagesize": pagesize, "sort": "fbt:asc", "date": date,
        }, timeout=3, headers=_HEADERS)
        r.raise_for_status()
        data = r.json().get("data") or {}
        if not data:
            _POOL_DOWN_UNTIL = time.time() + 60
        return data
    except Exception:
        _POOL_DOWN_UNTIL = time.time() + 60
        return {}


def _fbt_sec(fbt):
    try:
        v = int(fbt)
    except Exception:
        return None
    return (v // 10000) * 3600 + ((v // 100) % 100) * 60 + (v % 100)


def _fetch_dragon(date_iso):
    try:
        r = requests.get(_DRAGON_URL, params={
            "reportName": "RPT_DAILYBILLBOARD_DETAILSNEW",
            "columns": "ALL",
            "filter": f"(TRADE_DATE='{date_iso}')",
            "pageNumber": 1, "pageSize": 40,
            "sortColumns": "BILLBOARD_NET_AMT", "sortTypes": -1,
            "source": "WEB", "client": "WEB",
        }, timeout=6, headers={"Referer": "https://data.eastmoney.com/", "User-Agent": "Mozilla/5.0"})
        return (r.json().get("result") or {}).get("data") or []
    except Exception:
        return []


_SINA_DOWN_UNTIL = 0.0
_QCACHE = {}          # code -> (ts, quote) 逐码缓存，5 秒有效
_POOL_DOWN_UNTIL = 0.0
_MK_DOWN_UNTIL = 0.0    # 指数接口熔断（失败后 120 秒内不再尝试）  # 涨停池接口熔断（失败后 60 秒内不再尝试）


def _sina_quotes(codes, ttl=5.0):
    global _SINA_DOWN_UNTIL
    now = time.time()
    out = {}
    need = []
    for c in codes:
        v = _QCACHE.get(c)
        if v and now - v[0] < ttl:
            out[c] = v[1]
        else:
            need.append(c)
    if not need:
        return out
    if now < _SINA_DOWN_UNTIL:
        return out
    for i in range(0, len(need), 600):
        batch = need[i:i + 600]
        q = ",".join(("sh" if c.endswith(".SH") else ("sz" if c.endswith(".SZ") else "bj")) + c[:6] for c in batch)
        try:
            r = requests.get("https://hq.sinajs.cn/list=" + q, headers={
                "Referer": "https://finance.sina.com.cn/", "User-Agent": "Mozilla/5.0"},
                timeout=4, proxies={"http": None, "https": None})
            r.encoding = "gbk"
            for line in r.text.splitlines():
                if '="' not in line:
                    continue
                head, val = line.split('="', 1)
                sym = head.split("hq_str_")[-1]
                parts = val.rstrip('";').split(",")
                if len(parts) < 3:
                    continue
                try:
                    op, prev = float(parts[1]), float(parts[2])
                except Exception:
                    continue
                if prev > 0:
                    market = sym[:2]
                    full = sym[2:] + (".SH" if market == "sh" else (".SZ" if market == "sz" else ".BJ"))
                    price = float(parts[3]) if len(parts) > 3 and parts[3] else 0.0
                    if price <= 0:
                        continue          # 集合竞价未成交/停牌：不给价格，避免算出 -100%
                    try:
                        b1v = float(parts[10] or 0) if len(parts) > 10 else 0.0
                    except Exception:
                        b1v = 0.0
                    _QCACHE[full] = (now, {
                        "bid1_vol": b1v, "price": round(price, 2),
                        "prev_close": round(prev, 2),
                        "open": round(op, 2) if op > 0 else None,
                        "open_pct": round((op - prev) / prev * 100.0, 2) if op > 0 else None,
                        "pct": round((price - prev) / prev * 100.0, 2),
                    })
                    out[full] = {
                        "bid1_vol": b1v,
                        "price": round(price, 2),
                        "prev_close": round(prev, 2),
                        "open": round(op, 2) if op > 0 else None,
                        "open_pct": round((op - prev) / prev * 100.0, 2) if op > 0 else None,
                        "pct": round((price - prev) / prev * 100.0, 2),
                    }
        except Exception:
            _SINA_DOWN_UNTIL = time.time() + 20
            break
    return out


_SEAL_CACHE = {}


def historical_seal_times(date8):
    """日期(date8=20261126)对应涨停池的首封时间，精确到秒：{code: "09:39:12"}。"""
    if not date8 or len(str(date8)) != 8:
        return {}
    hit = _SEAL_CACHE.get(date8)
    if hit and time.time() - hit[0] < 3600:
        return hit[1]
    out = {}
    try:
        zt = _fetch_pool("ZT", date8, 500)
        for x in (zt.get("pool") or []):
            code = str(x.get("c") or "")
            fbt = x.get("fbt")
            s = str(fbt).zfill(6) if fbt is not None else ""
            if code and len(s) >= 6:
                suffix = ".SH" if x.get("m") == 1 else ".SZ"
                out[code + suffix] = s[:2] + ":" + s[2:4] + ":" + s[4:6]
    except Exception:
        pass
    _SEAL_CACHE[date8] = (time.time(), out)
    return out


def seal_time_seconds(date8, code, current=""):
    """首封时间补到秒：库里只有 HH:MM 时用历史涨停池的 fbt 覆盖。"""
    cur = str(current or "")
    if len(cur) >= 8:
        return cur
    sec = historical_seal_times(date8).get(code)
    return sec or cur


def backfill_ladder_seal(date8):
    """把 ladder 表里不到秒的首封时间补成 HH:MM:SS，返回修正条数。"""
    m = historical_seal_times(date8)
    if not m:
        return 0
    n = 0
    for r in db.rows("SELECT id,code,seal_time FROM ladder WHERE trade_date=?", (date8,)):
        s = m.get(r["code"])
        if s and len(str(r["seal_time"] or "")) < 8:
            db.run("UPDATE ladder SET seal_time=? WHERE id=?", (s, r["id"]))
            n += 1
    return n


def save_ladder_db(lad):
    """把涨停梯队快照写入 ladder 表（15:01 / 手动刷新用）。"""
    d = (lad.get("date") or "").replace("-", "")
    if not d or not lad.get("items"):
        return
    try:
        db.run("DELETE FROM ladder WHERE trade_date=?", (d,))
        for x in lad["items"]:
            db.run("INSERT INTO ladder(code,trade_date,name,sector,board_count,seal_time,open_times,gain,"
                   "fund,amount,is_leader,turnover,price) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                   (x["code"], d, x["name"], x["sector"], x["board_count"],
                    x.get("seal_time", ""), x.get("open_times", 0), x.get("gain", 0),
                    x.get("fund", 0), x.get("amount", 0), 1 if x.get("is_leader") else 0,
                    x.get("turnover", 0), x.get("price", 0)))
    except Exception:
        pass


def db_ladder():
    """从 ladder 表读最近一天的梯队（不联网）。"""
    try:
        d = (db.one("SELECT MAX(trade_date) d FROM ladder") or {}).get("d")
        if not d:
            return None
        rows = db.rows("SELECT code,name,sector,board_count,seal_time,open_times,gain,"
                       "fund,amount,is_leader,turnover,price FROM ladder WHERE trade_date=?", (d,))
        if not rows:
            return None
        items = [dict(r) for r in rows]
        lbs = [int(x.get("board_count") or 1) for x in items]
        return {
            "date": ("%s-%s-%s" % (d[:4], d[4:6], d[6:8])) if len(d) == 8 else d,
            "updated_at": "",
            "items": items,
            "leaders": [],
            "sector_map": {x["code"]: x["sector"] for x in items},
            "limit_up": len(items),
            "max_board": max(lbs) if lbs else None,
            "first_board": sum(1 for x in lbs if x == 1) if lbs else None,
            "two_plus": sum(1 for x in lbs if x >= 2) if lbs else None,
        }
    except Exception:
        return None


def peek_ladder():
    data = _LADDER.get("data")
    if data and data.get("items") and data.get("date") == datetime.date.today().isoformat():
        return data
    return None


def current_ladder():
    return peek_ladder() or db_ladder()


def fetch_ladder(force=False):
    """联网抓真实涨停池，构建梯队 + 板块龙头，并落库。"""
    now = time.time()
    if not force and _LADDER["data"] is not None and now - _LADDER["t"] < _TTL:
        return _LADDER["data"]

    today = datetime.date.today()
    date_str = today.strftime("%Y%m%d")
    zt = _fetch_pool("ZT", date_str, 500)
    pool = zt.get("pool") or []
    lbs = [int(x.get("lbc") or 1) for x in pool]

    ladder = []
    sector_map = {}
    for x in pool:
        code = str(x.get("c") or "")
        if not code:
            continue
        suffix = ".SH" if x.get("m") == 1 else ".SZ"
        fbt = x.get("fbt")
        lbt = x.get("lbt")          # 最后封板时间（炸板后重新封板的时间）
        zbc = int(x.get("zbc") or 0)
        # 炸过板的票，显示最后一次封板时间；未炸板显示首次封板时间
        use = lbt if (zbc > 0 and lbt) else fbt
        s = str(use).zfill(6) if use is not None else ""
        seal = (s[:2] + ":" + s[2:4] + ":" + s[4:6]) if len(s) >= 6 else ""
        item = {
            "code": code + suffix, "name": x.get("n") or "",
            "sector": x.get("hybk") or "其他",
            "board_count": int(x.get("lbc") or 1),
            "seal_time": seal,
            "open_times": int(x.get("zbc") or 0),
            "gain": round(float(x.get("zdp") or 0) / 100, 4),
            "price": round(float(x.get("p") or 0) / 1000, 2),
            "amount": round(float(x.get("amount") or 0) / 1e8, 2),
            "fund": round(float(x.get("fund") or 0) / 1e8, 2),
            "fbt_sec": _fbt_sec(fbt),
            "turnover": round(float(x.get("hs") or 0), 2),
        }
        ladder.append(item)
        sector_map[code] = item["sector"]

    # 板块龙头：封板时间 + 封单强度 + 连板数 + 同板块跟随涨停
    by_sector = defaultdict(list)
    for it in ladder:
        by_sector[it["sector"]].append(it)
    leaders = []
    for sector, group in by_sector.items():
        n = len(group)
        best = None
        for it in group:
            fbt = it.get("fbt_sec")
            time_score = 0.0
            if fbt:
                time_score = 1.0 - (fbt - (9 * 3600 + 25 * 60)) / (15 * 3600 - (9 * 3600 + 25 * 60))
                time_score = max(0.0, min(1.0, time_score))
            ratio = it["fund"] / max(it["amount"], 0.01)
            strength = min(1.0, ratio / 1.5) * (1 - min(it["open_times"], 3) * 0.15)
            board = min(it["board_count"] / 6.0, 1.0)
            followers = sum(1 for o in group if o is not it and o.get("fbt_sec") and fbt and o["fbt_sec"] > fbt)
            follow = followers / max(n - 1, 1)
            score = 0.35 * time_score + 0.25 * strength + 0.20 * board + 0.20 * follow
            it["followers"] = followers
            it["leader_score"] = round(score, 3)
            it["is_leader"] = False
            if best is None or score > best[0]:
                best = (score, it)
        if best:
            best[1]["is_leader"] = True
            leaders.append({
                "sector": sector,
                "code": best[1]["code"],
                "name": best[1]["name"],
                "board_count": best[1]["board_count"],
                "seal_time": best[1]["seal_time"],
                "fund": best[1]["fund"],
                "followers": best[1]["followers"],
                "score": round(best[0], 3),
            })

    data = {
        "date": today.isoformat(),
        "updated_at": datetime.datetime.now().strftime("%H:%M:%S"),
        "items": ladder,
        "leaders": leaders,
        "sector_map": sector_map,
        "limit_up": zt.get("tc"),
        "max_board": max(lbs) if lbs else None,
        "first_board": sum(1 for x in lbs if x == 1) if lbs else None,
        "two_plus": sum(1 for x in lbs if x >= 2) if lbs else None,
    }
    save_ladder_db(data)
    _LADDER.update(t=now, data=data)
    return data


def fetch_market():
    now = time.time()
    if _CACHE["data"] is not None and now - _CACHE["t"] < _TTL:
        return _CACHE["data"]

    global _MK_DOWN_UNTIL
    diff = None
    if time.time() >= _MK_DOWN_UNTIL:
        for _ in range(2):
            try:
                r = requests.get(_URL, params=_PARAMS, timeout=3, headers=_HEADERS,
                                 proxies={"http": None, "https": None})
                r.raise_for_status()
                diff = r.json()["data"]["diff"]
                break
            except Exception:
                time.sleep(0.2)
        if diff is None:
            _MK_DOWN_UNTIL = time.time() + 120
    if diff is None:
        # 指数接口失败：有旧快照就直接复用，避免每次卡在重建梯队上
        if _CACHE["data"] is not None:
            return _CACHE["data"]
        lad = current_ladder()
        if lad is None:
            return _CACHE["data"]
        return {
            "source": "local", "date": datetime.date.today().isoformat(),
            "updated_at": datetime.datetime.now().strftime("%H:%M:%S"),
            "indexes": [], "up": 0, "down": 0, "flat": 0,
            "amount": 0, "amount_sh": 0, "amount_sz": 0,
            "limit_up": lad.get("limit_up"), "limit_down": None, "broken": None,
            "max_board": lad.get("max_board"), "first_board": lad.get("first_board"),
            "two_plus": lad.get("two_plus"),
            "ladder": lad.get("items") or [], "leaders": lad.get("leaders") or [],
            "dragon": [], "dragon_date": "",
        }

    idx = []
    for d in diff:
        idx.append({
            "name": d.get("f14"), "code": d.get("f12"),
            "value": d.get("f2"), "change": d.get("f4"), "pct": d.get("f3"),
            "amount": d.get("f6"),
            "up": d.get("f104") or 0, "down": d.get("f105") or 0, "flat": d.get("f106") or 0,
        })
    by_code = {x["code"]: x for x in idx}
    sh, sz = by_code.get("000001"), by_code.get("399001")

    today = datetime.date.today()
    lad = current_ladder()
    if lad is None:
        lad = {"date": today.isoformat(), "items": [], "leaders": [], "sector_map": {},
               "limit_up": None, "max_board": None, "first_board": None, "two_plus": None}
    ladder = lad["items"]
    leaders = lad["leaders"]
    sector_map = lad["sector_map"]

    dragon = []
    dragon_date = ""
    for delta in range(0, 5):
        d = (today - datetime.timedelta(days=delta)).isoformat()
        rows = _fetch_dragon(d)
        if rows:
            dragon_date = d
            for x in rows[:20]:
                code = str(x.get("SECURITY_CODE") or "")
                mkt = x.get("MARKET") or ""
                suffix = {"SH": ".SH", "SZ": ".SZ", "BJ": ".BJ"}.get(mkt, ".SZ")
                dragon.append({
                    "code": code + suffix,
                    "name": x.get("SECURITY_NAME_ABBR") or "",
                    "sector": sector_map.get(code) or "其他",
                    "pct": round(float(x.get("CHANGE_RATE") or 0), 2),
                    "amount": round(float(x.get("ACCUM_AMOUNT") or 0) / 1e8, 2),
                    "net": round(float(x.get("BILLBOARD_NET_AMT") or 0) / 1e8, 2),
                    "buy": round(float(x.get("BILLBOARD_BUY_AMT") or 0) / 1e8, 2),
                    "sell": round(float(x.get("BILLBOARD_SELL_AMT") or 0) / 1e8, 2),
                    "reason": x.get("EXPLANATION") or x.get("EXPLAIN") or "",
                })
            break

    data = {
        "source": "eastmoney",
        "date": today.isoformat(),
        "updated_at": datetime.datetime.now().strftime("%H:%M:%S"),
        "indexes": [{"name": x["name"], "value": x["value"], "change": x["change"], "pct": x["pct"]} for x in idx],
        "up": (sh["up"] if sh else 0) + (sz["up"] if sz else 0),
        "down": (sh["down"] if sh else 0) + (sz["down"] if sz else 0),
        "flat": (sh["flat"] if sh else 0) + (sz["flat"] if sz else 0),
        "amount": round(((sh["amount"] if sh else 0) + (sz["amount"] if sz else 0)) / 1e8, 0),
        "amount_sh": round((sh["amount"] if sh else 0) / 1e8, 0),
        "amount_sz": round((sz["amount"] if sz else 0) / 1e8, 0),
        "limit_up": lad["limit_up"],
        "limit_down": None,
        "broken": None,
        "max_board": lad["max_board"],
        "first_board": lad["first_board"],
        "two_plus": lad["two_plus"],
        "ladder": ladder,
        "leaders": leaders,
        "dragon": dragon,
        "dragon_date": dragon_date,
    }
    _CACHE.update(t=now, data=data)
    return data


_PRICE_CACHE = {}


def live_price(code, ttl=5.0):
    """单只实时价（5 秒缓存 + 失败重试一次），供持仓/复盘共用，保证两处一致。"""
    c = _PRICE_CACHE.get(code)
    now = time.time()
    if c and now - c[0] < ttl:
        return c[1]
    p = 0.0
    for _ in range(2):
        q = _sina_quotes([code]).get(code) or {}
        try:
            p = float(q.get("price") or 0)
        except Exception:
            p = 0.0
        if p > 0:
            break
        time.sleep(0.3)
    if p <= 0 and c:
        return c[1]
    _PRICE_CACHE[code] = (now, p)
    return p
