# 10 · 已知问题与改进建议

> 分级标准：**P0** = 功能不可用/必然报错；**P1** = 功能与设计不符、数据被破坏或有误导；**P2** = 性能/口径/可维护性隐患；**P3** = 细节与文档不一致。
> 所有条目均来自代码静态阅读 + 2026-11-29 的实际运行；启动阶段的踩坑与修复过程另见 [13-启动与联调踩坑记录](13-startup-troubleshooting.md)。

## P0 · 前端调用但后端未实现的接口

### P0-1 「同步数据」按钮必然失败（已于 2026-11-29 修复）

> **状态**：已修复。`POST /api/data/sync` 与 `GET /api/data/sync/status` 已实现：后台线程调用 `scripts/sync_stockdb.py` 从本地 StockDB 同步，前端轮询进度并在右上角提示；StockDB 未启动时返回 503 并给出启动命令。

| 项 | 内容 |
|---|---|
| 位置 | [app.js:1827](../static/js/app.js#L1827) 调 `POST /api/data/sync`；[app.js:1832](../static/js/app.js#L1832) 轮询 `GET /api/data/sync/status` |
| 后端 | [main.py](../app/main.py) 中不存在这两个路由 |
| 表现 | 点击后 `api()` 抛错（`fetch` 返回 404，`res.ok=false` → `throw`），`init()` 里没有 try/catch，控制台报未捕获异常，无任何提示 |
| 影响 | 用户无法从页面触发 Tushare 同步；只能命令行 `python fetch_tushare.py --days 130` 或 `POST /api/scheduler/run?job=pool` |
| 建议 | 二选一：① 补两个路由包一层 `tushare_source.sync/STATUS`（注意 `sync()` 有 `_LOCK`，重复调用会立即返回）；② 删掉按钮及相关轮询，改为提示使用命令行 |

### P0-2 首板池「重新扫描」必然失败（已于 2026-11-29 修复）

> **状态**：已修复。`POST /api/strategy/scan` 已实现（`scan_pools` + `backfill_ladder_seal`，带并发锁，3198 只约 7 秒），并会保留已由 `enrich_stockdb.py` 回填的真实首封时间。

| 项 | 内容 |
|---|---|
| 位置 | [app.js:1189](../static/js/app.js#L1189) 调 `POST /api/strategy/scan` |
| 后端 | 不存在；重建池的入口只有 `scheduler`（08:00）与 `tushare_source.sync()` 末尾 |
| 表现 | `bindPage` 的 async 回调抛错，`toast` 与 `refreshPage()` 都不执行，界面无反应 |
| 建议 | 补一个路由：`strategy.scan_pools()` + `market.backfill_ladder_seal()`，返回 `{ok, date, first_board, yijiner}`（前端已在等这三个字段） |

## P1 · 功能与设计不符 / 数据被破坏

### P1-1 持仓页覆盖写入演示数据（已于 2026-11-29 修复）

> **状态**：已修复。`GET /api/positions` 改为只读查询；删除了 `DELETE FROM positions` 与写死的天创股份，持仓页现在展示 `seed()` 的 3 只样例持仓（合计市值 10.998 万、+15,371 元）。下面是原问题记录。

**原代码**：[main.py:386-431](../app/main.py#L386)

```python
@app.get("/api/positions")
def positions():
    db.run("DELETE FROM positions")
    db.run("INSERT INTO positions(...) VALUES(?,?,?,?,?)",
           ("603608.SH", 6700, 6700, 14.80, "2026-11-27 14:30:00"))
```

- 每次打开持仓页都会**清空** `positions` 表并写入固定一行；
- 任何手工维护的持仓、以及 `seed()` 灌的 3 条样例持仓都会被覆盖；
- 复盘页的「交易统计」读的也是 `positions`，所以永远是同一只票；
- `sell_decision` 字段恒为空（见 P1-2）。

**建议**：把演示数据移到 seed 或独立开关（如 `DEMO=1` 环境变量），GET 只读；接真实持仓后再实现新增/编辑接口。

### P1-2 卖出规则是死代码

- [strategy.sell_signals()](../app/strategy.py#L247) 实现了完整的 9:25/9:32/9:35/9:39 决策树，但**全仓库没有任何调用方**（`grep sell_signals` 只命中定义本身）；
- 它的输入全部是 `crc32("sell-"+code)` 生成的伪随机数，即使被调用也不代表真实盘面；
- `docs/STRATEGY_CARDS.md` 把卖出规则写成“已实现”，与实际不符。

**建议**：要么接上真实数据（9:25 竞价、分时涨幅、封单）并在持仓页展示；要么在文档中明确标注“仅回测口径”。

### P1-3 概览页指数是硬编码

[main.py:158](../app/main.py#L158)：`"index": {"name": "上证指数", "value": 3350.12, "pct": 0.42}`。

前端顶栏不展示它，但 `init()` 会取 `/api/overview`；任何依赖该字段的扩展都会拿到假数据。**建议**改为读 `market.fetch_market()["indexes"]` 的第一项，失败再回退。

### P1-4 定时任务时间自相矛盾

| 位置 | 写的值 |
|---|---|
| [scheduler.py:17](../app/scheduler.py#L17) `SCHEDULE` | `{"pool": "08:00", "ladder_doji": "15:01"}` ← **实际执行** |
| [scheduler.py:40](../app/scheduler.py#L40) `run_pool` docstring | 「20:00：同步日线 → …」 |
| [scheduler.py:122](../app/scheduler.py#L122) `start()` 日志 | 「调度器已启动：20:00 首板选股池；15:01 …」 |

`docs/STRATEGY_CORE.md` 写的是 08:00（与常量一致）。**建议**统一为常量值，删除/修正另外两处。

### P1-5 `.env` 不生效

[.env.example](../.env.example) 说“复制为 .env 或直接 export”，README 也说 `.env` 已 gitignore，但 [config.py](../app/config.py) 只读 `os.getenv` 与 `app/config_local.py`，**没有 dotenv 加载**。用户把 token 写进 `.env` 会静默失效。

**建议**：要么加 `python-dotenv` 并在 `config.py` 里 `load_dotenv()`，要么把文档改成“仅支持环境变量或 config_local.py”。

### P1-6 回测日线口径不统一

| 入口 | 起始日 | 复权 |
|---|---|---|
| `backtest.sync_daily()`（首次回测自动触发） | `BT_START = "20260101"` | `qfq` |
| `scripts/sync_history.py` | 默认 `20190101` | `none` |
| `scripts/sync_from_stockdb.py daily` | 默认 `20190101` | `none` |

同一张 `bt_daily` 可能混有前复权与不复权数据，而复权价会改变 `round(prev*1.1,2)` 的涨停价判定。**建议**统一 `fq` 参数并在表里记录口径（如加 `fq` 列或 meta 键）。

### P1-7 前端读取不存在的 `leader.reason`

[review.py:110-112](../app/review.py#L110) 的 `themes[].leader` 直接引用 `leaders` 项，而 `leaders` 项只有 `sector/code/name/board_count/seal_time/fund/followers/score`（[market.py:282](../app/market.py#L282)），没有 `reason`。前端 [app.js:131](../static/js/app.js#L131) 渲染 `x.leader.reason` → 显示 `undefined`。

**建议**：后端补 `reason`（如“首封最早 / 封单最强”），或前端删掉该字段。

### P1-8 全新库首次访问首板池 / 一进二池 500（已于 2026-11-29 修复）

| 项 | 内容 |
|---|---|
| 位置 | [main.py:184](../app/main.py#L184)（首板池）、[main.py:222](../app/main.py#L222)（一进二池） |
| 原因 | 两处为了算「竞价占比」要读 `bt_daily` 的基准日，而 `bt_daily`/`bt_min` 只在 `backtest.init()` 时创建；全新库没跑过回测 → `sqlite3.OperationalError: no such table: bt_daily` |
| 表现 | 「首板选股池」「一进二选股池」显示“加载失败：Internal Server Error”，服务端 500 |
| 修复 | `lifespan` 中 `db.init_db()` 之后调用 `backtest.init()`，启动即建表；空表时 `auction.ratios()` 返回空占比，页面正常 |
| 验证 | 删除 `data/small_star.db` 重启后，`/api/pool/first-board` 与 `/api/pool/yijiner` 均返回 200 |

## P2 · 性能、口径与可维护性

### P2-1 策略参数双份维护

`strategy.CFG` 与 `backtest.py` 顶部的模块常量各自定义同一批阈值，已经出现差异：

| 参数 | strategy.CFG | backtest |
|---|---|---|
| 触发涨幅 | 9.5% | 9.7% |
| 一进二加成 | 无条件 +0.5% | 需竞价量 >9 万手 |
| 卖盘约束 | `ask_sum <= 2×max_lots`（模拟） | 无 |

**建议**：抽到 `app/params.py`（或 `config`）作为唯一来源，页面/回测显式引用；差异项加注释说明为何不同。

### P2-2 排行排序与展示不一致

[main.rank_live](../app/main.py#L286) 先按库内 `stocks.pct` 排序，之后只对展示行用新浪实时价覆盖 `pct/eff_pct`，**不重新排序**。盘中会出现“表格里第 3 名涨幅比第 1 名高”的现象。**建议**：先取实时价、再排序、再截断。

### P2-3 回测同一分钟排序有轻微前视

[backtest.py:494](../app/backtest.py#L494)：`pct = b["c"][j] / prev_close - 1` 用的是**当日收盘涨幅**，而同一分钟触发时用它排序，等于提前知道了全天结果。**建议**改为触发时刻的涨幅（`t["price"]/prev_close-1`）。

### P2-4 竞价量用 9:30 首根近似 9:25 集合竞价

`backtest.auction_hand()` 与 `auction._from_bt_min()` 都取当日第一根 1 分钟线（09:30）的量，再 `/100` 转手。真实的 9:25 竞价量与 9:30 首分钟成交量并不等价，影响一进二加成判定。**建议**：数据源允许时改用集合竞价快照；文档里标注该近似的方向性（通常偏大）。

### P2-5 每次 SQL 都新建连接

[db.py:160-180](../app/db.py#L160)：`rows/one/run/executemany` 每次 `connect()`，且 `with` 不关闭连接（依赖 GC）。高频接口（复盘、排行、回测的 `load_min`）会产生大量连接开销。**建议**：引入 `sqlite3` 连接复用（`check_same_thread=False` + 线程本地连接）或连接池，并开启 WAL。

### P2-6 索引缺失

- `ladder(trade_date)`、`ticks(trade_date)`、`bt_daily(trade_date)` 均无索引；
- `auction._from_bt_min` 用 `substr(time,1,10)=?`，无法走 `bt_min` 主键 `(code,time)`；
- `pool` 只有 `(pool_type, trade_date)` 索引。

数据量小时无感，`bt_min` 到千万级后会明显变慢。

### P2-7 `/api/refresh` 是空操作

[main.py:709](../app/main.py#L709) 调 `seed.seed()`，但 `seed()` 在 `stocks` 非空时立即返回。前端提示“已刷新”却不产生任何数据变化（只有前端缓存被清）。**建议**：改为清市场缓存 `/ 重建梯队` 或直接删掉按钮。

### P2-8 回测自动同步不增量

`sync_daily(force=False)` 只补 `bt_daily` 中**完全缺失**的代码；已有代码的新增交易日不会更新；要更新只能 `force=True` 全量重灌。日常更新请用 `scripts/sync_history.py`。**建议**：按代码记录最大日期做增量。

### P2-9 无节假日日历

`scheduler._is_trading_day()` 只判断工作日；节假日会照常跑任务（拿到的是上一交易日数据），也不会阻止用户按“交易日”理解页面。**建议**：维护一份休市日表或用 Tushare `trade_cal`（注意限频）。

### P2-10 分钟 K 线静默合成

`/api/kline` 在数据源全失败时用 `main._gen_minute()` **生成假数据**（以现价为终点、`crc32` 定种子），前端无任何标识。用户可能把合成图当真实行情。**建议**：返回 `synthetic: true` 并在图上标“模拟”。

### P2-11 `60m` 的兜底分支缺失

`/api/stock/{code}` 的 `periods` 会列出 `60m`，`localkline` 也支持聚合。取数链是：

1. `local`：`localkline.minute(code,"60m")` —— **只要 `bt_min` 有该票数据就能出 60m**；
2. 其次 `sina`（`60m` 映射到 scale=60）、`em`（KLT=60）；
3. 全部失败后进 [main._kline](../app/main.py#L126)，而它只处理 `1d/1w/1M/1m/5m/15m/30m`，**没有 `60m` 分支** → 返回空数组。

即：本地有分钟数据时正常；本地无数据且外网不可用时，60m 图表空白且无提示。**建议**补一个 `60m` 分支或从 `periods` 列表里移除。

### P2-12 全局缓存与单进程假设

`_CACHE`/`_LADDER`/`STATUS`/`STATE` 都是模块级全局变量，没有锁、也没有跨进程一致性。开到多 worker 会：调度重复、回测状态各进程独立、缓存命中率下降。**建议**：显式声明单 worker，或把状态外置（Redis/文件锁）。

### P2-13 演示数据与真实数据不可区分

`seed` 生成的 56 只票、模拟封板时间、模拟卖盘、合成分钟线，在页面上与真实数据外观一致，也没有 “DEMO” 水印。**建议**：`meta` 加 `data_mode=demo|live`，前端顶栏显示角标。

### P2-14 pandas 版本下限与代码不符

[main._resample](../app/main.py#L64) 用 `df.resample("ME")` 做月线聚合。`"ME"`（month-end）是 **pandas 2.2** 才引入的别名；而 `requirements.txt` 只写 `pandas>=2.0`。在 pandas 2.0/2.1 环境下访问 `/api/kline?period=1M` 会抛 `ValueError: Invalid frequency: ME`。

**建议**：把依赖下限提到 `pandas>=2.2`，或改用 `"M"` 并处理 2.2+ 的 FutureWarning。

## P3 · 细节与文档一致性

| # | 问题 | 位置 |
|---|---|---|
| P3-1 | `docs/STRATEGY_CORE.md` 第二节说池1 是“当日涨停的首板”，第三节说池1 是“当日未涨停”——自相矛盾；代码是后者 | [docs/STRATEGY_CORE.md](../docs/STRATEGY_CORE.md) |
| P3-2 | `docs/DATA_SOURCES.md` 自身前后矛盾：开头写默认 `local,sina,em`，后面又写 `stockdb,em,sina,tdx`；代码默认是 `local,sina,em` | [stockdb_source.py:105](../app/stockdb_source.py#L105) |
| P3-3 | 回测收益数字在 docs 与 `data/backtest.json` 间不一致（模式不同），但未标注模式 | [06-回测系统](06-backtest.md#6-历史结果快照) |
| P3-4 | `strategy.sim_ask_sum()` 无调用方（与 `_ask_sum` 重复） | [strategy.py:243](../app/strategy.py#L243) |
| P3-5 | `main._session_times` 把日期写死为 `2026-11-26`（只影响合成分钟线的时间戳） | [main.py:89](../app/main.py#L89) |
| P3-6 | `meta.trade_date` 两种格式（`YYYYMMDD` 与 `YYYY-MM-DD`） | [03-数据模型](03-data-model.md) 的 3.10 节 |
| P3-7 | `trade`/`equity` 表无写入链路，页面仍展示 | [03-数据模型](03-data-model.md) |
| P3-8 | `seed` 里的策略模板与 `backups/*/strategies.json` 内容不同（9.5% vs 9.7% 等） | [seed.py:355](../app/seed.py#L355) |
| P3-9 | 静态资源 `?v=` 需手工改，容易忘记导致改版不生效 | [index.html:8](../static/index.html#L8) |
| P3-10 | `renderDojiKline` 提示“需要联网加载 ECharts”，实际为本地文件 | [app.js:1583](../static/js/app.js#L1583) |
| P3-11 | 图表 `resize` 监听用 `{once:true}`，第二次缩放失效 | app.js 多处 |
| P3-12 | `review` 里 `up`/`down` 两个列表计算后未使用、`big_loss` 恒 0 | [review.py:49](../app/review.py#L49) |
| P3-13 | CORS `*` + 无鉴权 + GET 有副作用 | [main.py:43](../app/main.py#L43) |

## 建议的整改顺序

```mermaid
flowchart LR
  A["P0-1/P0-2<br/>补两个接口<br/>（半天）"] --> B["P1-1 持仓只读化<br/>P1-2 卖出信号落地<br/>（1-2 天）"]
  B --> C["P1-4/P1-5/P1-7<br/>文档与配置修正<br/>（半天）"]
  C --> D["P2-1 参数单一来源<br/>P2-2 排序修正<br/>（1 天）"]
  D --> E["P2-5/P2-6 连接与索引<br/>P2-7/P2-8 同步与刷新语义<br/>（2-3 天）"]
  E --> F["P2-9 节假日<br/>P2-10 合成标识<br/>P3 文档收尾"]
```

## 建议补的测试（当前仓库无测试）

| 层 | 建议用例 |
|---|---|
| 策略 | 构造 K 线验证 ①② 边界（120 日回撤正好 15%、箱体振幅 12%）；`_had_limit_recent` 的 30 日边界 |
| 回测 | 单票单日的手工构造：开盘 9.8% 不买、盘中 9.7% 触发、一字板持有/开板卖、月末清仓 |
| 数据层 | `init_db` 幂等；`meta.trade_date` 两种格式；`pool` 重写不残留 |
| API | 404（不存在股票）、回测并发提交、CSV 导入畸形行 |
| 前端 | `esc()` 转义、路由回落、`pageCache` 过期 |
