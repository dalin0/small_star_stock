# 01 · 项目概览

## 1. 定位与目标

Small Star Stock 是一个**本地优先（local-first）的 A 股短线盯盘与复盘工具**，围绕三种形态组织功能：

| 形态 | 要解决的问题 | 项目里的体现 |
|---|---|---|
| **首板** | 哪些“还没涨停但形态好”的票，明天可能拉出首板？ | 池1（`first_board`）+ 首板选股池页 |
| **一进二** | 今天已经首板的票，明天谁能晋级二板？ | 池2（`yijiner`）+ 一进二选股池页 |
| **十字星首板** | 连跌之后出现红色十字星，1~2 日内会不会首板？ | 十字星待启动池 / 验证池 |

围绕这三件事，项目提供：盘后选池 → 盘中实时排序与买点 → 复盘总览（情绪周期/连板梯队/龙虎榜/笔记）→ 策略回测 → 个人交易留痕。

**明确不做的事**：不构成投资建议；不接券商实盘下单（README 提到后续可接 QMT/xtquant）；没有用户体系与鉴权。

## 2. 版本与命名

| 项 | 值 | 出处 |
|---|---|---|
| 仓库版本 | `version_0.01` | [README.md](../README.md#L5) |
| 备份快照 | `sell-version_0.01`、`snapshot-20261128` | `backups/` 目录名 |
| 数据库 meta 版本 | `1.0`（首次 seed 时写入） | [app/seed.py](../app/seed.py#L394) |
| 样例交易日 | `2026-11-26` | [app/seed.py](../app/seed.py#L9) 的 `TRADE_DATE` |

## 3. 技术栈

| 层 | 选型 | 说明 |
|---|---|---|
| Web 框架 | FastAPI ≥0.110 + uvicorn ≥0.27 | 同步函数路由为主；`lifespan` 里建库/灌样例/启调度 |
| 存储 | SQLite（标准库 `sqlite3`） | 单文件 `data/small_star.db`；每次查询新建连接；无 ORM |
| 计算 | pandas ≥2.0、numpy ≥1.24 | pandas 用于解析 Tushare 返回与周/月重采样；numpy 用于回测向量化特征 |
| 抓数 | requests ≥2.28 | 东财、新浪、同花顺探测 |
| 行情 | tushare ≥1.4；pytdx ≥1.72（可选） | Tushare 日线；pytdx 为可选通达信源 |
| 前端 | 原生 JS（无框架/无构建）+ ECharts 5（本地 vendored） | 单文件 `static/js/app.js`，hash 路由，模板字符串渲染 |
| 样式 | 单文件 `static/css/app.css` | 深色侧栏 + 浅色内容区 |

## 4. 入口与运行形态

```
启动：./run.sh  →  python3 -m uvicorn app.main:app --host 127.0.0.1 --port 8008
```

应用启动时（[app/main.py](../app/main.py#L24-L29) 的 `lifespan`）依次做三件事：

1. `db.init_db()`：建 11 张表（`CREATE TABLE IF NOT EXISTS`，另有 4 张在首次使用时懒建），并对 `ladder` 做 5 个列的 `ALTER TABLE` 兼容补列；
2. `backtest.init()`：建 `bt_daily` / `bt_min` 两张回测缓存表（2026-11-29 新增，修复「全新库访问首板池 500」）；
3. `seed.seed()`：**仅当 `stocks` 表为空**时灌入 56 只样例股票及其日线、分时、池、梯队、持仓、策略模板；
4. `scheduler.start()`：起一个 daemon 线程，每 20 秒检查是否到达 08:00 / 15:01。

前端 `static/index.html` 只做壳，`init()` 时请求 `/api/overview` 探活，然后按 hash 渲染 12 个页面。

## 5. 目录结构（带职责注释）

```
small_star_stock/
├── app/                          # 后端包
│   ├── main.py                   # FastAPI 应用：41 个路由 + 静态服务 + 少量合成数据工具
│   ├── db.py                     # SQLite schema 与 rows/one/run/executemany 四个访问函数
│   ├── seed.py                   # 首次启动的样例数据（56 只股票 + 120 根日线 + tick + 池 + 梯队）
│   ├── strategy.py               # 选股/排序/卖出信号/十字星（移植自 QMT 的 scan/rank/buy/sell_pool1）
│   ├── review.py                 # 复盘总览聚合：情绪分数、闸门、题材、龙虎榜兜底、笔记
│   ├── market.py                 # 东财实时（指数/涨跌家数/成交额/涨停池/龙虎榜）+ 新浪批量报价 + 缓存
│   ├── backtest.py               # 日线选池 + 1 分钟撮合的回测引擎（含 5 种选池模式）
│   ├── auction.py                # 9:25 竞价占比（竞价量/昨日成交量）
│   ├── mytrade.py                # 「我的操作」：买卖留痕 + 当日盘面特征快照 + FIFO 盈亏 + 收益曲线
│   ├── news.py                   # 财经快讯（东财主 / 新浪兜底）+ 个股关联 + 重要词标记
│   ├── scheduler.py              # 08:00 日线+选池、15:01 梯队+十字星；周末跳过
│   ├── tushare_source.py         # Tushare 日线/股票列表同步（限频回退新浪列表）
│   ├── stockdb_source.py         # StockDB 接入 + 多数据源路由（fetch_kline / source_status）
│   ├── datasources.py            # 各行情源适配：东财/通达信/同花顺(未启用)/新浪
│   ├── localkline.py             # 只读本地 bt_daily / bt_min，做周月与分钟聚合
│   ├── config.py                 # TUSHARE_TOKEN（env 优先，其次 config_local.py）
│   └── config.example.py         # 配置模板
├── static/
│   ├── index.html                # SPA 壳（侧栏/顶栏/toast/新闻弹窗容器）
│   ├── css/app.css               # 全站样式
│   └── js/
│       ├── app.js                # 全部页面与图表逻辑（1853 行）
│       └── vendor/echarts.min.js # 本地 ECharts，避免 CDN
├── data/                         # 运行期数据（多数已 gitignore）
│   ├── small_star.db             # 主库（首次启动生成，当前仓库内没有）
│   ├── backtest.json             # 最近一次回测结果落盘
│   ├── yijiner_open_vol.*        # 一进二开盘/竞价量样本研究（1200 条）
│   ├── yijiner_yj2.*             # 另一口径的样本研究（3979 条）
│   ├── 一进二_竞价量9万手.xlsx    # 上面的表格版
│   ├── csv/                      # CSV 导入导出目录（仅 .gitkeep 入库）
│   └── scheduler.log             # 调度日志（运行后生成）
├── scripts/
│   ├── sync_from_stockdb.py      # 手动从 StockDB 同步 daily / minute / stocks 到本地库
│   ├── sync_history.py           # 按多源路由把日线灌进 bt_daily
│   ├── sync_stockdb.py           # 【2026-11-29 新增】StockDB → stocks/klines/bt_daily + 重建池
│   └── enrich_stockdb.py         # 【2026-11-29 新增】用 1 分钟线补真实首封时间/炸板次数
├── backups/                      # 两次历史快照（backtest.py + strategies.json + 结果 + 策略核心文档）
├── docs/                         # 业务文档与截图（STRATEGY_CORE / STRATEGY_CARDS / MY_STYLE / DATA_SOURCES）
├── engineering-docs/             # ← 本套工程文档（与 docs/ 区分）
├── .venv/                        # 本机虚拟环境（2026-11-29 建，已加入 .gitignore）
├── fetch_tushare.py              # 命令行同步入口（--days）
├── run.sh                        # uvicorn 启动脚本
├── requirements.txt
├── .env.example
└── .gitignore
```

## 6. 代码规模（按行数）

| 文件 | 行数 | 说明 |
|---|---|---|
| [static/js/app.js](../static/js/app.js) | 1853 | 前端全部逻辑，单文件 |
| [app/main.py](../app/main.py) | 744 | 路由与返回结构组装 |
| [app/backtest.py](../app/backtest.py) | 591 | 最复杂的业务模块 |
| [app/market.py](../app/market.py) | 407 | 实时行情与缓存 |
| [app/strategy.py](../app/strategy.py) | 395 | 策略核心 |
| [app/seed.py](../app/seed.py) | 394 | 样例数据生成器 |
| [app/mytrade.py](../app/mytrade.py) | 281 | 个人交易记录 |
| 其余 9 个模块 | ≈1.4k | db/review/tushare/news/scheduler/datasources/localkline/stockdb_source/auction |
| **后端与脚本合计** | **≈4.5k** | Python |

结论：这是一个**单人可通读**的中小型项目，复杂度集中在 `backtest.py` 与 `app.js` 两个文件。

## 7. 依赖与外部系统

```
requirements.txt
  fastapi>=0.110, uvicorn>=0.27, pandas>=2.0, numpy>=1.24, requests>=2.28, tushare>=1.4
  pytdx>=1.72   # 通达信行情（可选，未安装也可运行）
```

外部依赖（运行期，均为 HTTP，失败会降级而非崩溃）：

| 系统 | 地址 | 用途 | 是否必需 |
|---|---|---|---|
| 东方财富 push2 | `push2.eastmoney.com` | 指数、涨跌家数、成交额 | 否（失败回退样例/本地梯队） |
| 东方财富涨停池 | `push2ex.eastmoney.com` | 真实连板梯队、历史首封秒 | 否 |
| 东方财富龙虎榜 | `datacenter-web.eastmoney.com` | 净买入 | 否 |
| 东方财富快讯 | `newsapi.eastmoney.com` | 新闻 | 否 |
| 新浪行情 | `hq.sinajs.cn` | 批量实时报价、竞价量 | 否 |
| Tushare | `api.tushare.pro` | 日线、股票列表/估值 | 同步时需要 token |
| StockDB | `127.0.0.1:7899` | 历史日线/分钟（手动同步） | 否 |

## 8. 快速上手（3 步）

```bash
cd small_star_stock
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
./run.sh                      # → http://127.0.0.1:8008
```

- **不配任何 token 也能启动**：首启会灌 56 只样例数据，所有页面都有内容，实时区块失败时走样例/本地兜底。
- 要接真实数据：配置 `TUSHARE_TOKEN`（见 [09-运行与运维](09-operations.md)），再执行 `python3 fetch_tushare.py --days 130`。
- Windows 下 `run.sh` 不可直接用，等价的命令见 [09-运行与运维](09-operations.md) 的 2.2 节。

## 9. 与 `docs/` 目录的关系

`docs/` 是**业务侧文档**（策略核心基线、策略卡、我的操作模式、数据源清单），随代码一起版本化；`engineering-docs/` 是**工程侧文档**（本套，讲代码与运行，不讲买卖决策）。

两者有重叠（策略阈值、数据源），已知存在**数值漂移**：例如 `docs/STRATEGY_CARDS.md` 的基线写 +6307.64%，而 `data/backtest.json` 最近一次落盘是 +3428.16%（`yj_ratio` 模式）。阅读时请以「代码 + 最近一次结果文件」为准，详见 [06-回测系统](06-backtest.md#6-历史结果快照)。
