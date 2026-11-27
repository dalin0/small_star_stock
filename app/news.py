"""财经快讯：东财快讯（主）+ 新浪 7x24（兜底），关联股票 + 「国家」关键词标记。"""
import datetime
import json
import re
import time

import requests

from . import db

_EM_URL = "https://newsapi.eastmoney.com/kuaixun/v1/getlist_102_ajaxResult_{}_1_.html"
_SINA_URL = "https://zhibo.sina.com.cn/api/zhibo/feed"
_HEADERS = {"User-Agent": "Mozilla/5.0"}
_CODE_RE = re.compile(r"(\d{6})\.(SH|SZ|BJ)")
_IMPORTANT = ("国家", "国务院", "央行", "证监会", "财政部", "发改委", "工信部", "重磅", "突发", "降准", "降息", "利好")
_CACHE = {"t": 0.0, "data": None, "limit": 0}
_TTL = 60.0


def _stock_map():
    rows = db.rows("SELECT code,name,sector FROM stocks")
    by_code = {r["code"]: r for r in rows}
    by_name = {r["name"]: r for r in rows if len(r["name"]) >= 4 and not r["name"].startswith(("中国", "国家"))}
    return by_code, by_name


def _stocks_from_text(text, by_code, by_name):
    out, seen = [], set()
    for m in _CODE_RE.finditer(text):
        code = m.group(1) + "." + m.group(2)
        if code in seen:
            continue
        row = by_code.get(code)
        if row:
            out.append({"code": code, "name": row["name"], "sector": row["sector"]})
            seen.add(code)
    if not out:
        for name, row in by_name.items():
            if name and name in text:
                out.append({"code": row["code"], "name": row["name"], "sector": row["sector"]})
                seen.add(row["code"])
                if len(out) >= 5:
                    break
    return out[:5]


def _fmt_time(t):
    t = (t or "").strip()
    return t[5:16] if len(t) >= 16 else t


def _fetch_eastmoney(limit):
    try:
        r = requests.get(_EM_URL.format(limit), headers=_HEADERS, timeout=6)
        r.raise_for_status()
        text = r.text.split("=", 1)[1].rstrip(";").strip() if "=" in r.text else r.text
        data = json.loads(text)
        return data.get("LivesList", [])
    except Exception:
        return None


def _fetch_sina(limit):
    try:
        r = requests.get(_SINA_URL, params={"page": 1, "page_size": limit, "zhibo_id": 152,
                                            "tag_id": 0, "dire": "f", "dpc": 1},
                         headers=_HEADERS, timeout=6)
        r.raise_for_status()
        return r.json().get("result", {}).get("data", {}).get("feed", {}).get("list", [])
    except Exception:
        return None


def fetch_news(limit=60, force=False):
    limit = max(1, min(int(limit or 60), 100))
    now = time.time()
    if (not force and _CACHE["data"] is not None and now - _CACHE["t"] < _TTL
            and _CACHE.get("limit", 0) >= limit):
        d = _CACHE["data"]
        return {"updated_at": d["updated_at"], "list": d["list"][:limit]}

    by_code, by_name = _stock_map()
    out = []
    em = _fetch_eastmoney(limit)
    if em:
        for x in em:
            title = x.get("title") or ""
            digest = x.get("digest") or ""
            text = title + digest
            reason = next((w for w in _IMPORTANT if w in text), "")
            out.append({
                "id": str(x.get("id") or x.get("newsid") or ""),
                "time": _fmt_time(x.get("showtime")),
                "title": title,
                "digest": digest,
                "url": x.get("url_w") or x.get("url_unique") or "",
                "tags": [],
                "has_country": "国家" in text,
                "important": bool(reason), "important_reason": reason,
                "stocks": _stocks_from_text(text, by_code, by_name),
            })
    if not out:
        sina = _fetch_sina(limit)
        if sina:
            for x in sina:
                text = x.get("rich_text") or ""
                try:
                    ext = json.loads(x.get("ext") or "{}")
                except Exception:
                    ext = {}
                stocks = []
                for s in (ext.get("stocks") or []):
                    code = str(s.get("code") or s.get("stock_code") or "")
                    if not code:
                        continue
                    suffix = ".SH" if code.startswith("6") else (".BJ" if code.startswith(("4", "8")) else ".SZ")
                    full = code + suffix
                    row = by_code.get(full)
                    if row:
                        stocks.append({"code": full, "name": row["name"], "sector": row["sector"]})
                reason = next((w for w in _IMPORTANT if w in text), "")
                out.append({
                    "id": str(x.get("id") or ""),
                    "time": _fmt_time(x.get("create_time")),
                    "title": text[:60],
                    "digest": text,
                    "url": x.get("docurl") or "",
                    "tags": [t.get("name") for t in (x.get("tag") or []) if t.get("name")],
                    "has_country": "国家" in text,
                    "important": bool(reason), "important_reason": reason,
                    "stocks": (stocks or _stocks_from_text(text, by_code, by_name))[:5],
                })
    if not out:
        return _CACHE["data"] or {"updated_at": "", "list": [], "error": "新闻接口暂时不可用，请稍后刷新"}

    data = {"updated_at": datetime.datetime.now().strftime("%H:%M:%S"), "list": out[:limit]}
    _CACHE.update(t=now, data=data, limit=limit)
    return data
