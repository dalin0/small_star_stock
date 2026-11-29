# 03 · 数据模型

## 1. 存储位置与访问方式

| 项 | 值 |
|---|---|
| 数据库文件 | `data/small_star.db`（[db.py](../app/db.py#L6) 的 `DB_PATH`） |
| 引擎 | SQLite（标准库 `sqlite3`），默认 journal 模式，无 WAL 配置 |
| 连接 | 每个查询 `sqlite3.connect()` 新建，`row_factory = sqlite3.Row` |
| 访问函数 | `rows(sql, params)` → `list[dict]`；`one(...)` → `dict|None`；`run(...)` → `lastrowid`（提交）；`executemany(...)`（提交） |
| 注意 | `with connect() as c:` 只负责事务提交，**不会关闭连接**，依赖 CPython 引用计数回收 |
| 迁移 | `init_db()` 只对 `ladder` 做了 5 个列的 `ALTER TABLE` try/except，其余表无迁移机制 |

## 2. 表清单（15 张）

| # | 表 | 建表位置 | 用途 | 主要写入方 |
|---|---|---|---|---|
| 1 | `stocks` | db.py | 股票主数据（行情快照 + 估值） | seed、tushare_source、scripts |
| 2 | `pool` | db.py | 选股池（池1/池2，按交易日） | strategy.scan_pools、seed |
| 3 | `positions` | db.py | 持仓 | seed、`/api/positions`（覆盖式） |
| 4 | `strategies` | db.py | 策略卡片（买/卖模板） | seed、策略 CRUD 接口 |
| 5 | `ladder` | db.py | 涨停梯队 | market.fetch_ladder / save_ladder_db、strategy.scan_pools、seed |
| 6 | `trades` | db.py | 历史成交（只读展示用） | seed（当前无业务写入接口） |
| 7 | `equity` | db.py | 净值曲线 | seed（当前无写入接口） |
| 8 | `klines` | db.py | 日/周/月/分钟 K 线（Tushare 同步 + CSV 导入 + 样例） | tushare_source、`/api/import/kline`、seed |
| 9 | `ticks` | db.py | 分笔 | seed、CSV 无导入（只展示） |
| 10 | `meta` | db.py | 键值元数据 | tushare_source、seed |
| 11 | `review_notes` | db.py | 每日复盘笔记 | `POST /api/review/note` |
| 12 | `my_trades` | mytrade.init（懒建） | 个人买卖留痕 + 盘面特征快照 | `/api/mytrades` |
| 13 | `my_style` | mytrade.init（懒建） | 「我的操作模式」长文本（单行） | `/api/mytrades/style` |
| 14 | `bt_daily` | backtest.init（懒建） | 回测日线缓存 | backtest.sync_daily、scripts |
| 15 | `bt_min` | backtest.init（懒建） | 回测 1 分钟缓存 | backtest.load_min、scripts |

> 前 11 张在 `db.init_db()` 时创建；`my_trades`/`my_style` 在 `mytrade.init()`（首次调用相关接口）时创建；`bt_daily`/`bt_min` 在 `backtest.init()` 或 `/api/backtest/window` 时创建。

## 3. 表结构详解

### 3.1 `stocks` — 股票主数据

| 列 | 类型 | 单位/取值 | 说明 |
|---|---|---|---|
| `code` | TEXT PK | `600xxx.SH` / `000xxx.SZ` / `830xxx.BJ` | 带交易所后缀 |
| `name` | TEXT NOT NULL | — | 名称；含 `ST`/`退` 视为风险股 |
| `market` | TEXT | `SH`/`SZ` | tushare 同步时写入 |
| `sector` | TEXT | 行业名 | 来自 `stock_basic.industry` 或股票列表回退值 |
| `is_st` | INTEGER | 0/1 | 名称含 ST/退 置 1 |
| `price` | REAL | 元 | 最新价（同步时的收盘价） |
| `prev_close` | REAL | 元 | 昨收 |
| `pct` | REAL | % | 当日涨跌幅 |
| `volume` | REAL | 手 | 成交量 |
| `amount` | REAL | 元 | 成交额 |
| `turnover` | REAL | % | 换手率 |
| `pe` / `pb` | REAL | 倍 | 估值 |
| `market_cap` / `float_cap` | REAL | 亿元 | 总市值 / 流通市值 |
| `updated_at` | TEXT | 时间戳 | — |

> Tushare 同步时整表 `DELETE` 后重灌，只保留主板（`MAIN_PREFIXES`：600/601/603/605/000/001/002/003）。

### 3.2 `pool` — 选股池

| 列 | 类型 | 说明 |
|---|---|---|
| `id` | INTEGER PK AUTOINCREMENT | — |
| `pool_type` | TEXT | `first_board`（池1）或 `yijiner`（池2） |
| `trade_date` | TEXT | `YYYYMMDD` |
| `code` | TEXT | 股票代码 |
| `rank` | INTEGER | 池内序号（1 起） |
| `gain` | REAL | **当日涨跌幅的小数形式**（0.1 = 10%） |
| `turnover` | REAL | 换手率 % |
| `pullback` | REAL | 120 日回撤（小数），仅池1 |
| `box30` / `box60` | REAL | 30/60 日箱体振幅（小数），仅池1 |
| `trigger` | TEXT | `①` / `②` / `①+②` |
| `priority` | REAL | 池1 历史优先级字段（当前接口不再使用，`scan_pools` 写 NULL） |
| `seal_time` | TEXT | 首封时间（池2），`HH:MM` 或 `HH:MM:SS` |
| `open_times` | INTEGER | 开板次数（池2） |
| `vol_ratio` | REAL | 量比（池2） |
| `extra` | TEXT | 预留，未使用 |

索引：`idx_pool_type_date (pool_type, trade_date)`。

写入规则（[strategy.scan_pools](../app/strategy.py#L146)）：先 `DELETE FROM pool WHERE trade_date=?`，再逐条 INSERT；只保留**最新交易日**的池，历史池靠 `klines` 重算，不保留多日。

### 3.3 `positions` — 持仓

| 列 | 类型 | 说明 |
|---|---|---|
| `code` | TEXT PK | — |
| `volume` | INTEGER | 持股数 |
| `available` | INTEGER | 可用（T+1） |
| `cost` | REAL | 成本价（元） |
| `updated_at` | TEXT | — |

**已修复（2026-11-29）**：原实现每次请求都会 `DELETE FROM positions` 再插入固定的一行演示数据（该票不在 `stocks` 表，持仓页恒为 -100%）；现改为只读 `SELECT`，内容来自 `seed()` 或手工维护。详见 [10-已知问题](10-known-issues.md) 的 P1-1。

### 3.4 `strategies` — 策略卡片

| 列 | 类型 | 说明 |
|---|---|---|
| `id` | INTEGER PK | — |
| `name` | TEXT | 卡片标题 |
| `side` | TEXT | `buy` / `sell` |
| `description` | TEXT | 一句话说明 |
| `content` | TEXT | 多行策略正文（纯文本，前端 `<textarea>` 编辑） |
| `enabled` | INTEGER | 0/1，仅前端展示态，不参与任何判定 |
| `updated_at` | TEXT | — |

### 3.5 `ladder` — 涨停梯队

| 列 | 类型 | 单位 | 说明 |
|---|---|---|---|
| `id` | INTEGER PK | — | — |
| `trade_date` | TEXT | `YYYYMMDD` | — |
| `code` / `name` | TEXT | — | — |
| `board_count` | INTEGER | 板 | 连板数（1 起） |
| `sector` | TEXT | — | 东财 `hybk`（行业板块），缺失为“其他” |
| `seal_time` | TEXT | `HH:MM(:SS)` | 首封时间 |
| `open_times` | INTEGER | 次 | 开板次数 |
| `gain` | REAL | 小数 | 涨跌幅（0.1 = 10%） |
| `fund` | REAL | **亿元** | 封单金额 |
| `amount` | REAL | **亿元** | 成交额 |
| `is_leader` | INTEGER | 0/1 | 板块龙头标记（实时计算后才置 1） |
| `turnover` | REAL | % | 换手率 |
| `price` | REAL | 元 | 现价 |

写入方有三个，**最后一个赢**：
1. `strategy.scan_pools()`：用本地日线推算的涨停股（封单/成交额/龙头取自 `market.peek_ladder()`，没有就是 0）；
2. `market.save_ladder_db()`：15:01 或手动刷新时，把东财真实涨停池整日覆盖；
3. `market.backfill_ladder_seal()`：只补 `seal_time` 到秒。

无 `trade_date` 索引，读取靠全表扫描（数据量小，可接受）。

### 3.6 `trades` — 历史成交（只读）

`id, trade_date, code, name, side, price, volume, amount, pnl, note`。

当前**没有任何业务代码写入该表**，仅 `seed()` 可能留空；前端「历史成交」页读它。真实交易记录请用 `my_trades`。

### 3.7 `equity` — 净值曲线

`trade_date PK, total_asset, cash, market_value, pnl`。同样无业务写入，前端持仓页的「盈亏曲线」实际读它（通常为空）。

### 3.8 `klines` — K 线

| 列 | 类型 | 单位 | 说明 |
|---|---|---|---|
| `code` | TEXT | — | 复合主键第 1 列 |
| `period` | TEXT | — | `1d`（实际只写日线；周/月由日线重采样，分钟来自 `bt_min`/数据源） |
| `time` | TEXT | `YYYY-MM-DD`（日线） | 复合主键第 3 列 |
| `open/high/low/close` | REAL | 元 | — |
| `volume` | REAL | 手 | — |
| `amount` | REAL | 元 | — |
| `turnover` | REAL | % | 样例写 0 |

主键 `(code, period, time)`；Tushare 每次同步前 `DELETE FROM klines` 全表清空重灌（只保留最近 `days` 个交易日）。

### 3.9 `ticks` — 分笔

`code, trade_date, time, price, volume(手), amount(元)`，主键 `(code, trade_date, time)`。只有样例数据，无真实分笔接入。

### 3.10 `meta` — 元数据

| key | 含义 | 写入方 |
|---|---|---|
| `trade_date` | 当前数据所属交易日（`YYYYMMDD`，注意与 `ladder.trade_date` 同格式） | tushare_source / seed |
| `built_at` | 数据构建时间戳 | tushare_source / seed |
| `version` | 样例版本 `1.0`（仅 seed 写） | seed |

`main.latest_date()` 缺省回退 `seed.TRADE_DATE = "2026-11-26"`。

### 3.11 `review_notes` — 复盘笔记

`date PK, content, updated_at`，`INSERT OR REPLACE` 写入。

### 3.12 `my_trades` — 我的操作（懒建）

| 列 | 说明 |
|---|---|
| `id, trade_date, trade_time, side, code, name, price, shares, amount, fee, pnl, pnl_pct, note` | 基础成交字段；`pnl/pnl_pct` 由 FIFO 重算后回填 |
| `sector, pct, amount_yi, auction_hand, vol_ratio, seal_time, strength, sector_flow, sector_rank, sector_count, leader_code, leader_name` | 记录时自动快照的当日盘面特征（来自 `mytrade.context`） |
| `created_at` | 记录时间 |

盈亏计算：`recalc()` 按 `trade_date, trade_time, id` 排序，对同代码做 **FIFO** 配对（先买后卖），卖出手续费与对应买入手续费都计入。

### 3.13 `my_style` — 操作模式

`id INTEGER PRIMARY KEY CHECK (id=1), content, updated_at`，永远只有一行。

### 3.14 `bt_daily` — 回测日线

`code, trade_date, open, high, low, close, volume`，主键 `(code, trade_date)`。覆盖 2019 起主板，来源 StockDB/东财/通达信（`scripts/sync_history.py`）。

### 3.15 `bt_min` — 回测分钟

`code, time(YYYY-MM-DD HH:MM), open, high, low, close, volume`，主键 `(code, time)`。来源 StockDB（2025-01 起），或回测时按需抓取并回写。

> **单位约定（隐式）**：`klines.volume` 按“手”；`bt_daily.volume` / `bt_min.volume` 在代码里按“股”处理（`auction.py`、`backtest.auction_hand` 都做 `/100` 转手）。混用不同数据源时需自行确认量纲。

## 4. 数据生命周期

| 事件 | 影响 |
|---|---|
| 首次启动 | `init_db()` 建表 → `seed()` 灌 56 只股票（120 根日线 + 40 条 tick + 池 + 梯队 + 持仓 + 4 条策略）→ `meta` 写入 `2026-11-26` |
| 再次启动 | `seed()` 检测 `stocks` 非空直接返回，不覆盖数据 |
| 08:00 任务成功 | `klines` 清空重灌（130 日）、`stocks` 清空重灌、`pool` 重写当日、`ladder` 重写当日、`meta.trade_date` 前移 |
| 15:01 任务 | `ladder` 当日覆盖为真实收盘涨停池 + 补秒 |
| 回测首次运行 | 建 `bt_daily`；若 `daily_ready()` 不足（去重代码 <3000）则先全量同步（约 3 分钟） |
| 回测过程 | `bt_min` 按需增量写入（同一 `(code,time)` 覆盖） |
| 手动同步脚本 | `bt_daily` 覆盖写；`stocks` 用 `INSERT OR IGNORE` 只补缺 |
| `/api/refresh` | 调 `seed.seed()`，**因 stocks 非空而实际什么都不做**（只返回提示文案） |

## 5. 已知的数据层问题

1. **无外键**：`pool.code`/`positions.code` 等与 `stocks.code` 无约束，脏数据不会报错，只会在 JOIN 时丢失。
2. **索引不足**：`ladder.trade_date`、`ticks.trade_date`、`bt_min.substr(time,1,10)` 均无索引；`auction._from_bt_min` 对 `bt_min` 用 `substr(time,1,10)=?` 会全表扫。
3. **单日覆盖语义**：`pool` 只保留最新一天，历史池无法回看（历史数据页的池列表也只取最近 2 天）。
4. **单位不统一**：见 3.15 的量纲说明；`ladder.fund/amount` 是“亿”，其余金额多为“元”。
5. **演示数据与真实数据混放**：`positions`/`trades`/`equity` 三张表没有真实写入链路，容易被误读为账户数据。
6. **`meta.trade_date` 格式不统一**：Tushare 写 `YYYYMMDD`，seed 写 `2026-11-26`。逻辑上靠字符串字典序比较（`'-'` < 数字，样例日期恰好排在前），但一旦 seed 后再 Tushare 同步，`/api/ticks` 会用新的 `20261127` 去匹配 `ticks.trade_date='2026-11-26'`，结果为空。建议统一为 `YYYYMMDD`。
