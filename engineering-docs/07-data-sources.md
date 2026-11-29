# 07 · 数据源与同步

## 1. 总览：三条取数路径

```mermaid
flowchart LR
  subgraph 实时["实时（页面每次请求）"]
    A1["东财 push2<br/>指数/涨跌家数/成交额"]
    A2["东财 push2ex<br/>涨停池（连板/首封/封单）"]
    A3["东财 datacenter<br/>龙虎榜"]
    A4["新浪 hq.sinajs.cn<br/>批量报价/竞价量"]
    A5["东财/新浪<br/>财经快讯"]
  end

  subgraph 历史["历史K线（/api/kline）"]
    B1["local<br/>bt_daily / bt_min"]
    B2["sina<br/>日线≈4年 / 分钟近期"]
    B3["em<br/>日线全历史 / 1m 仅1天"]
    B4["tdx<br/>pytdx（可选）"]
    B5["stockdb<br/>本地LGDB 7899"]
  end

  subgraph 同步["离线同步"]
    C1["tushare<br/>日线 + 股票列表"]
    C2["stockdb 脚本<br/>日线/分钟/清单"]
  end

  DB[("SQLite")]
    实时 --> 页面
    历史 --> 页面
    C1 --> DB
    C2 --> DB
    DB --> 历史
```

关键区别：

- **实时接口**不落库（除了 15:01 的涨停梯队会写 `ladder`），每次请求或 20s 缓存。
- **历史 K 线**优先读本地 `bt_daily`/`bt_min`，本地没有才去外网。
- **扫描用的日线**（`klines` 表）来自 Tushare；**回测用的日线**（`bt_daily`）来自 StockDB/脚本，两套数据独立。

## 2. 多数据源路由

实现：[stockdb_source.fetch_kline](../app/stockdb_source.py#L116)。

```python
SOURCE_ORDER = os.environ.get("DATA_SOURCES", "local,sina,em").split(",")

for src in SOURCE_ORDER:
    try:
        bars = {"local": localkline.bars,
                "stockdb": _from_stockdb,
                "em": datasources.em_kline,
                "sina": datasources.sina_kline,
                "tdx": datasources.tdx_kline,
                "ths": datasources.ths_kline}[src](...)
    except: continue
    if bars: return bars
return []
```

- 任一源抛异常或返回空都会自动尝试下一个；
- 全部失败返回 `[]`（**不抛异常**），上层再决定兜底（如 `main._kline` 的合成分钟线）；
- 改顺序只需设置环境变量，例如 `DATA_SOURCES=em` 只用东财，`DATA_SOURCES=stockdb` 只用本地 StockDB。

### 2.1 各源能力与限制

| 源 | 标识 | 日线 | 分钟 | Token | 代码位置 | 现状/备注 |
|---|---|---|---|---|---|---|
| 本地库 | `local` | 2019 起（`bt_daily`） | 1m 仅 `bt_min` 覆盖范围（2025 起、部分股票） | 无 | [localkline.py](../app/localkline.py) | **默认首选**；周/月与 5/15/30/60m 由日线/1m 聚合 |
| 新浪 | `sina` | ≈4 年（最多 1023 根） | 5/15/30/60m 仅近期 | 无 | `datasources.sina_kline` | 价格**不复权**；1m 不支持 |
| 东方财富 | `em` | 全历史 | 1m 只给最近 1 天；5/15/30/60m 仅近期 | 无 | `datasources.em_kline` | `docs/DATA_SOURCES.md` 记录 2026-11-29 实测被网络重置（同域名首页可访问） |
| 通达信 | `tdx` | 有 | 1m 约最近几个月 | 无 | `datasources.tdx_kline` | 需 `pip install pytdx`；文档记录“能连服务器但 `get_security_bars` 返回空”（协议较新） |
| 同花顺 | `ths` | 差分编码，未启用 | 无 | 无（iFinD 付费） | `datasources.ths_kline` 直接 `raise` | 只有 `ths_probe()` 做连通性探测 |
| StockDB | `stockdb` | 2019 起全量 | 2025-01 起全量 | 无 | `_from_stockdb` | 需本地服务 `127.0.0.1:7899`；冷启动约几十秒 |

### 2.2 单位与复权（隐式约定）

| 数据 | 单位 | 复权 | 来源 |
|---|---|---|---|
| `klines.volume` | 手 | 不复权（Tushare `daily` 原始） | tushare_source |
| `klines.amount` | 元（`amount*1000`，Tushare 是千元） | — | tushare_source |
| `stocks.volume` | 手 | — | tushare_source |
| `bt_daily.volume` | 股（回测里 `/100` 转手） | **qfq**（自动同步）/ **none**（脚本） | backtest / scripts |
| `bt_min.volume` | 股 | 同数据源 | StockDB |
| 各源返回 bars | `volume` 统一按“股”（东财 ×100、通达信 ×100） | 视参数 | datasources |

> ⚠️ **复权口径不统一**是回测的潜在坑：`backtest.sync_daily` 传 `fq="qfq"`，两个同步脚本传 `"none"`。同一 `bt_daily` 表里可能混有两种口径，影响涨停价判定与收益计算。

## 3. 连通性探测：`GET /api/datasources`

返回：

```json
{
  "order": ["local", "sina", "em"],
  "sources": [
    {"name": "local", "ok": true,
     "note": "日线 2019-01-02~2026-11-27 / 分钟 2025-01-02~2026-11-27"},
    {"name": "stockdb", "ok": false, "note": "未启动（手动同步时再开）"},
    {"name": "eastmoney", "ok": true, "note": "日线全历史；1m 仅最近 1 天"},
    {"name": "sina", "ok": true, "note": "日线≈4年；5/15/30/60 分钟仅近期"},
    {"name": "ths", "ok": true, "note": "总数 xxx，起始 xxx"},
    {"name": "tdx", "ok": false, "note": "未安装 pytdx（pip install pytdx）"}
  ]
}
```

探测实现会真实发请求：`stockdb` 拉茅台 1 根日线、`eastmoney` 拉 5 根日线、`sina` 拉 5 根、`ths` 请求 10jqka 页面、`tdx` 只检查包是否安装。

## 4. Tushare 同步（扫描数据）

入口：[app/tushare_source.py](../app/tushare_source.py)，被 `fetch_tushare.py`、scheduler、以及（原计划的）`/api/data/sync` 调用。

### 4.1 配置

```python
# app/config.py
TUSHARE_TOKEN = os.getenv("TUSHARE_TOKEN", _LOCAL)   # _LOCAL 来自 app/config_local.py
```

优先级：环境变量 > `app/config_local.py`（已 gitignore）。

### 4.2 流程

```
sync(days=130)
├─ 获取股票列表 _stock_basic(pro)
│    ├─ data/stock_basic.json 24h 内 → 直接读
│    ├─ pro.stock_basic(...) 成功 → 写缓存
│    └─ “频率超限” → 回退 _sina_basic()（新浪分页拉全 A，最多 80 页×100 条）
├─ 过滤主板：MAIN_PREFIXES = 600/601/603/605/000/001/002/003
├─ DELETE FROM klines                         # 全表清空
├─ 从今天往前逐日探测，直到凑够 days 个交易日（guard = days*4 上限）
│    pro.daily(trade_date=YYYYMMDD) → 只保留主板 → INSERT OR REPLACE klines
│    每天 sleep 0.35s；限频时 _retry 等 65s 重试 2 次
├─ pro.daily_basic(latest) → 换手/PE/PB/总市值/流通市值（失败则用列表里的值）
├─ DELETE FROM stocks + 重灌（名称/行业/市值/ST 标记）
├─ meta: trade_date=最新交易日, built_at=now
└─ strategy.scan_pools()                      # 顺手重建池1/池2/梯队
```

### 4.3 状态与限频

`STATUS = {running, progress(0-100), message, error, trade_date}`。

已知限制（写在 README 与 docs 里）：

- `stock_basic` / `trade_cal` 限频约 1 次/小时 → 限频时回退新浪列表，**行业字段可能为空**（显示“其他”）；
- 交易日不依赖 `trade_cal`，而是“从今天往前逐日调 `daily` 探测”；
- `sync()` 有 `_LOCK` 防重入，重复调用会**立即返回**（`scheduler.run_pool` 会轮询等待 `STATUS.running` 变 false，最长 900s）。

## 5. 同步脚本

| 脚本 | 用途 | 关键参数 |
|---|---|---|
| [fetch_tushare.py](../fetch_tushare.py) | CLI 调 `tushare_source.sync` | `--days 130` |
| [scripts/sync_history.py](../scripts/sync_history.py) | 用 `DATA_SOURCES` 路由把日线灌进 `bt_daily` | `--start 20190101`、`--end`、`--codes`、`--source auto/stockdb/em/tdx` |
| [scripts/sync_from_stockdb.py](../scripts/sync_from_stockdb.py) | 从 StockDB 同步 daily/minute/stocks | `daily --start --end`、`minute --mode pool/all --start --end`、`stocks` |

```bash
# 日线（全部主板，2019 起）
python scripts/sync_from_stockdb.py daily

# 分钟线（只补回测候选日，最省空间；all 为全市场）
python scripts/sync_from_stockdb.py minute --start 2025-01-01 --end 2026-11-27

# 全市场股票清单（含创业板/科创板/北交所）
python scripts/sync_from_stockdb.py stocks

# 不限数据源，走路由（自动 stockdb → em → tdx）
python scripts/sync_history.py --start 20190101
```

`sync_minute(mode="pool")` 会复用回测的 `_pools()` 逻辑，只抓「回测可能买入」的票，显著减少分钟数据量。

## 6. 定时任务

[scheduler.py](../app/scheduler.py)：

```python
SCHEDULE = {"pool": "08:00", "ladder_doji": "15:01"}
```

| 任务 | 时间 | 动作 |
|---|---|---|
| `pool` | 工作日 08:00 | `tushare_source.sync(130)` → 等同步真正结束 → `strategy.scan_pools()` → `market.backfill_ladder_seal(date)` → `strategy.scan_doji()` |
| `ladder_doji` | 工作日 15:01 | `market.clear_ladder_cache()` → `market.fetch_ladder(force=True)`（收盘涨停池落库）→ `strategy.scan_doji()` |

行为细节：

- 后台线程每 **20 秒**轮询一次系统时间，命中 `HH:MM` 且当天未跑过才执行；
- `_is_trading_day()` 只判断 `weekday() < 5`，**没有节假日日历**（法定节假日会照常跑，只是拿不到新数据）；
- 任务状态存 `STATE = {last, running, errors}`，可通过 `GET /api/scheduler/status` 查看；
- 日志同时 `print` 与追加到 `data/scheduler.log`；
- 手动触发：`POST /api/scheduler/run?job=pool|ladder_doji`（后台线程执行，立即返回）。

> ⚠️ 文档不一致：`run_pool` 的 docstring 写「20:00」，`start()` 的启动日志也写「20:00 首板选股池」，但 `SCHEDULE` 实际是 **08:00**。以常量为准。

## 7. 实时行情细节

### 7.1 指数与市场宽度（`market.fetch_market`）

- 一次请求 4 个指数：上证 `1.000001`、深证成指 `0.399001`、创业板指 `0.399006`、科创50 `1.000688`；
- 字段：`f2` 最新、`f3` 涨幅、`f4` 涨跌、`f6` 成交额、`f12` 代码、`f14` 名称、`f104/105/106` 涨/跌/平家数；
- 涨跌家数取**沪 + 深**加总（不含北交所）；
- 缓存 20s；接口失败重试 2 次（间隔 0.3s），仍失败则用本地梯队拼一个 `source: "local"` 的降级对象。

### 7.2 涨停池与梯队（`market.fetch_ladder`）

- 东财 `getTopicZTPool`，一次取 500 条，排序 `fbt:asc`（首封时间升序）；
- 字段映射：`lbc`→连板数、`zbc`→开板次数、`fbt`→首封（HHMMSS）、`zdp`→涨幅、`p`→价格（/1000）、`amount`/`fund`→亿、`hs`→换手、`hybk`→板块；
- 独立缓存 `_LADDER`（20s），与 `_CACHE` 分开，因此 15:01 刷新梯队不会影响盘中指数缓存；
- 落库策略见 [03-数据模型](03-data-model.md) 的 3.5 节。

### 7.3 新浪批量报价（`market._sina_quotes`）

- 每批 100 个代码，`Referer: finance.sina.com.cn`，GBK 解码；
- 返回 `{code: {open_pct, pct}}`；
- 失败后 60s 内直接返回 `{}`（熔断），避免拖慢页面。

### 7.4 龙虎榜（`market._fetch_dragon`）

- 东财 `RPT_DAILYBILLBOARD_DETAILSNEW`，按净买入排序取 40 条；
- 从今天往前最多找 5 天，取第一个有数据的日期；
- 前端展示前 20 条；`net/buy/sell/amount` 单位均为亿。

### 7.5 新闻（`news.fetch_news`）

- 主源：东财快讯 `getlist_102_ajaxResult_{limit}_1_.html`；
- 兜底：新浪 7×24 `zhibo/feed`（`zhibo_id=152`）；
- 重要词：`国家/国务院/央行/证监会/财政部/发改委/工信部/重磅/突发/降准/降息/利好`；
- 个股关联：先按 `(\d{6})\.(SH|SZ|BJ)` 正则匹配代码，再按名称（长度 ≥4、排除“中国/国家”开头）匹配，最多 5 只；
- 缓存 60s；`force=1` 强制刷新；`limit` 限制 1~100。

## 8. 覆盖范围与缺口（对照 `docs/DATA_SOURCES.md`）

| 需求 | 现状 | 缺口 |
|---|---|---|
| 日线 7 年全市场 | `bt_daily` 只有主板（约 3194 只），2019 起 | 创业板/科创板/北交所需另补 |
| 分钟 2 年 | `bt_min` 约 2601 只、398 万根（2025-01 ~ 2026-11） | 全市场 5400+ 只需按需补 |
| 分钟 2025 之前 | 所有免费源都没有 | 需付费数据 |
| 真实分笔 | 只有样例 `ticks` | 无数据源 |
| 集合竞价（9:25） | 用 9:30 首根分钟量近似 / 新浪盘中字段 | 无精确竞价快照 |
| 交易日历 | 无（靠逐日探测 + weekday 判断） | 节假日、临时休市 |

## 9. 与 StockDB 的关系（2026-11-29 已实际接入）

- **运行时**：只读项目本地 SQLite（`bt_daily`/`bt_min`/`klines`），不要求 StockDB 启动；
- **同步时**：才需要 `stockdb` 服务在 `127.0.0.1:7899`，SDK 从 `../stockdb/pybao/stock_sdk.py` 动态注入 `sys.path` 后 `import`；
- **默认路由**为 `local,sina,em`，`DATA_SOURCES=stockdb` 可临时切回；
- 2026-11-29 已按 [12-StockDB 接入](12-stockdb.md) 跑通全流程：22GB 数据 → `stocks`/`klines`/`bt_daily` → 池1 2175 / 池2 163 / 梯队 324，首封时间用 1 分钟线补到秒。

好处：面板/回测可离线跑；代价：日线与分钟数据的新鲜度取决于多久跑一次同步（`scripts/sync_stockdb.py` + `scripts/enrich_stockdb.py`）。
