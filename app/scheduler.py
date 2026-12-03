"""每日定时任务。

- 08:00（工作日）：同步前一交易日日线 + 更新首板/一进二选股池（scan_pools），并刷新十字星首板。
- 15:01（工作日）：清空行情缓存（涨停梯队取收盘后的最终涨停池）+ 更新十字星首板。
- 周六/周日（及节假日）不更新，页面保持上一交易日（周五）的快照。

服务器在跑就会自动执行；可通过 /api/scheduler/status 查看，
/api/scheduler/run?job=pool|ladder_doji 手动补跑。
"""
import datetime
import os
import threading
import time

from . import market, strategy, tushare_source, engine, tencent

SCHEDULE = {"pool": "08:00", "ladder_doji": "15:01", "settle": "15:05", "tencent": "15:10", "minute": "15:20"}

_BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOG_PATH = os.path.join(_BASE, "data", "scheduler.log")

STATE = {"last": {}, "running": {}, "errors": {}}
_LOCK = threading.Lock()
_STARTED = False
_STOP = threading.Event()


def _log(msg):
    line = "[%s] %s" % (datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"), msg)
    print(line, flush=True)
    try:
        os.makedirs(os.path.dirname(LOG_PATH), exist_ok=True)
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass


def run_pool():
    if not engine.is_on():
        _log("跳过（自动模式已关闭）")
        return
    """20:00：同步日线 → 重建首板/一进二池 → 刷新十字星。"""
    _log("开始：同步日线 + 更新首板选股池")
    tushare_source.sync(days=130)
    # sync 若被别处占用会立即返回，这里等它真正结束
    for _ in range(900):
        if not tushare_source.STATUS.get("running"):
            break
        time.sleep(1)
    err = tushare_source.STATUS.get("error")
    if err:
        raise RuntimeError("日线同步失败：%s" % err)

    res = strategy.scan_pools()
    fixed = market.backfill_ladder_seal(res.get("date"))
    _log("完成：首板池 %s 只 / 一进二 %s 只，涨停梯队已重建（日期 %s），首封补秒 %s 条"
         % (res.get("first_board"), res.get("yijiner"), res.get("date"), fixed))

    try:
        d = strategy.scan_doji()
        _log("完成：十字星首板（随日线同步刷新）%s 只" % d.get("count"))
    except Exception as e:
        _log("十字星首板刷新失败：%s" % e)


def run_ladder_doji():
    """15:01：清空行情缓存（涨停梯队取收盘最终数据）+ 更新十字星首板。"""
    _log("开始：刷新涨停梯队缓存 + 更新十字星首板")
    market.clear_ladder_cache()
    market.fetch_ladder(force=True)
    d = strategy.scan_doji()
    _log("完成：涨停梯队缓存已清空；十字星首板 %s 只" % d.get("count"))


def _is_trading_day(day=None):
    """周一~周五视为交易日；周末不更新，保持上周五的数据。"""
    d = day or datetime.date.today()
    return d.weekday() < 5


def _run_job(name):
    if not _is_trading_day():
        _log("跳过 %s：今天不是交易日（周末），保持上一交易日数据" % name)
        return
    with _LOCK:
        if STATE["running"].get(name):
            return
        STATE["running"][name] = True
    try:
        {"pool": run_pool, "ladder_doji": run_ladder_doji, "tencent": run_tencent,
         "minute": run_minute, "settle": run_settle}.get(name, run_ladder_doji)()
        with _LOCK:
            STATE["last"][name] = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            STATE["errors"].pop(name, None)
    except Exception as e:
        _log("定时任务失败：%s：%s" % (name, e))
        with _LOCK:
            STATE["errors"][name] = str(e)
    finally:
        with _LOCK:
            STATE["running"][name] = False



def run_tencent(days=10):
    """15:10：用腾讯行情补最近日线（完全不依赖 StockDB）。"""
    from . import db
    codes = [r["code"] for r in db.rows("SELECT code FROM stocks ORDER BY code")]
    mx = (db.one("SELECT MAX(trade_date) d FROM bt_daily") or {}).get("d") or "2019-01-01"
    n, err = 0, 0
    for i, code in enumerate(codes, 1):
        try:
            bars = tencent.daily(code, "1d", "none", count=max(30, days + 10))
        except Exception:
            bars = []
        if not bars:
            err += 1
        cutoff = (datetime.date.today() - datetime.timedelta(days=max(10, days * 2))).strftime("%Y-%m-%d")
        for b in bars:
            if b["date"] >= cutoff:
                db.run("INSERT OR REPLACE INTO bt_daily(code,trade_date,open,high,low,close,volume)"
                       " VALUES(?,?,?,?,?,?,?)",
                       (code, b["date"], b["open"], b["high"], b["low"], b["close"],
                        round(float(b.get("volume") or 0) * 100, 0)))
                n += 1
        if i % 500 == 0:
            _log("腾讯日线进度 %d/%d，新增 %d" % (i, len(codes), n))
    _log("腾讯日线完成：新增 %d 条，失败 %d 只" % (n, err))
    return n


def run_minute(days=1):
    """15:20：用腾讯补当日 1 分钟线（限速 + 失败重试），供竞价占比等指标使用。"""
    from . import db
    codes = [r["code"] for r in db.rows("SELECT code FROM stocks ORDER BY code")]
    n, t0 = 0, datetime.datetime.now()
    conn = db.connect()
    for i, code in enumerate(codes, 1):
        full = tencent._full(code)
        bars = []
        for attempt in range(3):
            try:
                bars = tencent.minute(code, "1m", 320)
            except Exception:
                bars = []
            if bars:
                break
            time.sleep(1.0 + attempt)
        for b in bars:
            tt = str(b.get("date") or "")[:16]
            if not tt:
                continue
            try:
                conn.execute("INSERT OR REPLACE INTO bt_min(code,time,open,high,low,close,volume)"
                             " VALUES(?,?,?,?,?,?,?)",
                             (full, tt, b["open"], b["high"], b["low"], b["close"],
                              round(float(b.get("volume") or 0) * 100, 0)))
                n += 1
            except Exception:
                pass
        if i % 200 == 0:
            conn.commit()
            _log("分钟线进度 %d/%d，写入 %d" % (i, len(codes), n))
        time.sleep(0.3)
    conn.commit()
    conn.close()
    _log("分钟线完成：写入 %d 行，用时 %.0f 秒" % (n, (datetime.datetime.now() - t0).total_seconds()))
    return n


def run_settle():
    """15:05：收盘结算——按成交流水重建持仓盈亏曲线。"""
    from . import simtrade
    n = simtrade.rebuild_equity()
    _log("收盘结算完成：净值 %d 天" % n)
    return n

def _worker():
    last = {}
    while not _STOP.is_set():
        now = datetime.datetime.now()
        hm = now.strftime("%H:%M")
        today = now.date()
        for name, at in SCHEDULE.items():
            if hm != at or last.get(name) == today:
                continue
            last[name] = today
            _log("定时任务触发：%s（%s）" % (name, at))
            _run_job(name)
        time.sleep(20)


def start():
    global _STARTED
    if _STARTED:
        return
    _STARTED = True
    threading.Thread(target=_worker, daemon=True).start()
    _log("调度器已启动：20:00 首板选股池；15:01 涨停梯队 + 十字星首板")


def status():
    return {
        "started": _STARTED,
        "schedule": dict(SCHEDULE),
        "last": dict(STATE["last"]),
        "running": dict(STATE["running"]),
        "errors": dict(STATE["errors"]),
        "log": LOG_PATH,
    }


def run_now(name):
    if name not in SCHEDULE:
        return {"ok": False, "error": "unknown job"}
    with _LOCK:
        if STATE["running"].get(name):
            return {"ok": False, "error": "job already running"}
    threading.Thread(target=_run_job, args=(name,), daemon=True).start()
    return {"ok": True, "job": name, "scheduled_at": SCHEDULE.get(name)}
