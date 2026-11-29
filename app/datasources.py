# -*- coding: utf-8 -*-
"""多数据源适配：东方财富（无需 token）/ 通达信（pytdx）/ 同花顺（网页接口，仅日线可用）。

统一返回 stockdb_source.fetch_kline 的 bar 结构：
    {"time","open","high","low","close","volume","amount","turnover","pct_chg","pre_close"}
volume 统一为「股」，amount 为「元」。

覆盖与限制（实测 2026-11）：
- 东方财富：日/周/月线全历史；1m 只返回最近 1 个交易日，5m/15m/30m/60m 也只有近期；
- 通达信：需 pip install pytdx，1m 一般只有最近几个月；
- 同花顺：日线免费接口是差分编码（未启用），iFinD 需要付费账号。
"""
import datetime
import json
import os
import re

import requests

EM_URL = "https://push2his.eastmoney.com/api/qt/stock/kline/get"
EM_HEAD = {"User-Agent": "Mozilla/5.0", "Referer": "https://quote.eastmoney.com/"}
KLT = {"1m": "1", "5m": "5", "15m": "15", "30m": "30", "60m": "60",
       "1d": "101", "1w": "102", "1M": "103"}
FQT = {"none": "0", "qfq": "1", "hfq": "2"}


def _ymd(v):
    s = str(v or "").replace("-", "")[:8]
    return s


def _secid(code):
    c = str(code).split(".")[0]
    return ("1." if c.startswith(("6", "9")) else "0.") + c


# ---------------------------------------------------------------- 东方财富
def em_kline(code, period="1d", start=None, end=None, fq="qfq", limit=100000):
    today = datetime.date.today()
    start = _ymd(start) if start else (today - datetime.timedelta(days=3650)).strftime("%Y%m%d")
    end = _ymd(end) if end else today.strftime("%Y%m%d")
    params = {
        "secid": _secid(code), "fields1": "f1,f2,f3,f4,f5,f6",
        "fields2": "f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61",
        "klt": KLT.get(period, "101"), "fqt": FQT.get(fq, "1"),
        "beg": start, "end": end, "lmt": str(limit),
    }
    r = requests.get(EM_URL, params=params, headers=EM_HEAD, timeout=8)
    data = (r.json() or {}).get("data") or {}
    bars = []
    for line in (data.get("klines") or []):
        p = line.split(",")
        if len(p) < 6:
            continue
        try:
            bars.append({
                "time": p[0], "open": float(p[1]), "close": float(p[2]),
                "high": float(p[3]), "low": float(p[4]),
                "volume": float(p[5]) * 100,          # 手 -> 股
                "amount": float(p[6]) if len(p) > 6 else 0,
                "turnover": None, "pct_chg": None, "pre_close": None,
            })
        except Exception:
            continue
    bars.sort(key=lambda b: b["time"])
    return bars


# ---------------------------------------------------------------- 通达信
TDX_SERVERS = [("180.153.18.170", 7709), ("124.71.187.122", 7709), ("122.51.120.217", 7709),
               ("111.229.247.189", 7709), ("119.147.212.81", 7709), ("123.125.108.14", 7709)]


def tdx_kline(code, period="1d", start=None, end=None, fq="qfq", limit=800):
    try:
        from pytdx.hq import TdxHq_API
    except ImportError:
        raise RuntimeError("未安装 pytdx，请先 pip install pytdx")
    c = str(code).split(".")[0]
    market = 1 if c.startswith(("6", "9")) else 0
    cat = {"1m": 8, "5m": 0, "15m": 1, "30m": 2, "60m": 3, "1d": 9, "1w": 5, "1M": 6}.get(period, 9)
    api = TdxHq_API()
    for ip, port in TDX_SERVERS:
        try:
            if api.connect(ip, port, time_out=3):
                rows = []
                for off in range(0, max(limit, 800), 800):
                    part = api.get_security_bars(cat, market, c, off, 800) or []
                    rows = part + rows
                    if len(part) < 800:
                        break
                api.disconnect()
                bars = []
                for r in rows:
                    t = str(r.get("datetime") or "")
                    bars.append({"time": t, "open": r["open"], "high": r["high"], "low": r["low"],
                                 "close": r["close"], "volume": float(r.get("vol") or 0) * 100,
                                 "amount": float(r.get("amount") or 0), "turnover": None,
                                 "pct_chg": None, "pre_close": None})
                return bars
        except Exception:
            continue
    return []


# ---------------------------------------------------------------- 同花顺
def ths_kline(code, period="1d", start=None, end=None, fq="qfq", limit=10000):
    """同花顺免费网页接口。日线是差分编码（价+量分离），当前只做连通性探测，
    正式取值请用东方财富或 StockDB。接入 iFinD 需要付费账号。"""
    raise RuntimeError("同花顺免费接口为差分编码，未启用；如需请接入 iFinD（付费）")


def ths_probe(code="600519"):
    """探测同花顺接口是否可达，返回 (ok, 说明)。"""
    try:
        r = requests.get("https://d.10jqka.com.cn/v6/line/hs_%s/01/all.js" % str(code).split(".")[0],
                         headers={"User-Agent": "Mozilla/5.0",
                                  "Referer": "https://stockpage.10jqka.com.cn/"}, timeout=6)
        m = re.match(r"^[^(]*\((.*)\)\s*;?\s*$", r.text, re.S)
        if not m:
            return False, "返回格式异常"
        obj = json.loads(m.group(1))
        return True, "总数 %s，起始 %s" % (obj.get("total"), obj.get("start"))
    except Exception as e:
        return False, str(e)[:80]

# ---------------------------------------------------------------- 新浪（备用）
SINA_URL = "https://money.finance.sina.com.cn/quotes_service/api/json_v2.php/CN_MarketData.getKLineData"
SINA_SCALE = {"1d": "240", "5m": "5", "15m": "15", "30m": "30", "60m": "60"}
SINA_HEAD = {"User-Agent": "Mozilla/5.0", "Referer": "https://finance.sina.com.cn/"}


def _sina_symbol(code):
    c = str(code).split(".")[0]
    if c.startswith(("6", "9")):
        return "sh" + c
    if c.startswith(("8", "4", "92")):
        return "bj" + c
    return "sz" + c


def sina_kline(code, period="1d", start=None, end=None, fq="qfq", limit=1023):
    """新浪 K 线：日线（最多 1023 根≈4 年）、5/15/30/60 分钟（仅近期）。价格不复权。"""
    scale = SINA_SCALE.get(period)
    if not scale:
        return []
    n = min(int(limit or 1023), 1023)
    r = requests.get(SINA_URL, params={"symbol": _sina_symbol(code), "scale": scale,
                                       "ma": "no", "datalen": str(n)},
                     headers=SINA_HEAD, timeout=8)
    rows = r.json() if r.text.strip().startswith("[") else []
    bars = []
    for x in rows or []:
        try:
            bars.append({"time": x["day"], "open": float(x["open"]), "high": float(x["high"]),
                         "low": float(x["low"]), "close": float(x["close"]),
                         "volume": float(x.get("volume") or 0), "amount": 0,
                         "turnover": None, "pct_chg": None, "pre_close": None})
        except Exception:
            continue
    bars.sort(key=lambda b: b["time"])
    return bars
