# 04 · API 参考

## 1. 通用约定

| 项 | 约定 |
|---|---|
| Base URL | `http://127.0.0.1:8008` |
| 前缀 | 业务接口统一 `/api/*`；静态资源 `/static/*`；根路径返回 SPA 壳 |
| 编码 | JSON（UTF-8）；CSV 导出为 `text/csv`（带 `Content-Disposition`） |
| 鉴权 | **无**（无 token、无 cookie、无登录） |
| CORS | `allow_origins=["*"]`，方法/头部全放开（[main.py](../app/main.py#L43)） |
| 分页 | 多数接口用 `limit` 截断，无 offset/总数分页；`limit<=0` 表示不限（部分接口上限 2000） |
| 错误 | 业务异常统一 `HTTPException(404, "股票不存在")`；其余异常直接 500（FastAPI 默认） |
| 时间格式 | 日期 `YYYYMMDD`（业务）或 `YYYY-MM-DD`（部分表/页面）；时间 `HH:MM` 或 `HH:MM:SS` |
| 涨跌幅 | 接口里多为**百分数**（`9.8` = 9.8%）；但 `pool.gain`、`ladder.gain` 是**小数**（`0.098`），前端乘 100 显示 |

## 2. 端点总表（44 个）

| # | 方法 | 路径 | 作用 | 前端调用 |
|---|---|---|---|---|
| 1 | GET | `/api/scheduler/status` | 调度器状态 | — |
| 2 | POST | `/api/scheduler/run?job=pool\|ladder_doji` | 立即执行一次任务 | — |
| 3 | GET | `/api/overview` | 页头概览（交易日/市场状态/计数） | ✅ 启动时 |
| 4 | GET | `/api/pool/first-board?date&limit` | 池1（首板候选） | ✅ |
| 5 | GET | `/api/pool/yijiner?date` | 池2（一进二候选） | ✅ |
| 6 | GET | `/api/rank/live?limit` | 盘中实时排行 + 模拟买点 | ✅ 每 10s |
| 7 | GET | `/api/ladder?date` | 涨停梯队（实时优先，库兜底） | ✅ |
| 8 | POST | `/api/ladder/refresh` | 清缓存并后台刷新梯队 | ✅ |
| 9 | GET | `/api/news?limit&force` | 财经快讯 | ✅ |
| 10 | GET | `/api/doji/pending` | 十字星待启动池 | ✅ |
| 11 | GET | `/api/doji/scan` | 十字星已验证池 | ✅ |
| 12 | GET | `/api/positions` | 持仓（**演示数据，覆盖写库**） | ✅ |
| 13 | GET | `/api/trades` | 历史成交 | ✅ |
| 14 | GET | `/api/equity` | 净值曲线 | ✅ |
| 15 | GET | `/api/strategies` | 策略卡片列表 | ✅ |
| 16 | POST | `/api/strategies` | 新增策略 | ✅ |
| 17 | PUT | `/api/strategies/{sid}` | 修改策略 | ✅ |
| 18 | DELETE | `/api/strategies/{sid}` | 删除策略 | ✅ |
| 19 | GET | `/api/mytrades?limit&code&date` | 我的操作列表 + 统计 | ✅ |
| 20 | POST | `/api/mytrades` | 新增一笔操作 | ✅ |
| 21 | DELETE | `/api/mytrades/{tid}` | 删除一笔并重算盈亏 | ✅ |
| 22 | GET | `/api/mytrades/curve?capital` | 已实现盈亏曲线 | ✅ |
| 23 | GET | `/api/mytrades/context?code&date` | 某股某日盘面特征 | ✅ |
| 24 | GET | `/api/mytrades/style` | 操作模式文本 | ✅ |
| 25 | POST | `/api/mytrades/style` | 保存操作模式 | ✅ |
| 26 | GET | `/api/datasources` | 各数据源连通性 | — |
| 27 | GET | `/api/backtest/window` | 可回测区间与日线缓存状态 | ✅ |
| 28 | POST | `/api/backtest/run` | 启动回测（后台线程） | ✅ |
| 29 | GET | `/api/backtest/status` | 回测进度 | ✅ 轮询 |
| 30 | GET | `/api/backtest/result` | 回测结果（内存优先，其次文件） | ✅ |
| 31 | GET | `/api/stocks?q&limit&pool` | 股票列表（可合并 StockDB 清单） | — |
| 32 | GET | `/api/stock/{code}` | 个股资料 | ✅ |
| 33 | GET | `/api/kline?code&period&limit` | K 线（多源路由 → 本地兜底） | ✅ |
| 34 | GET | `/api/ticks?code&date` | 分笔 | ✅ |
| 35 | GET | `/api/export/kline?code&period` | 导出 K 线 CSV | ✅ 链接 |
| 36 | POST | `/api/import/kline` | 导入 K 线 CSV | ✅ |
| 37 | GET | `/api/export/stocks` | 导出股票表 CSV | — |
| 38 | POST | `/api/refresh` | 「刷新」按钮 | ✅ |
| 39 | GET | `/api/review/overview?date` | 复盘总览聚合 | ✅ |
| 40 | POST | `/api/review/note` | 保存复盘笔记 | ✅ |
| 41 | GET | `/` | 返回 `static/index.html`（no-cache） | 浏览器 |
| 42 | POST | `/api/strategy/scan` | 重建池1/池2/梯队（「重新扫描」） | ✅ |
| 43 | POST | `/api/data/sync` | 从本地 StockDB 后台同步（「同步数据」） | ✅ |
| 44 | GET | `/api/data/sync/status` | 同步进度 | ✅ 轮询 |

## 3. 关键端点详解

### 3.1 `GET /api/overview`

```json
{
  "trade_date": "20261127",
  "built_at": "2026-11-27 20:12:31",
  "market_status": "已收盘",
  "index": { "name": "上证指数", "value": 3350.12, "pct": 0.42 },
  "counts": { "stocks": 3194, "first_board": 62, "yijiner": 28, "ladder": 74, "positions": 1 }
}
```

- `market_status` 由本地时间推导：周末「休市」；`930–1130`/`1300–1500`「交易中」；`<930`「盘前」；其余「已收盘」。
- **`index` 是写死的**（3350.12 / +0.42%），不随行情变化。
- `counts` 全部来自 SQL 计数（`pool` 按 `trade_date` 过滤，日期取 `meta.trade_date`）。

### 3.2 `GET /api/pool/first-board`

参数：`date`（缺省 = `_prev_pool_date()`，即「上一份盘后池」）、`limit`（0 = 全部，上限 2000）。

返回：`{ "total": 62, "list": [...] }`，`list` 每项：

| 字段 | 含义 |
|---|---|
| `rank, code, name, sector, price, pct` | 基础信息（`pct` 会被新浪实时价覆盖） |
| `turnover` | 换手 % |
| `pullback, box30, box60` | 回撤 / 30 日振幅 / 60 日振幅（小数） |
| `trigger` | `①` / `②` / `①+②` |
| `open_pct` | 今日开盘涨幅（新浪；拿不到为 `null`） |
| `seal_time` | 若已涨停，首封时间（尽量补到秒） |
| `open_times` | 开板次数（来自实时涨停池） |
| `auc_ratio` | 9:25 竞价量 / 昨日成交量（小数，仅 9:25–9:35 或历史缓存可得） |
| `both` | 是否同时满足 ①② |

排序：①+② 优先 → 含① → 含② → 涨幅降序。

### 3.3 `GET /api/pool/yijiner`

参数：`date`（缺省同上）。返回**裸数组**（不是 `{list}`）。

字段：`rank, code, name, sector, price, pct, turnover, seal_time, open_times, vol_ratio, trigger, board_count(=1), both, fund(=null), open_pct, auc_ratio`。

排序：首封时间升序 → 同时满足①② 优先 → 代码升序；`rank` 重排。

### 3.4 `GET /api/rank/live`

参数：`limit`（0 = 全部，上限 1000）。

返回 = `strategy.rank_buy()` 的结果 + 覆盖字段：

```json
{
  "list": [{
    "rank": 1, "code": "603608.SH", "name": "天创股份", "sector": "...",
    "pct": 9.98, "open_pct": 3.21, "eff_pct": 10.48, "seal_time": "09:41:03",
    "open_times": 0, "pool": "yijiner", "pool_label": "一进二",
    "is_limit": true, "fund": 1.23, "amount": 4.5, "is_leader": false,
    "auc_ratio": 0.18, "is_buy": false
  }],
  "target": { "code": "...", "name": "...", "open_pct": 3.2, "pct": 9.98,
              "seal_time": "09:41:03", "eff_pct": 10.48, "pool_label": "首板" },
  "updated_at": "14:32:05", "total": 71, "first": 40, "second": 31,
  "broken": 6, "source": "strategy"
}
```

行为要点：

1. 池来自 `_prev_pool_date()`；一进二的**标签**只在「池日期 < 今天(now-7h)」时显示为“一进二”，否则按“首板”处理（`yj_label`）。
2. 一进二候选若 `auc_ratio` 不在 `[0.10, 0.25]`，**直接从排行中剔除**（`backtest.YJ_RATIO_MIN/MAX`）。
3. 排序：已涨停（有 `seal_time`）优先 → 首封时间 → `eff_pct` 降序 → 代码。
4. `target`（模拟买点）= 已涨停、开盘涨幅 <9.8%（或开盘时间晚于 9:30）的候选中，首封最早的一只；对应行 `is_buy=true`。
5. 展示用的 `pct/open_pct` 来自新浪批量报价（只对展示出来的前 `limit` 只请求）。

### 3.5 `GET /api/review/overview`

返回结构（[review.build_review](../app/review.py#L43)）：

| 字段 | 说明 |
|---|---|
| `date` | 复盘日期（`meta.trade_date` 或参数） |
| `gate` | `score,label,position_limit,allow,allow_desc,note,limit_up,limit_down,broken,height,first_board,two_plus` |
| `emotion` | `score,label,desc,indexes,amount(亿),amount_sh,amount_sz,up,down,flat,updated_at,source,market_date` |
| `temperature` | `limit_up,limit_down,broken,height,promotion(%),premium(%),red_rate(%),big_loss(%)` |
| `ladder` | 按 `board_count` 分组的 `[{board_count, stocks[]}]` |
| `themes` | 前 12 个板块 `[{sector,count,stocks[名称],leader}]` |
| `dragon` | 龙虎榜 `[{code,name,sector,pct,amount,net,reason}]`（净买入单位：亿） |
| `dragon_date` | 龙虎榜实际日期 |
| `note` | 当日笔记 |
| `trade` | `positions,total_pv,total_pnl,pnl_pct,win_rate` |

分数公式：`score = clamp(50 + (红盘率-0.5)*80 + 平均指数涨幅*2 + 最高板*1.5, 0, 100)`；分档与仓位建议见 [05-策略与选股](05-strategy.md#7-情绪周期与今日闸门)。

### 3.6 回测四件套

| 接口 | 说明 |
|---|---|
| `GET /api/backtest/window` | `{min,max,daily_ready,daily_rows}`；`min/max` 取 `bt_min` 首末日期，空则回退 `2026-10-30 ~ 2026-11-27`；`daily_ready` = `bt_daily` 去重代码 ≥3000 |
| `POST /api/backtest/run` | body `{capital,start,end,mode}`；`mode ∈ both/first/yijiner/risk/yj_ratio`，非法值回落 `both`；已在运行返回 `{ok:false,error:"回测正在运行"}` |
| `GET /api/backtest/status` | `{running,progress,msg,error,has_result}` |
| `GET /api/backtest/result` | 内存 `STATUS.result` 优先，其次读 `data/backtest.json`；都没有返回 `{ok:false,error:"还没有回测结果"}` |

结果字段字典见 [06-回测系统](06-backtest.md#5-结果结构)。

### 3.7 `GET /api/kline`

参数：`code`（必填）、`period`（`1d/1w/1M/1m/5m/15m/30m`，`60m` 仅个股资料页声明）、`limit`（默认 240）。

取数顺序（[main.kline](../app/main.py#L629)）：

```
stockdb_source.fetch_kline(code, period, limit)
  ├─ 按 DATA_SOURCES 依次尝试：local → sina → em（默认）
  └─ 有结果直接返回
若为空：
  校验股票存在（不存在 404）
  main._kline():
    ├─ 1d     → klines 表（period='1d'）
    ├─ 1w/1M  → klines 日线重采样（W-FRI / ME）
    ├─ 1m~30m → **合成数据** _gen_minute()（用 stocks.price 生成，crc32 定种子）
    └─ 其他   → []
```

返回 `{code, period, bars:[{time,open,high,low,close,volume,amount,turnover,pct_chg,pre_close}]}`。

> `60m` 在 `main._kline` 中没有分支，若数据源也不可用则返回空数组。

### 3.8 `GET /api/positions`

```json
{
  "summary": { "total_asset", "total_mv", "position_pct", "total_pnl",
               "total_pnl_pct", "total_fee", "fee_rate": 0.00008, "cash": 0 },
  "list": [{ "code","name","sector","volume","available","cost","price",
             "market_value","fee","pnl","pnl_pct","weight","sell_decision",
             "turnover","available_pct" }]
}
```

手续费按 `市值 × 0.00008` 估算（卖出侧近似），`sell_decision` 字段恒为空字符串（卖出信号接口未接）。

### 3.9 `GET /api/mytrades/context`

参数：`code`、`date`（缺省 = `bt_daily` 最大日期）。返回：

`ok, code, name, sector, market_rank, market_count, date, close, pct, amount_yi, vol_ratio, auction_hand, seal_time, limit_up, strength, sector_flow, sector_rank, sector_count, leader_code, leader_name`。

其中“强度”为打分：涨幅 ≥9% +3 / ≥5% +2 / ≥2% +1 / ≤-5% -2；量比 ≥2 +2 / ≥1.2 +1；有封板时间 +2。≥5「强」、≥2「中」、否则「弱」。

### 3.10 导入 / 导出

| 接口 | 说明 |
|---|---|
| `GET /api/export/kline?code&period` | CSV 列：`time,open,high,low,close,volume,amount,turnover`；文件名 `{code}_{period}.csv` |
| `POST /api/import/kline` | body `{code,period,csv}`；逐行解析，`time`/`date` 任一列可作时间；`INSERT OR REPLACE`；返回 `{ok,inserted,skipped}` |
| `GET /api/export/stocks` | `stocks` 全表 CSV（前端未使用） |

## 4. 前后端调用差异（重要）

### 4.1 前端调用、后端已对齐（2026-11-29）

| 前端位置 | 请求 | 后端 | 行为 |
|---|---|---|---|
| 顶栏「同步数据」 | `POST /api/data/sync` | ✅ 新增 | 后台线程执行 `scripts/sync_stockdb.py`（约 30 秒）；StockDB 未启动时返回 503 并提示启动命令 |
| 同上（轮询） | `GET /api/data/sync/status` | ✅ 新增 | `{running,progress,message,error,started_at,finished_at}` |
| 首板池「重新扫描」 | `POST /api/strategy/scan` | ✅ 新增 | `scan_pools()` + `backfill_ladder_seal()`，约 7 秒，带并发锁；保留已回填的真实首封 |

### 4.2 后端提供、前端未使用

| 接口 | 说明 |
|---|---|
| `GET /api/scheduler/status`、`POST /api/scheduler/run` | 无 UI，只能 curl 调用 |
| `GET /api/datasources` | 数据源体检页未做 |
| `GET /api/stocks` | 通用股票列表（含 `pool=1` 模式）未被页面使用 |
| `GET /api/export/stocks` | 无导出按钮 |

### 4.3 语义不一致

| 现象 | 说明 |
|---|---|
| 「刷新」按钮 | `POST /api/refresh` 调 `seed.seed()`，但 `stocks` 非空时直接返回，**实际只刷新页面缓存**，文案“已刷新”有误导 |
| 排行页「刷新」/一进二页「刷新」 | 都调 `POST /api/ladder/refresh`（只刷涨停缓存），并不会重算池 |
| `rank/live` 排序 vs 展示涨幅 | 排序用库内 `stocks.pct`，展示用新浪实时 `pct`，两者可能不一致 |

## 5. 安全与健壮性

- **无鉴权 + CORS 全开**：仅应绑定 `127.0.0.1`（`run.sh` 默认如此）；若改成 `0.0.0.0`，局域网任何人可读写策略、删除交易记录、触发回测。
- **写接口无校验**：`/api/mytrades`、`/api/strategies` 直接信任 body；`shares` 为 0 时 `recalc` 会跳过该笔。
- **并发**：回测与定时任务都在 daemon 线程中跑，`backtest.run` 有 `_LOCK` 防重入；`scheduler._run_job` 有 `STATE["running"]` 防重入；`/api/strategy/scan` 与 `/api/data/sync` 各有线程锁；`market` 缓存无锁。
- **超时**：外部 HTTP 均设 3–8s 超时，同步 Tushare 限频会 sleep 65s（阻塞该线程，不影响请求线程）。
