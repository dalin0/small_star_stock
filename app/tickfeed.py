# -*- coding: utf-8 -*-
"""全市场实时快照 -> last.js（给 ticks 页面用）

页面每 N 秒拉一次 /last.js，内容是 window.ticks = [[时间,代码,价格,涨跌幅,涨跌额,成交量(手),成交额,换手率,振幅], ...]
数据源：新浪行情（全市场代码来自 StockDB 板块接口，缓存 1 小时）
"""
import datetime
import json
import time

import requests

from . import db

_STOCKDB = "http://127.0.0.1:7899/?cmd=get&t=%E6%9D%BF%E5%9D%97*&json=1"
_HEAD = {"Referer": "https://finance.sina.com.cn/", "User-Agent": "Mozilla/5.0"}
_CACHE = {"t": 0.0, "body": "", "codes": [], "codes_t": 0.0}
TTL = 15         # last.js 缓存秒数
CODES_TTL = 3600


def _sina_symbol(code6):
    c = code6[:6]
    if c[0] == "6" or c.startswith(("5", "9")):
        return "sh" + c
    if c.startswith(("4", "8")):
        return "bj" + c
    return "sz" + c


def universe():
    """全部证券代码（6 位），优先 StockDB 板块，失败回退本地股票表。"""
    now = time.time()
    if _CACHE["codes"] and now - _CACHE["codes_t"] < CODES_TTL:
        return _CACHE["codes"]
    codes = set()
    try:
        r = requests.get(_STOCKDB, timeout=8)
        data = r.json()
        for item in data or []:
            if isinstance(item, list) and len(item) > 1 and isinstance(item[1], dict):
                for s in item[1].get("symbols") or []:
                    if isinstance(s, str) and s.isdigit():
                        codes.add(s[:6])
    except Exception as e:
        print("[last.js] 板块接口失败：%s" % e)
    if not codes:
        codes = {r["code"][:6] for r in db.rows("SELECT code FROM stocks")}
    _CACHE["codes"] = sorted(codes)
    _CACHE["codes_t"] = now
    return _CACHE["codes"]


def _quotes(codes):
    out = {}
    for i in range(0, len(codes), 600):
        batch = codes[i:i + 600]
        url = "https://hq.sinajs.cn/list=" + ",".join(_sina_symbol(c) for c in batch)
        try:
            r = requests.get(url, headers=_HEAD, timeout=8, proxies={"http": None, "https": None})
            r.encoding = "gbk"
        except Exception:
            continue
        for line in r.text.splitlines():
            if '="' not in line:
                continue
            head, val = line.split('="', 1)
            sym = head.split("hq_str_")[-1]
            parts = val.rstrip('";').split(",")
            if len(parts) < 32:
                continue
            try:
                prev = float(parts[2] or 0)
                price = float(parts[3] or 0)
                high = float(parts[4] or 0)
                low = float(parts[5] or 0)
                vol = float(parts[8] or 0)
                amt = float(parts[9] or 0)
            except Exception:
                continue
            if prev <= 0 or price <= 0:
                continue
            # 页面按「小数」解释涨跌幅/振幅（0.1012 = 10.12%）
            pct = price / prev - 1
            amp = (high - low) / prev if high and low else 0.0
            t = parts[31] if len(parts) > 31 and parts[31] else datetime.datetime.now().strftime("%H:%M:%S")
            out[sym[2:]] = [t, sym[2:], round(price, 2), round(pct, 4), round(price - prev, 2),
                            round(vol / 100, 0), round(amt, 0), 0, round(amp, 4)]
    return out


def build():
    """生成 last.js 内容（带缓存）。"""
    now = time.time()
    if _CACHE["body"] and now - _CACHE["t"] < TTL:
        return _CACHE["body"]
    codes = universe()
    q = _quotes(codes) if codes else {}
    # 行情源抖动时，宁可给上一份快照，也不要给空列表
    if len(q) < 100 and _CACHE["body"] and _CACHE.get("rows", 0) > 100:
        _CACHE["t"] = now
        return _CACHE["body"]
    rows = list(q.values())
    rows.sort(key=lambda x: (-(x[3] or -9), x[1]))
    body = "window.ticks = " + json.dumps(rows, ensure_ascii=False, separators=(",", ":")) + ";"
    _CACHE["body"] = body
    _CACHE["t"] = now
    _CACHE["rows"] = len(rows)
    return body
