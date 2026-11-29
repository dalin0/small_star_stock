# 02 · 系统架构

## 1. 总体分层

```mermaid
flowchart TB
  subgraph 表现层["表现层 · static/"]
    HTML["index.html<br/>SPA 壳"]
    JS["app.js<br/>12 个页面 / 6 类图表"]
    CSS["app.css"]
  end

  subgraph 接口层["接口层 · app/main.py"]
    API["44 个 REST 端点<br/>JSON / CSV / FileResponse"]
    LIFE["lifespan<br/>init_db → backtest.init → seed → scheduler"]
  end

  subgraph 业务层["业务层"]
    ST["strategy.py<br/>选池 / 排序 / 卖出 / 十字星"]
    RV["review.py<br/>情绪闸门 / 题材 / 龙虎榜兜底"]
    BT["backtest.py<br/>选池 + 分钟撮合"]
    MT["mytrade.py<br/>留痕 / FIFO 盈亏 / 曲线"]
    AU["auction.py<br/>9:25 竞价占比"]
    NW["news.py<br/>快讯 + 个股关联"]
    SCH["scheduler.py<br/>08:00 / 15:01"]
  end

  subgraph 接入层["数据接入层"]
    MK["market.py<br/>东财实时 + 新浪报价"]
    TS["tushare_source.py<br/>日线同步"]
    SDB["stockdb_source.py<br/>多源路由"]
    DS["datasources.py<br/>东财 / 新浪 / 通达信 / 同花顺"]
    LK["localkline.py<br/>只读 bt_daily / bt_min"]
  end

  subgraph 存储层["存储"]
    DB[("SQLite<br/>data/small_star.db")]
    JSON["data/backtest.json<br/>data/stock_basic.json"]
  end

  外部["外部 HTTP<br/>东财 / 新浪 / Tushare / StockDB"]

  HTML --> JS
  JS -->|"fetch JSON"| API
  API --> 业务层
  API --> 接入层
  API --> 图文服务["/ 与 /static/*"]
  业务层 --> DB
  接入层 --> DB
  接入层 --> 外部
  接入层 --> JSON
  SCH --> TS
  SCH --> ST
  SCH --> MK
```

**架构要点**

- **无 ORM、无 DTO 层**：路由函数直接用 `db.rows/one/run` 拼 SQL，再把 `dict` 拼成响应；表结构与接口返回字段是硬耦合的。
- **无前端构建**：`app.js` 用全局 `pages` 对象 + 模板字符串，`innerHTML` 整体替换视图。
- **业务模块之间基本无依赖**，只有单向调用：`main → strategy/review/backtest/mytrade`，`strategy → db/market`，`backtest → db/stockdb_source`。
- **所有外部请求都可失败**：失败后返回空值，上层降级到本地库或样例值，因此断网时页面仍能打开（内容陈旧/示例化）。

## 2. 模块职责表

| 模块 | 职责 | 依赖 | 被谁调用 |
|---|---|---|---|
| [app/main.py](../app/main.py) | 路由、参数校验、响应组装、静态文件、少量合成 K 线工具 | 全部业务模块 | 浏览器 |
| [app/db.py](../app/db.py) | schema 定义、连接、四个访问函数 | sqlite3 | 所有后端模块 |
| [app/seed.py](../app/seed.py) | 首次启动的样例数据生成（确定性随机） | db | main.lifespan、`/api/refresh` |
| [app/strategy.py](../app/strategy.py) | ①②判定、池1/池2 重建、买入排序、卖出信号、十字星扫描 | db、market | main、tushare_source、scheduler |
| [app/review.py](../app/review.py) | 复盘聚合：分数/闸门/温度/题材/龙虎榜/笔记 | db、market | main |
| [app/market.py](../app/market.py) | 东财指数与涨跌家数、涨停池→梯队+龙头、龙虎榜、新浪批量报价 | db、requests | main、strategy、review、scheduler |
| [app/backtest.py](../app/backtest.py) | 日线选池 + 1 分钟撮合 + 结果落盘 | db、stockdb_source、numpy | main、scripts |
| [app/auction.py](../app/auction.py) | 竞价量/昨量 → 竞价占比 | db、requests | main（池1/池2/排行） |
| [app/mytrade.py](../app/mytrade.py) | 个人买卖记录、当日盘面特征、FIFO 盈亏、曲线 | db、localkline | main |
| [app/news.py](../app/news.py) | 快讯抓取、重要词、个股匹配 | db、requests | main |
| [app/scheduler.py](../app/scheduler.py) | 定时任务线程与状态 | market、strategy、tushare_source | main.lifespan |
| [app/tushare_source.py](../app/tushare_source.py) | Tushare 日线/列表同步并重建池 | config、db、strategy | scheduler、fetch_tushare.py |
| [app/stockdb_source.py](../app/stockdb_source.py) | StockDB SDK 接入 + `DATA_SOURCES` 多源路由 + 连通性探测 | datasources、localkline、sys.path 注入 | main、backtest、scripts |
| [app/datasources.py](../app/datasources.py) | 东财/通达信/新浪 K 线适配，同花顺探测 | requests、pytdx | stockdb_source |
| [app/localkline.py](../app/localkline.py) | 从 `bt_daily`/`bt_min` 读并聚合出 8 个周期 | db | stockdb_source、mytrade |
| [app/config.py](../app/config.py) | token 读取（env → config_local） | os | tushare_source |

## 3. 进程内状态与缓存

应用是**单进程、多线程**（uvicorn 默认 1 worker），大量使用模块级全局变量做缓存：

| 变量 | 位置 | TTL / 失效 | 内容 | 风险 |
|---|---|---|---|---|
| `_CACHE` | [market.py](../app/market.py#L20) | 20s | 东财指数 + 涨跌家数 + 梯队 + 龙虎榜 | 无锁；多线程同时写会互相覆盖（结果一致，可接受） |
| `_LADDER` | [market.py](../app/market.py#L24) | 20s / `clear_ladder_cache()` | 涨停梯队快照（与 `_CACHE` 独立） | 15:01 只刷它，不影响盘中排行数据 |
| `_SEAL_CACHE` | [market.py](../app/market.py#L112) | 1h | 历史某日首封时间到秒 | 按日期累积，无上限（进程生命周期内） |
| `_SINA_DOWN_UNTIL` | [market.py](../app/market.py#L71) | 60s 熔断 | 新浪不可用后的冷却截止时刻 | 熔断期内 `_sina_quotes` 直接返回 `{}` |
| `auction._CACHE` | [auction.py](../app/auction.py#L14) | 20s | `(code, date) → 竞价量(手)` | 键含日期，跨日不串 |
| `news._CACHE` | [news.py](../app/news.py#L16) | 60s | 快讯列表 + 当时的 limit | limit 变大时会重新抓 |
| `backtest.STATUS` | [backtest.py](../app/backtest.py#L52) | 进程生命周期 | running/progress/msg/error/result | 结果同时写 `data/backtest.json` |
| `scheduler.STATE` | [scheduler.py](../app/scheduler.py#L22) | 进程生命周期 | last/running/errors | 重启后丢失 |
| 前端 `state.pageCache` | [app.js](../static/js/app.js#L8) | 15s | 每个路由的 `<template>` | 内存；`refreshPage()` 全清 |
| 前端 `state.klineCache` | app.js | 超过 60 条清空 | `code|period → bars` | 只在前端 |
| 前端 `localStorage['ss_seen_news']` | app.js | 持久（保留最近 300 条 id） | 已弹过的重要新闻 | 清缓存会重复弹窗 |

**线程清单**

| 线程 | 启动点 | 作用 |
|---|---|---|
| `scheduler._worker` | lifespan → `scheduler.start()` | 每 20s 轮询系统时间，命中 08:00/15:01 就执行任务 |
| 手动 `run_now` 线程 | `/api/scheduler/run` | 立即执行一次任务 |
| `ladder_refresh` 线程 | `/api/ladder/refresh` | 后台 `fetch_ladder(force=True)` |
| 回测线程 | `/api/backtest/run` | 后台跑 `backtest.run(...)`，前端轮询 status |

## 4. 四条主数据流

### 4.1 盘后选池（每日 08:00）

```mermaid
sequenceDiagram
  participant Sch as scheduler
  participant TS as tushare_source
  participant T as Tushare
  participant DB as SQLite
  participant ST as strategy
  participant MK as market

  Sch->>TS: sync(days=130)
  TS->>T: stock_basic（限频则回退新浪列表）
  loop 从今天往前逐日探测（最多 days*4 次）
    TS->>T: pro.daily(trade_date=ds)
    T-->>TS: 当日全市场日线
    TS->>DB: INSERT OR REPLACE klines(period='1d')
  end
  TS->>DB: DELETE+INSERT stocks（价格/PE/PB/市值/换手）
  TS->>DB: meta.trade_date / built_at
  TS->>ST: scan_pools()
  ST->>DB: 读 stocks + klines(132 根) → 算 ①②
  ST->>DB: 重写 pool（池1/池2）+ ladder（本地推算）
  Sch->>MK: backfill_ladder_seal(date)
  MK->>T(东财): 历史涨停池 fbt
  MK->>DB: UPDATE ladder.seal_time 到秒
  Sch->>ST: scan_doji()
```

### 4.2 盘中实时排行（页面轮询）

```mermaid
sequenceDiagram
  participant B as 浏览器(rank 页, 10s)
  participant M as main.rank_live
  participant ST as strategy
  participant AU as auction
  participant MK as market
  participant DB as SQLite

  B->>M: GET /api/rank/live?limit=50
  M->>ST: rank_buy(100000)
  ST->>DB: 池1 + 池2（上一交易日）
  ST-->>M: 候选 + eff_pct + 可买手数
  M->>AU: morning_ratios(codes)（仅 9:25~9:35）
  AU->>DB: 昨日成交量（bt_daily）
  AU->>新浪: 实时竞价量
  M->>MK: fetch_market()（20s 缓存；含涨停池）
  M->>MK: _sina_quotes(当前展示的 codes)
  M-->>B: 排序后的 list + target + 计数
```

### 4.3 复盘总览

```
GET /api/review/overview
  └─ review.build_review(date)
        ├─ stocks 表 → 涨停/跌停/上涨/下跌统计（样例口径）
        ├─ market.fetch_market() → 指数、涨跌家数、成交额、涨停池、龙虎榜、板块龙头
        ├─ ladder（优先今天实时缓存，其次库，其次行情返回的 ladder）
        ├─ score = 50 + (红盘率-0.5)*80 + 平均指数涨幅*2 + 最高板*1.5
        ├─ 题材 = 按板块聚合涨停数，取前 12，附龙头
        ├─ 龙虎榜：东财真实数据；没有则按成交额生成样例
        ├─ review_notes（当日笔记）
        └─ positions × stocks → 交易统计
```

### 4.4 回测

```
POST /api/backtest/run → 后台线程 backtest.run(start, end, capital, mode)
  ├─ 首次：sync_daily()（约 3 分钟，把 3000+ 只股票日线灌进 bt_daily）
  ├─ _load_daily() → {code: numpy 数组}（2019 起，全量入内存）
  ├─ _types() → 逐日 ①/②/涨停/近30日涨停 布尔矩阵
  ├─ 逐日循环：卖出（1 分钟）→ 月末清仓 → 选池（日线）→ 买入（1 分钟触发）→ 记净值
  └─ 结果 → STATUS.result + data/backtest.json
```

## 5. 交易日时间轴（代码里实际发生的事）

| 时间 | 触发方 | 做什么 | 代码位置 |
|---|---|---|---|
| 08:00（工作日） | scheduler `pool` | Tushare 同步 130 日 → `scan_pools` → `backfill_ladder_seal` → `scan_doji` | [scheduler.py](../app/scheduler.py#L39) |
| 09:15–09:25 | 交易所 | 集合竞价（项目不抓，只事后用首根分钟量近似） | — |
| 09:25–09:35 | 页面请求 | 竞价占比可用窗口（`morning_ratios`），其余时间返回 `{}` | [auction.py](../app/auction.py#L86) |
| 09:30–11:30 / 13:00–15:00 | 页面轮询 | 排行页每 10s 刷新；池页按需拉新浪报价 | [app.js](../static/js/app.js#L1370) |
| 盘中任意时刻 | 用户点「重新扫描」 | **调用不存在的 `/api/strategy/scan`**（见问题清单） | [app.js](../static/js/app.js#L1189) |
| 15:01（工作日） | scheduler `ladder_doji` | 清梯队缓存 → 抓收盘涨停池 → 落库 → `scan_doji` | [scheduler.py](../app/scheduler.py#L64) |
| 周末/节假日 | scheduler | 跳过（只判断 `weekday()<5`，**没有节假日日历**） | [scheduler.py](../app/scheduler.py#L73) |
| 收盘后 | 用户 | 复盘笔记、我的操作记录、跑回测 | 对应页面 |

## 6. 降级与错误处理策略

| 失败点 | 代码行为 | 用户可见结果 |
|---|---|---|
| 东财指数接口失败（重试 2 次） | 用本地梯队拼一个 `source: "local"` 的市场对象 | 指数卡片为空/0，涨停数仍可用 |
| 东财涨停池失败 | 返回 `{}`，梯队回退 `ladder` 表 | 梯队日期是库里最近一天 |
| 新浪报价失败 | 冷却 60s，返回 `{}` | 涨幅/开盘涨幅显示 `--` |
| Tushare 限频 | `_retry` 等 65s 重试 2 次；`stock_basic` 限频回退新浪列表 | 行业字段可能缺（“其他”） |
| 日线同步失败 | `STATUS.error` 记录，调度任务抛异常并写日志 | 池子保持上一次成功的结果 |
| 无 `bt_daily` | 回测自动先 `sync_daily()` | 首次回测多等约 3 分钟 |
| 无 `bt_min` 且数据源拿不到 | 跳过该票并累加 `minute_misses` | 回测结果中出现 misses 计数 |
| 图表库加载失败 | `ensureEcharts` 重试一次 | 图表区域显示「图表库加载失败」 |

## 7. 关键设计取舍（以及代价）

| 取舍 | 好处 | 代价 |
|---|---|---|
| 本地 SQLite，无 ORM | 零部署、易备份、SQL 直查 | 每次查询新建连接；表结构变更靠 `ALTER` try/except |
| 无前端构建 | 改完刷新即生效 | `app.js` 1853 行单文件；静态资源需手动改 `?v=` 破缓存 |
| 外部数据全可失败 | 断网也能看 | 页面可能长期显示样例数据且**缺乏显著标识** |
| 样例数据用确定性随机（`zlib.crc32` 做种子） | 每次启动结果一致、可复现 | 与真实数据难以区分（封板时间、卖盘、撤单次数都是模拟的） |
| 回测全量入内存 + numpy 向量化 | 2 年 × 3000 只也能跑 | 内存占用高；分钟线按需抓取，速度受 IO 限制 |
| 单进程全局缓存 | 实现简单、够快 | 无法多 worker；缓存不一致/竞态风险自担 |

## 8. 如果要扩展，改动点在哪里

| 想做的事 | 应该动的地方 |
|---|---|
| 加一个新的选股形态 | `strategy._features/_shape` + `pool.pool_type` 新值 + 前端新页面 |
| 加一个新的行情源 | `datasources.py` 加函数 + `stockdb_source.fetch_kline` 路由分支 + `source_status` |
| 换成真实持仓/成交 | `positions` 表 + `/api/positions`（当前是写死的演示数据） |
| 做多用户 | 需要引入鉴权、每用户数据分区（当前 CORS 全开、无鉴权） |
| 提升回测速度 | `bt_min` 单表索引/分区；`load_min` 的逐票查询改成批量预取 |
| 接入实盘下单 | README 建议的 QMT / xtquant；当前无任何下单代码 |
