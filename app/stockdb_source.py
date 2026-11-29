"""StockDB 本地历史数据接入（日/1m/5m/15m/30m/60m/周/月）。

数据在 ../stockdb/data（LGDB），需要 stockdb 本地服务在 127.0.0.1:7899 运行。
SDK 来自 ../stockdb/pybao/stock_sdk.py。
"""
import datetime
import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STOCKDB_PYBAO = os.path.normpath(os.path.join(BASE, "..", "stockdb", "pybao"))

_client = None
PERIODS = {"1d": "1d", "1w": "1w", "1M": "1M",
           "1m": "1m", "5m": "5m", "15m": "15m", "30m": "30m", "60m": "60m"}
PREFIXES = ("6*", "0*", "3*", "8*", "4*")


def _get_client():
    global _client
    if _client is not None:
        return _client
    if STOCKDB_PYBAO not in sys.path:
        sys.path.insert(0, STOCKDB_PYBAO)
    from stock_sdk import StockDBClient
    _client = StockDBClient()
    return _client


def _fmt(v):
    s = str(v)
    if len(s) >= 14:
        return "%s-%s-%s %s:%s" % (s[:4], s[4:6], s[6:8], s[8:10], s[10:12])
    if len(s) >= 8:
        return "%s-%s-%s" % (s[:4], s[4:6], s[6:8])
    return s


def _from_stockdb(code, period="1d", limit=240, fq="qfq", start=None, end=None):
    """StockDB（LGDB 本地服务）取历史 K 线；失败返回 []。"""
    c = _get_client()
    code6 = str(code).split(".")[0]
    today = datetime.date.today()
    if end is None:
        end = today.strftime("%Y%m%d")
    if start is None:
        if period in ("1m", "5m", "15m", "30m", "60m"):
            start = (today - datetime.timedelta(days=30)).strftime("%Y%m%d")
        elif period in ("1w", "1M"):
            start = (today - datetime.timedelta(days=3650)).strftime("%Y%m%d")
        else:
            start = (today - datetime.timedelta(days=1825)).strftime("%Y%m%d")
    rows = c.get_data(code6, start=start, end=end,
                      frequency=PERIODS.get(period, "1d"),
                      limit=limit, desc=True, fq=fq)
    if not isinstance(rows, list):
        return []
    bars = []
    for r in rows:
        if not isinstance(r, dict):
            continue
        bars.append({
            "time": _fmt(r.get("date")),
            "open": r.get("open"), "high": r.get("high"),
            "low": r.get("low"), "close": r.get("close"),
            "volume": r.get("volume", 0), "amount": r.get("amount", 0),
            "turnover": r.get("turnover", 0),
            "pct_chg": r.get("pct_chg"),
            "pre_close": r.get("pre_close"),
        })
    bars.reverse()
    return bars


def all_stocks():
    """StockDB 全市场股票清单（含主板/创业板/科创板/北交所）。"""
    c = _get_client()
    today = datetime.date.today().strftime("%Y%m%d")
    out = {}
    for prefix in PREFIXES:
        try:
            rows = c.rd.vals("日k", prefix, today)
        except Exception:
            continue
        if not isinstance(rows, list):
            continue
        for r in rows:
            if not isinstance(r, dict):
                continue
            code = str(r.get("code") or "")
            if code:
                out[code] = {"code": code, "name": r.get("name") or ""}
    return sorted(out.values(), key=lambda x: x["code"])


def status():
    try:
        _get_client()
        return {"ok": True, "sdk": STOCKDB_PYBAO}
    except Exception as e:
        return {"ok": False, "error": str(e), "sdk": STOCKDB_PYBAO}


# ---------------------------------------------------------------- 多数据源路由
SOURCE_ORDER = tuple(os.environ.get("DATA_SOURCES", "local,sina,em").split(","))


def _norm_date(v):
    """'20261127' -> '2026-11-27'；已是带横线或空值原样返回。"""
    s = str(v or "")
    if len(s) >= 8 and s[:8].isdigit() and "-" not in s:
        return "%s-%s-%s" % (s[:4], s[4:6], s[6:8])
    return s


def fetch_kline(code, period="1d", limit=240, fq="qfq", start=None, end=None):
    """取历史 K 线：按 DATA_SOURCES（默认 stockdb,em,tdx）依次尝试，全部失败返回 []。

    环境变量 DATA_SOURCES 可改顺序，例如 DATA_SOURCES=em 只用东方财富。
    """
    from . import datasources
    for src in SOURCE_ORDER:
        src = src.strip()
        if not src:
            continue
        try:
            if src == "local":
                from . import localkline
                bars = localkline.bars(code, period, limit, _norm_date(start), _norm_date(end))
            elif src == "stockdb":
                bars = _from_stockdb(code, period, limit, fq, start, end)
            elif src == "em":
                bars = datasources.em_kline(code, period, start, end, fq, limit)
            elif src == "sina":
                bars = datasources.sina_kline(code, period, start, end, fq, limit)
            elif src == "tdx":
                bars = datasources.tdx_kline(code, period, start, end, fq, limit)
            elif src == "ths":
                bars = datasources.ths_kline(code, period, start, end, fq, limit)
            else:
                continue
        except Exception:
            continue
        if bars:
            return bars
    return []


def source_status():
    """各数据源可用性探测（给页面/接口看）。"""
    out = []
    try:
        from . import localkline
        cov = localkline.coverage()
        out.append({"name": "local", "ok": True,
                    "note": "日线 %s~%s / 分钟 %s~%s" % (cov["daily"]["a"], cov["daily"]["b"],
                                                     cov["minute"]["a"], cov["minute"]["b"])})
    except Exception as e:
        out.append({"name": "local", "ok": False, "note": str(e)[:60]})
    try:
        ok = bool(_from_stockdb("600519.SH", "1d", 1, "none", None, None))
        out.append({"name": "stockdb", "ok": ok,
                    "note": "手动同步源（项目运行不依赖它）" if ok else "未启动（手动同步时再开）"})
    except Exception as e:
        out.append({"name": "stockdb", "ok": False, "note": "未启动（手动同步时再开）"})
    try:
        from . import datasources
        b = datasources.em_kline("600519.SH", "1d", None, None, "none", 5)
        out.append({"name": "eastmoney", "ok": bool(b), "note": "日线全历史；1m 仅最近 1 天"})
    except Exception as e:
        out.append({"name": "eastmoney", "ok": False, "note": str(e)[:60]})
    try:
        from . import datasources
        b = datasources.sina_kline("600519.SH", "1d", limit=5)
        out.append({"name": "sina", "ok": bool(b), "note": "日线≈4年；5/15/30/60 分钟仅近期"})
    except Exception as e:
        out.append({"name": "sina", "ok": False, "note": str(e)[:60]})
    try:
        from . import datasources
        ok, note = datasources.ths_probe()
        out.append({"name": "ths", "ok": ok, "note": note})
    except Exception as e:
        out.append({"name": "ths", "ok": False, "note": str(e)[:60]})
    try:
        import pytdx  # noqa: F401
        out.append({"name": "tdx", "ok": True, "note": "pytdx 已安装"})
    except Exception:
        out.append({"name": "tdx", "ok": False, "note": "未安装 pytdx（pip install pytdx）"})
    return out
