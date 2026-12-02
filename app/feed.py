# -*- coding: utf-8 -*-
"""统一行情源（借鉴 vnpy Gateway 抽象）

所有实时行情从这里出，统一处理：代理直连、超时、重试、逐码缓存、熔断。
新数据源只需实现 quotes(codes) 并注册到 SOURCES。
"""
import time

import requests

from . import db

_HEAD = {"Referer": "https://finance.sina.com.cn/", "User-Agent": "Mozilla/5.0"}
_NO_PROXY = {"http": None, "https": None}


class SinaFeed:
    name = "sina"
    TTL = 5.0

    def __init__(self):
        self.cache = {}          # code -> (ts, quote)
        self.down_until = 0.0
        self.batch = 600

    @staticmethod
    def _sym(code):
        c = code[:6]
        if c[0] == "6" or c.startswith(("5", "9")):
            return "sh" + c
        if c.startswith(("4", "8")):
            return "bj" + c
        return "sz" + c

    def quotes(self, codes, ttl=None):
        ttl = self.TTL if ttl is None else ttl
        now = time.time()
        out, need = {}, []
        for c in codes:
            v = self.cache.get(c)
            if v and now - v[0] < ttl:
                out[c] = v[1]
            else:
                need.append(c)
        if not need or now < self.down_until:
            return out
        for i in range(0, len(need), self.batch):
            batch = need[i:i + self.batch]
            url = "https://hq.sinajs.cn/list=" + ",".join(self._sym(c) for c in batch)
            try:
                r = requests.get(url, headers=_HEAD, timeout=6, proxies=_NO_PROXY)
                r.encoding = "gbk"
            except Exception:
                self.down_until = time.time() + 15
                break
            for line in r.text.splitlines():
                q = self._parse(line)
                if not q:
                    continue
                self.cache[q["code"]] = (now, q)
                out[q["code"]] = q
        if len(self.cache) > 8000:
            self.cache = {k: v for k, v in self.cache.items() if now - v[0] < 60}
        return out

    @staticmethod
    def _parse(line):
        if '="' not in line:
            return None
        head, val = line.split('="', 1)
        sym = head.split("hq_str_")[-1]
        p = val.rstrip('";').split(",")
        if len(p) < 32:
            return None
        try:
            op, prev = float(p[1] or 0), float(p[2] or 0)
            price = float(p[3] or 0)
            high, low = float(p[4] or 0), float(p[5] or 0)
            vol, amt = float(p[8] or 0), float(p[9] or 0)
            b1v = float(p[10] or 0)
        except Exception:
            return None
        if prev <= 0 or price <= 0:
            return None
        code = sym[2:] + (".SH" if sym.startswith("sh") else (".SZ" if sym.startswith("sz") else ".BJ"))
        return {
            "code": code, "price": round(price, 2), "prev_close": round(prev, 2),
            "open": round(op, 2) if op > 0 else None,
            "open_pct": round((op - prev) / prev * 100.0, 2) if op > 0 else None,
            "pct": round((price - prev) / prev * 100.0, 2),
            "high": high, "low": low, "volume": vol, "amount": amt, "bid1_vol": b1v,
            "time": p[31] if len(p) > 31 else "",
        }


class LocalFeed:
    """本地库兜底：实时源不可用时给最近收盘价。"""
    name = "local"

    def quotes(self, codes):
        out = {}
        for c in codes:
            r = db.one("SELECT price, prev_close, pct FROM stocks WHERE code=?", (c,))
            if r and r.get("price"):
                out[c] = {"code": c, "price": float(r["price"]), "prev_close": float(r["prev_close"] or 0),
                          "open": None, "open_pct": None, "pct": float(r["pct"] or 0),
                          "high": 0, "low": 0, "volume": 0, "amount": 0, "bid1_vol": 0, "time": ""}
        return out


SOURCES = {"sina": SinaFeed(), "local": LocalFeed()}


def quotes(codes, ttl=None, fallback=True):
    codes = list(dict.fromkeys(codes))
    out = SOURCES["sina"].quotes(codes, ttl)
    if fallback and len(out) < len(codes):
        miss = [c for c in codes if c not in out]
        if miss:
            out.update(SOURCES["local"].quotes(miss))
    return out


def live_price(code, ttl=5.0):
    q = SOURCES["sina"].quotes([code], ttl).get(code)
    return float(q["price"]) if q else 0.0
