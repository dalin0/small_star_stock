"""种子数据：让面板第一次启动就有完整可看的样例。"""
import datetime
import math
import random
import zlib

from . import db

TRADE_DATE = "2026-11-26"

DOJI_CODES = {"600123.SH", "000789.SZ", "002233.SZ", "600987.SH", "000619.SZ", "002641.SZ"}
DOJI_PENDING_CODES = {"600188.SH", "000401.SZ", "002302.SZ", "600585.SH", "000877.SZ"}

# (code, name, sector, prev_close, pct, turnover, pe, pb, market_cap亿, float_cap亿, is_st)
STOCKS = [
    # ---- 今日首板（一进二池）----
    ("600280.SH", "中央商场", "商业百货", 2.56, 10.16, 5.79, 0, 0, 31.8, 31.8, 0),
    ("002038.SZ", "双鹭药业", "医药生物", 4.45, 10.11, 6.86, 28.5, 2.1, 82.0, 78.0, 0),
    ("000908.SZ", "石药景峰", "医药生物", 4.37, 10.07, 1.26, 0, 3.2, 46.0, 44.0, 0),
    ("002820.SZ", "桂发祥", "食品饮料", 11.00, 10.06, 6.74, 35.0, 2.8, 29.0, 27.0, 0),
    ("002144.SZ", "宏达高科", "纺织服饰", 9.00, 10.06, 8.27, 42.0, 1.9, 21.0, 20.0, 0),
    ("002145.SZ", "钛能化学", "基础化工", 4.50, 10.06, 1.23, 18.0, 1.5, 96.0, 92.0, 0),
    ("000756.SZ", "新华制药", "医药生物", 7.00, 10.05, 6.85, 22.0, 2.3, 58.0, 55.0, 0),
    ("603122.SH", "合富中国", "医药生物", 8.00, 10.03, 12.91, 55.0, 4.1, 33.0, 31.0, 0),
    ("002275.SZ", "桂林三金", "医药生物", 12.00, 10.03, 8.75, 26.0, 2.6, 71.0, 68.0, 0),
    ("601086.SH", "国芳集团", "商业百货", 5.00, 10.03, 7.25, 30.0, 1.8, 25.0, 24.0, 0),
    ("002864.SZ", "盘龙药业", "医药生物", 20.00, 10.03, 5.76, 38.0, 3.0, 41.0, 39.0, 0),
    ("002861.SZ", "瀛通通讯", "电子", 10.00, 10.03, 10.24, 48.0, 2.4, 26.0, 25.0, 0),
    ("600223.SH", "福瑞达", "医药生物", 9.00, 10.02, 2.74, 24.0, 2.2, 88.0, 85.0, 0),
    ("000593.SZ", "德龙汇能", "公用事业", 8.00, 10.02, 1.67, 16.0, 1.6, 42.0, 40.0, 0),
    ("002728.SZ", "特一药业", "医药生物", 6.00, 10.01, 2.78, 20.0, 2.0, 35.0, 33.0, 0),
    ("600088.SH", "中视传媒", "传媒", 15.00, 10.01, 4.72, 0, 3.5, 52.0, 50.0, 0),
    ("002900.SZ", "哈三联", "医药生物", 7.50, 10.00, 4.26, 18.0, 1.7, 27.0, 26.0, 0),
    ("603708.SH", "家家悦", "商业百货", 12.00, 10.00, 1.33, 32.0, 2.5, 74.0, 72.0, 0),
    ("603887.SH", "城地香江", "建筑装饰", 6.00, 9.99, 10.77, 0, 2.9, 38.0, 36.0, 0),
    ("603069.SH", "海汽集团", "交通运输", 18.00, 9.98, 1.00, 40.0, 4.2, 57.0, 54.0, 0),
    ("600829.SH", "人民同泰", "医药生物", 7.00, 9.96, 8.07, 21.0, 1.9, 40.0, 38.0, 0),
    ("600229.SH", "城市传媒", "传媒", 8.00, 9.96, 6.73, 25.0, 2.0, 33.0, 32.0, 0),
    ("002197.SZ", "证通电子", "计算机", 9.00, 9.95, 7.63, 0, 3.1, 48.0, 45.0, 0),
    ("605136.SH", "丽人丽妆", "商贸零售", 12.00, 9.94, 2.17, 36.0, 1.8, 31.0, 30.0, 0),
    ("002069.SZ", "獐子岛", "农林牧渔", 3.00, 9.94, 5.90, 0, 2.6, 22.0, 21.0, 0),
    ("002480.SZ", "新筑股份", "机械设备", 7.00, 9.94, 1.41, 0, 1.4, 44.0, 42.0, 0),
    ("000702.SZ", "正虹科技", "农林牧渔", 6.00, 9.91, 3.71, 0, 3.8, 19.0, 18.0, 0),
    ("600227.SH", "赤天化", "基础化工", 3.00, 9.86, 21.40, 0, 2.7, 36.0, 34.0, 0),
    # ---- 未涨停（首板池）----
    ("600600.SH", "青岛啤酒", "食品饮料", 65.00, 3.59, 1.20, 22.0, 3.2, 820.0, 780.0, 0),
    ("603899.SH", "晨光股份", "轻工制造", 35.00, 3.07, 2.10, 26.0, 3.6, 310.0, 300.0, 0),
    ("600838.SH", "上海九百", "商业百货", 8.00, 3.06, 4.50, 40.0, 2.1, 32.0, 31.0, 0),
    ("603848.SH", "好太太", "轻工制造", 12.00, 3.04, 3.20, 28.0, 2.4, 48.0, 46.0, 0),
    ("600057.SH", "厦门象屿", "交通运输", 7.00, 2.95, 1.80, 12.0, 1.2, 160.0, 155.0, 0),
    ("000715.SZ", "中兴商业", "商业百货", 7.00, 3.69, 5.10, 35.0, 1.6, 18.0, 17.0, 0),
    ("600196.SH", "复星医药", "医药生物", 26.00, 3.64, 2.00, 20.0, 2.0, 690.0, 650.0, 0),
    ("002603.SZ", "以岭药业", "医药生物", 18.00, 4.41, 2.60, 24.0, 2.8, 300.0, 290.0, 0),
    ("002737.SZ", "葵花药业", "医药生物", 20.00, 8.11, 3.40, 19.0, 2.2, 120.0, 115.0, 0),
    ("002607.SZ", "中公教育", "社会服务", 3.00, 6.99, 8.20, 0, 4.5, 180.0, 175.0, 0),
    ("000711.SZ", "京蓝科技", "环保", 2.00, 6.60, 9.10, 0, 5.2, 26.0, 25.0, 0),
    ("600865.SH", "百大集团", "商业百货", 9.00, 6.48, 6.30, 30.0, 1.7, 22.0, 21.0, 0),
    ("000566.SZ", "海南海药", "医药生物", 5.00, 6.40, 7.70, 0, 2.9, 38.0, 36.0, 0),
    ("600691.SH", "潞化科技", "基础化工", 3.00, 5.71, 4.20, 0, 1.8, 42.0, 40.0, 0),
    ("600488.SH", "津药药业", "医药生物", 4.00, 5.70, 5.50, 28.0, 1.5, 30.0, 29.0, 0),
    ("002154.SZ", "报喜鸟", "纺织服饰", 4.00, 5.70, 4.80, 16.0, 1.4, 55.0, 53.0, 0),
    # ---- 十字星首板样例：连续跌 2/3 天 → 红色十字星 → 首板 ----
    ("600123.SH", "兰花科创", "煤炭", 12.00, 10.00, 4.20, 8.0, 1.2, 60.0, 58.0, 0),
    ("000789.SZ", "万年青", "建筑材料", 8.00, 10.00, 5.10, 12.0, 1.1, 45.0, 43.0, 0),
    ("002233.SZ", "塔牌集团", "建筑材料", 9.00, 10.00, 4.80, 10.0, 1.0, 38.0, 36.0, 0),
    ("600987.SH", "航民股份", "纺织服饰", 7.00, 10.00, 3.90, 9.0, 1.3, 30.0, 28.0, 0),
    ("000619.SZ", "海螺型材", "建筑材料", 6.00, 10.00, 6.20, 0, 1.5, 22.0, 21.0, 0),
    ("002641.SZ", "公元股份", "建筑材料", 5.50, 10.00, 5.50, 11.0, 1.2, 33.0, 31.0, 0),
    # ---- 十字星首板待启动样例：连跌 2/3 天 → 今天收红色十字星（首板还没出现）----
    ("600188.SH", "兖矿能源", "煤炭", 20.00, 0.20, 2.10, 9.0, 1.8, 120.0, 118.0, 0),
    ("000401.SZ", "冀东水泥", "建筑材料", 7.00, 0.30, 3.20, 15.0, 0.9, 60.0, 58.0, 0),
    ("002302.SZ", "西部建设", "建筑材料", 6.00, 0.20, 4.10, 0, 1.2, 40.0, 39.0, 0),
    ("600585.SH", "海螺水泥", "建筑材料", 25.00, 0.40, 1.80, 8.0, 1.1, 300.0, 290.0, 0),
    ("000877.SZ", "天山股份", "建筑材料", 5.50, 0.30, 2.90, 12.0, 1.0, 50.0, 48.0, 0),
    # ---- 一只 ST，用于展示字段 ----
    ("600421.SH", "*ST华嵘", "医药生物", 5.00, 2.00, 1.50, 0, 6.0, 20.0, 20.0, 1),
]


def _rng(seed):
    return random.Random(zlib.crc32(str(seed).encode("utf-8")))


def _trading_days(end, n):
    days = []
    d = datetime.date.fromisoformat(end)
    while len(days) < n:
        if d.weekday() < 5:
            days.append(d.isoformat())
        d -= datetime.timedelta(days=1)
    return list(reversed(days))


def _rand_seal(rng):
    if rng.random() < 0.75:
        t = datetime.datetime(2026, 11, 26, 9, 30) + datetime.timedelta(minutes=rng.randint(0, 119))
    else:
        t = datetime.datetime(2026, 11, 26, 13, 0) + datetime.timedelta(minutes=rng.randint(0, 117))
    return t.strftime("%H:%M")


def _gen_daily(code, price, pct, pattern="normal", board=0, n=120):
    """生成日线：pattern=box/pullback/normal；board=末尾连续涨停天数。"""
    rng = _rng(code)
    days = _trading_days(TRADE_DATE, n)
    tail = max(board, 1)
    m = n - tail
    last_prev = price / (1.1 ** board) if board > 0 else price / (1 + pct / 100.0)

    closes = []
    if pattern == "box":
        for i in range(m):
            closes.append(last_prev * (1 + 0.05 * math.sin(i * 0.7) + rng.gauss(0, 0.004)))
    elif pattern == "pullback":
        for i in range(m):
            frac = i / max(1, m - 1)
            closes.append(last_prev * (1.28 - 0.28 * frac) * (1 + rng.gauss(0, 0.004)))
    else:
        p = last_prev * (0.8 + rng.random() * 0.4)
        for _ in range(m):
            p *= (1 + rng.gauss(0.0004, 0.018))
            closes.append(max(0.3, p))
    k = last_prev / closes[-1] if closes[-1] else 1
    closes = [c * k for c in closes]

    out = []
    prev = closes[0]
    for i in range(m):
        c = closes[i]
        o = prev * (1 + rng.gauss(0, 0.006))
        h = max(o, c) * (1 + abs(rng.gauss(0, 0.007)))
        l = min(o, c) * (1 - abs(rng.gauss(0, 0.007)))
        v = 8000 + rng.random() * 60000
        out.append((code, "1d", days[i], round(o, 2), round(h, 2), round(l, 2),
                    round(c, 2), round(v, 0), round(v * 100 * c, 0), 0))
        prev = c

    if board > 0:
        for j in range(board):
            c = price if j == board - 1 else last_prev * (1.1 ** (j + 1))
            o = prev
            h = max(o, c) * 1.003
            l = min(o, c) * 0.997
            v = 8000 + rng.random() * 60000
            out.append((code, "1d", days[m + j], round(o, 2), round(h, 2), round(l, 2),
                        round(c, 2), round(v, 0), round(v * 100 * c, 0), 0))
            prev = c
    else:
        c = price
        o = prev * (1 + rng.gauss(0, 0.004))
        h = max(o, c) * (1 + abs(rng.gauss(0, 0.003)))
        l = min(o, c) * (1 - abs(rng.gauss(0, 0.003)))
        v = 8000 + rng.random() * 60000
        out.append((code, "1d", days[m], round(o, 2), round(h, 2), round(l, 2),
                    round(c, 2), round(v, 0), round(v * 100 * c, 0), 0))
    return out


def _gen_doji_daily(code, price, n=120, down=2):
    """连续跌 down 天 → 红色十字星 → 次日首板。"""
    rng = _rng(code)
    days = _trading_days(TRADE_DATE, n)
    doji_close = price / 1.1
    c2 = doji_close / 1.002
    m = n - 2
    base = []
    p = c2 * (0.8 + rng.random() * 0.4)
    for _ in range(m):
        p *= (1 + rng.gauss(0.0004, 0.018))
        base.append(max(0.3, p))
    k = c2 / base[-1]
    base = [c * k for c in base]
    for i in range(1, len(base)):
        if base[i] > base[i - 1] * 1.09:
            base[i] = base[i - 1] * 1.09
    for j in range(down + 1):
        base[-1 - j] = c2 / (0.97 ** j)
    # 反向平滑：避免连跌段前面出现 ≥9% 的跳涨（会被误判成涨停）
    for i in range(len(base) - 1, 0, -1):
        if base[i] > base[i - 1] * 1.09:
            base[i - 1] = base[i] / 1.09
    out = []
    prev = base[0]
    for i in range(m):
        c = base[i]
        o = prev * (1 + rng.gauss(0, 0.005))
        h = max(o, c) * (1 + abs(rng.gauss(0, 0.006)))
        l = min(o, c) * (1 - abs(rng.gauss(0, 0.006)))
        v = 8000 + rng.random() * 60000
        out.append((code, "1d", days[i], round(o, 2), round(h, 2), round(l, 2),
                    round(c, 2), round(v, 0), round(v * 100 * c, 0), 0))
        prev = c
    # 红色十字星
    o = c2 * 0.999
    c = doji_close
    h = c * 1.02
    l = o * 0.98
    v = 12000 + rng.random() * 50000
    out.append((code, "1d", days[m], round(o, 2), round(h, 2), round(l, 2),
                round(c, 2), round(v, 0), round(v * 100 * c, 0), 0))
    # 首板
    o = doji_close
    c = price
    v = 20000 + rng.random() * 80000
    out.append((code, "1d", days[m + 1], round(o, 2), round(c, 2), round(o, 2),
                round(c, 2), round(v, 0), round(v * 100 * c, 0), 0))
    return out


def _gen_doji_pending_daily(code, price, n=120, down=2):
    """连续跌 down 天 → 今天收红色十字星（首板还没出现）。"""
    rng = _rng(code)
    days = _trading_days(TRADE_DATE, n)
    doji_close = price
    c2 = doji_close / 1.002
    m = n - 1
    base = []
    p = c2 * (0.8 + rng.random() * 0.4)
    for _ in range(m):
        p *= (1 + rng.gauss(0.0004, 0.018))
        base.append(max(0.3, p))
    k = c2 / base[-1]
    base = [c * k for c in base]
    for j in range(down + 1):
        base[-1 - j] = c2 / (0.97 ** j)
    for i in range(len(base) - 1, 0, -1):
        if base[i] > base[i - 1] * 1.09:
            base[i - 1] = base[i] / 1.09
    out = []
    prev = base[0]
    for i in range(m):
        c = base[i]
        o = prev * (1 + rng.gauss(0, 0.005))
        h = max(o, c) * (1 + abs(rng.gauss(0, 0.006)))
        l = min(o, c) * (1 - abs(rng.gauss(0, 0.006)))
        v = 8000 + rng.random() * 60000
        out.append((code, "1d", days[i], round(o, 2), round(h, 2), round(l, 2),
                    round(c, 2), round(v, 0), round(v * 100 * c, 0), 0))
        prev = c
    # 最后一根：红色十字星
    o = c2 * 0.999
    c = doji_close
    h = c * 1.02
    l = o * 0.98
    v = 12000 + rng.random() * 50000
    out.append((code, "1d", days[m], round(o, 2), round(h, 2), round(l, 2),
                round(c, 2), round(v, 0), round(v * 100 * c, 0), 0))
    return out


def _gen_ticks(code, price):
    rng = _rng("tick-" + code)
    out = []
    t = datetime.datetime(2026, 11, 26, 9, 31)
    p = price * (0.985 + rng.random() * 0.02)
    for i in range(40):
        p = max(0.3, p * (1 + rng.gauss(0, 0.0015)))
        v = 100 + rng.random() * 900
        out.append((code, TRADE_DATE, t.strftime("%H:%M"), round(p, 2),
                    round(v, 0), round(v * 100 * p, 0)))
        t += datetime.timedelta(minutes=1)
    return out


def seed():
    if db.one("SELECT COUNT(*) AS n FROM stocks")["n"] > 0:
        return

    now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    stock_rows = []
    kline_rows = []
    tick_rows = []
    limit_codes = []

    limit_codes_all = [s[0] for s in STOCKS if s[4] >= 9.8
                       and round(s[3] * (1 + s[4] / 100.0), 2) >= 3.0]
    boards = [5, 4, 4, 3, 3, 3, 2, 2, 2, 2, 1, 1]
    board_plan = {c: (boards[i] if i < len(boards) else 1) for i, c in enumerate(limit_codes_all)}

    for idx, (code, name, sector, prev, pct, turnover, pe, pb, mcap, fcap, is_st) in enumerate(STOCKS):
        price = round(prev * (1 + pct / 100.0), 2)
        float_shares = (fcap * 1e8) / price if price else 0
        vol_shares = turnover / 100.0 * float_shares
        volume = vol_shares / 100.0
        amount = vol_shares * price
        market = "SH" if code.endswith(".SH") else "SZ"
        stock_rows.append((code, name, market, sector, is_st, price, prev, pct,
                           round(volume, 0), round(amount, 0), turnover, pe, pb,
                           mcap, fcap, now))
        if code in DOJI_CODES:
            kline_rows.extend(_gen_doji_daily(code, price, down=(2 if idx % 2 == 0 else 3)))
        elif code in DOJI_PENDING_CODES:
            kline_rows.extend(_gen_doji_pending_daily(code, price, down=(2 if idx % 2 == 0 else 3)))
        else:
            if pct >= 9.8:
                board = board_plan.get(code, 1)
                pattern = "box"
            else:
                board = 0
                pattern = "pullback" if idx % 2 == 0 else "box"
            kline_rows.extend(_gen_daily(code, price, pct, pattern, board))
        tick_rows.extend(_gen_ticks(code, price))
        if pct >= 9.8:
            limit_codes.append(code)

    db.executemany(
        "INSERT INTO stocks(code,name,market,sector,is_st,price,prev_close,pct,volume,amount,"
        "turnover,pe,pb,market_cap,float_cap,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        stock_rows)
    db.executemany(
        "INSERT OR REPLACE INTO klines(code,period,time,open,high,low,close,volume,amount,turnover) "
        "VALUES(?,?,?,?,?,?,?,?,?,?)", kline_rows)
    db.executemany(
        "INSERT OR REPLACE INTO ticks(code,trade_date,time,price,volume,amount) VALUES(?,?,?,?,?,?)",
        tick_rows)

    by_code = {s[0]: s for s in STOCKS}

    # ---- 首板池（池1）：未涨停 + ①② ----
    first = [s for s in STOCKS if s[4] < 9.8 and not s[10]]
    for i, s in enumerate(first):
        code, name, sector, prev, pct, turnover, pe, pb, mcap, fcap, is_st = s
        rng = _rng("fb-" + code)
        pullback = round(0.18 + rng.random() * 0.28, 3)
        box30 = round(0.08 + rng.random() * 0.10, 3)
        box60 = round(0.12 + rng.random() * 0.12, 3)
        trigger = "①" if rng.random() < 0.7 else "②"
        priority = round(55 + rng.random() * 30, 1)
        db.run("INSERT INTO pool(pool_type,trade_date,code,rank,gain,turnover,pullback,box30,"
               "box60,trigger,priority) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
               ("first_board", TRADE_DATE, code, i + 1, round(pct / 100.0, 4), turnover,
                pullback, box30, box60, trigger, priority))

    # ---- 一进二池（池2）：今日首板 ----
    limits = [s for s in STOCKS if s[4] >= 9.8]
    for i, s in enumerate(limits):
        code, name, sector, prev, pct, turnover, pe, pb, mcap, fcap, is_st = s
        rng = _rng("yj-" + code)
        seal = _rand_seal(rng)
        opens = rng.choice([0, 0, 0, 1, 2])
        vol_ratio = round(1.0 + rng.random() * 4.5, 2)
        db.run("INSERT INTO pool(pool_type,trade_date,code,rank,gain,turnover,seal_time,"
               "open_times,vol_ratio,trigger,priority) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
               ("yijiner", TRADE_DATE, code, i + 1, round(pct / 100.0, 4), turnover,
                seal, opens, vol_ratio, "①", 0))

    # ---- 持仓 ----
    pos = [("000593.SZ", 5000, 5000, 7.80), ("605136.SH", 2000, 2000, 11.00),
           ("002145.SZ", 8000, 8000, 4.20)]
    for code, vol, avail, cost in pos:
        db.run("INSERT OR REPLACE INTO positions(code,volume,available,cost,updated_at) "
               "VALUES(?,?,?,?,?)", (code, vol, avail, cost, now))

    # ---- 策略模板 ----
    buy1 = """# 打板买入（buy_pool1.py）
涨幅 >= 9.5% 触发（实际涨幅）
卖一~卖三合计 <= 可买最大手数 × 2
挂涨停价全仓买入
1 分钟不成交撤单，换下一只
一进二与首板一起按有效涨幅（一进二 +0.5%，同值优先）
已涨停（封死）不买"""
    sell1 = """# 打板卖出（sell_pool1.py）
T+1 可用持仓
一字板：封单 < 1000 万卖，否则持有（开板卖）
低开 <1%：9:32 前跌破 -1% 卖；9:32 <=1% 卖；9:35 <7% 卖，>=7% 等 9:39
高开 >=1%：9:35 <7% 卖，>=7% 等 9:39
9:39 未涨停卖；涨停后开板卖
卖出挂买三价，跌破挂单价撤单改挂买二，直到成交"""
    db.executemany(
        "INSERT INTO strategies(name,side,description,content,enabled,updated_at) VALUES(?,?,?,?,?,?)",
        [
            ("首板打板买入", "buy", "涨幅 9.5% 触发，卖盘空 ≤2 倍可买手数，挂涨停价", buy1, 1, now),
            ("一进二打板买入", "buy", "一进二 +0.5% 参与排序，同值优先", buy1, 1, now),
            ("次日卖出", "sell", "一字板/低开/高开/9:39/开板/追击", sell1, 1, now),
            ("保守卖出", "sell", "低开直接卖，不等 9:39", "低开 <1% 开盘卖\n涨停后开板卖\n卖出挂买三价", 0, now),
        ])

    # ---- 涨停梯队 ----
    ladder_plan = []
    counts = [5, 4, 4, 3, 3, 3, 2, 2, 2, 2, 2, 2] + [1] * (len(limits) - 12)
    for i, s in enumerate(limits):
        code = s[0]
        board = counts[i] if i < len(counts) else 1
        rng = _rng("ld-" + code)
        seal = _rand_seal(rng)
        ladder_plan.append((TRADE_DATE, code, s[1], board, s[2], seal,
                            rng.choice([0, 0, 1]), round(s[4] / 100.0, 4)))
    db.executemany(
        "INSERT INTO ladder(trade_date,code,name,board_count,sector,seal_time,open_times,gain) "
        "VALUES(?,?,?,?,?,?,?,?)", ladder_plan)

    db.run("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)", ("trade_date", TRADE_DATE))
    db.run("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)", ("built_at", now))
    db.run("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)", ("version", "1.0"))
