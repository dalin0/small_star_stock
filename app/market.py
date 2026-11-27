"""实时行情：东财指数/涨跌家数/成交额 + 涨停池（真实连板）+ 龙虎榜（真实净买入）。"""
import datetime
import time
from collections import defaultdict

import requests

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


def clear_cache():
    _CACHE["data"] = None
    _CACHE["t"] = 0.0


def _fetch_pool(kind, date, pagesize=1):
    try:
        r = requests.get(_POOL_URL.format(kind), params={
            "ut": _UT, "dpt": "wz.ztzt", "Pageindex": 0,
            "pagesize": pagesize, "sort": "fbt:asc", "date": date,
        }, timeout=5, headers=_HEADERS)
        r.raise_for_status()
        return r.json().get("data") or {}
    except Exception:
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


def fetch_market():
    now = time.time()
    if _CACHE["data"] is not None and now - _CACHE["t"] < _TTL:
        return _CACHE["data"]
    try:
        r = requests.get(_URL, params=_PARAMS, timeout=4, headers=_HEADERS)
        r.raise_for_status()
        diff = r.json()["data"]["diff"]
    except Exception:
        return _CACHE["data"]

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
    date_str = today.strftime("%Y%m%d")
    zt = _fetch_pool("ZT", date_str, 500)
    dt = _fetch_pool("DT", date_str, 1)
    zb = _fetch_pool("ZB", date_str, 1)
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
        s = str(fbt).zfill(6) if fbt is not None else ""
        seal = (s[:2] + ":" + s[2:4]) if len(s) >= 4 else ""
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
        }
        ladder.append(item)
        sector_map[code] = item["sector"]

    # 板块龙头评分：封板时间 + 封单强度 + 连板数 + 同板块跟随涨停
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
                "reason": f"{best[1]['board_count']}板 · {best[1]['seal_time'] or '--'} 首封 · 封单 {best[1]['fund']}亿 · 同板块 {best[1]['followers']} 只跟涨",
            })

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
        "limit_up": zt.get("tc"),
        "limit_down": dt.get("tc"),
        "broken": zb.get("tc"),
        "max_board": max(lbs) if lbs else None,
        "first_board": sum(1 for x in lbs if x == 1) if lbs else None,
        "two_plus": sum(1 for x in lbs if x >= 2) if lbs else None,
        "ladder": ladder,
        "leaders": leaders,
        "dragon": dragon,
        "dragon_date": dragon_date,
    }
    _CACHE.update(t=now, data=data)
    return data
