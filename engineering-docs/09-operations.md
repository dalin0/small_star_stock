# 09 · 运行与运维

## 1. 环境要求

| 项 | 要求 | 说明 |
|---|---|---|
| Python | 3.10+（建议 3.11） | 代码用了 `dict` 合并运算、f-string、`datetime.date.fromisoformat` |
| 依赖 | 见 [requirements.txt](../requirements.txt) | `pytdx` 可选，不装也能跑（`/api/datasources` 会标注未安装） |
| 操作系统 | Linux / macOS / Windows | `run.sh` 是 bash 脚本；Windows 用命令行等价替代 |
| 磁盘 | 建议 ≥10 GB 空闲 | `bt_min` 两年分钟线可达数 GB（文档记录约 398 万根） |
| 网络 | 能访问东财/新浪/Tushare | 离线也能启动，只是实时区块为空/样例 |

## 2. 安装与启动

### 2.1 Linux / macOS

```bash
cd small_star_stock
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

./run.sh
# 等价于：python3 -m uvicorn app.main:app --host 127.0.0.1 --port 8008
```

### 2.2 Windows

`run.sh` 需要 bash，最省事的做法是直接调 uvicorn：

```powershell
cd D:\00My\MakeMoney\small_star_stock
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt

python -m uvicorn app.main:app --host 127.0.0.1 --port 8008
# 浏览器打开 http://127.0.0.1:8008
```

### 2.3 首次启动会发生什么

1. 创建 `data/small_star.db`（11 张业务表 + `bt_daily`/`bt_min` 两张回测缓存表）；
2. `seed()` 灌入 **56 只样例股票**、每只 120 根日线（2026-11-26 往前）、40 条 tick、池1/池2、涨停梯队、3 条持仓、4 条策略模板；
3. 启动调度线程；
4. 页面即可看到完整内容（行情区块若外网失败会显示样例/index 写死值）。

> 样例数据只用于演示，**不是真实行情**；接真实数据请先配 token 并跑 Tushare 同步。

## 3. 配置 Tushare Token

[app/config.py](../app/config.py) 的读取顺序：

```python
try:
    from .config_local import TUSHARE_TOKEN as _LOCAL
except Exception:
    _LOCAL = ""
TUSHARE_TOKEN = os.getenv("TUSHARE_TOKEN", _LOCAL)
```

两种方式：

**方式一：本地配置文件（推荐）**

```bash
cp app/config.example.py app/config_local.py
# 编辑 app/config_local.py：TUSHARE_TOKEN = "你的token"
```

**方式二：环境变量**

```bash
export TUSHARE_TOKEN=你的token        # Windows: $env:TUSHARE_TOKEN="..."
```

> ⚠️ **`.env` 不会被自动加载**：`.env.example` 写着“复制为 .env 或直接 export”，但代码里没有 `python-dotenv`，也没有读取 `.env` 的逻辑。放在 `.env` 里的 token **不生效**，必须用上面两种方式之一。

## 4. 同步真实数据

```bash
# 扫描用日线（写 klines/stocks/meta，并自动重建池与梯队）
python fetch_tushare.py --days 130

# 【无 token 的推荐路径】从本地 StockDB 灌入全市场主板数据
python scripts/sync_stockdb.py --start 20241201 --scan
python scripts/enrich_stockdb.py      # 用 1 分钟线补真实首封时间/炸板次数

# 回测用日线（写 bt_daily）
python scripts/sync_history.py --start 20190101
#   或从 StockDB（需 127.0.0.1:7899 服务）
python scripts/sync_from_stockdb.py daily

# 回测用分钟线（写 bt_min，建议只补候选日）
python scripts/sync_from_stockdb.py minute --start 2025-01-01 --end 2026-11-27

# 全市场股票清单
python scripts/sync_from_stockdb.py stocks
```

> StockDB 的下载、授权、同步与踩坑见 [12-StockDB 接入](12-stockdb.md)。
> 页面顶栏「同步数据」现在可直接用（2026-11-29 起）：后台调用 `scripts/sync_stockdb.py`，约 30 秒，需 `../stockdb/stockdb.exe` 已在 7899 运行；未启动时右上角会提示启动命令。

## 5. 数据文件与备份

| 文件 | 是否入库 | 重要性 | 说明 |
|---|---|---|---|
| `data/small_star.db` | 否 | ★★★ | 全部业务数据（含 `bt_daily`/`bt_min` 回测缓存） |
| `data/backtest.json` | 是 | ★★ | 最近一次回测结果 |
| `data/stock_basic.json` | 否 | ★ | 股票列表缓存（24h 过期） |
| `data/scheduler.log` | 否 | ★ | 调度日志（排查定时任务用） |
| `data/yijiner_*`、`data/一进二_*.xlsx` | 否 | — | 研究导出，可重生成 |

**备份**：

```bash
# 停服务后直接拷走即可（SQLite 单文件）
cp data/small_star.db  backup/small_star_$(date +%Y%m%d).db
```

**重置演示数据**：

```bash
# ⚠️ 会同时丢掉 bt_daily / bt_min（同一个 db 文件）
rm data/small_star.db
# 重启后自动重新 seed
```

> 想只重置“业务数据”而保留回测缓存，请手动逐表 `DELETE`（`stocks/pool/ladder/positions/strategies/review_notes`），而不是删库。

## 6. 健康检查

```bash
curl http://127.0.0.1:8008/api/overview        # 服务是否活着、交易日、计数
curl http://127.0.0.1:8008/api/datasources     # 各数据源连通性
curl http://127.0.0.1:8008/api/scheduler/status# 定时任务状态与日志路径
curl http://127.0.0.1:8008/api/backtest/window # 回测数据准备情况
```

`/api/scheduler/status` 的返回里重点看：

- `started`：调度线程是否起来；
- `last.pool` / `last.ladder_doji`：最近一次成功时间（重启后为空）；
- `errors`：最近一次错误信息；
- `log`：日志文件绝对路径。

## 7. 定时任务运维

| 现象 | 原因 | 处理 |
|---|---|---|
| 到点没跑 | 服务在该时刻没运行，或恰好错过 `HH:MM`（轮询 20s，但只匹配分钟字符串） | 手动补跑：`curl -X POST 'http://127.0.0.1:8008/api/scheduler/run?job=pool'` |
| 周末不更新 | 设计如此（`weekday()<5`） | 正常 |
| 节假日仍在跑 | 无节假日日历 | 忽略或自行加日历 |
| `errors.pool` 有“日线同步失败” | Tushare token 无效/超额/网络 | 看 `data/scheduler.log` 与 `tushare_source.STATUS` |
| `last` 重启就清空 | 状态只在内存 | 以日志为准 |
| 时间不对 | 用服务器本地时区（`datetime.now()`），无时区处理 | 保证机器时区为 Asia/Shanghai |

## 8. 故障排查表

> 2026-11-29 从零启动时的完整问题记录（现象 → 原因 → 解决 → 验证）见 [13-启动与联调踩坑记录](13-startup-troubleshooting.md)，本表是日常速查版。

| 症状 | 可能原因 | 排查/解决 |
|---|---|---|
| 打不开页面 | 端口占用 / 未启动 | `netstat -ano | findstr 8008`；换端口 `--port 8009` |
| 页面能开但全空 | `seed` 失败（如 db 只读、磁盘满） | 看启动日志；确认 `data/` 可写 |
| 点「同步数据」报错 503 | StockDB 未启动 | 先运行 `../stockdb/stockdb.exe`；或改用 `python scripts/sync_stockdb.py --start 20241201 --scan` |
| 点「重新扫描」报错 | 扫描正在进行/数据为空 | 等几秒重试；或 `POST /api/scheduler/run?job=pool` |
| 涨幅/开盘涨幅全是 `--` | 新浪接口被墙/熔断（60s） | 等 1 分钟或检查网络；不影响其他区块 |
| 涨停梯队是旧日期 | 东财涨停池拿不到，回退 `ladder` 表 | 收盘后 `POST /api/ladder/refresh` |
| 行业字段大量“其他” | `stock_basic` 限频，回退新浪列表（无行业） | 等限频恢复后删 `data/stock_basic.json` 再同步 |
| 回测第一跑很慢 | 自动 `sync_daily`（只从 2026-01-01 起，约 3 分钟） | 耐心等；或先用 `scripts/sync_history.py` 预灌 |
| 回测 0 笔 | 区间太短/无数据/所选模式无候选 | 检查 `/api/backtest/window`、`minute_misses` |
| 回测结果与文档差很多 | 模式/区间/数据版本不同 | 对照 [06-回测系统](06-backtest.md#6-历史结果快照) |
| 图表空白 | `echarts.min.js` 缺失或 JS 报错 | F12 Console；确认 vendor 文件存在 |
| 改了前端没生效 | 浏览器缓存 + `?v=` 未更新 | 改 `index.html` 的版本号并强刷 |
| `tushare` 报“频率超限” | 免费/低积分账号限频 | 等 1 小时；`stock_basic` 自动回退新浪 |
| Windows 下 `./run.sh` 失败 | 需要 bash | 用 `python -m uvicorn ...` |
| 中文乱码（终端） | Windows 控制台编码 | `chcp 65001` 或 `PYTHONIOENCODING=utf-8` |
| 定时任务重复执行 | 多进程/多实例同时跑 | 只保留一个 uvicorn 实例（scheduler 无分布式锁） |

## 9. 部署注意

- **只监听 127.0.0.1**：项目无鉴权、CORS 全开，暴露公网等于把数据库写权限交出去；
- **单进程**：`uvicorn` 默认 1 worker；不要开 `--workers >1`，否则调度任务会重复、`_CACHE`/`STATUS` 各自独立；
- **不要用 `--reload` 生产运行**（会重复启动调度线程）；
- **数据目录**：`data/` 必须可写；`config_local.py` 与 `.env` 已在 `.gitignore` 中；
- **升级代码**：直接覆盖 `app/` 与 `static/`，`init_db()` 会做 `ladder` 的补列；其他表结构变更需要手工迁移；
- **迁移到新机器**：拷贝整个目录 + `data/small_star.db` 即可（无外部服务依赖）。

## 10. 日志

| 日志 | 位置 | 内容 |
|---|---|---|
| 应用日志 | stdout（uvicorn 控制台） | 请求日志、异常栈、`scheduler` 的 `print` |
| 调度日志 | `data/scheduler.log` | 每次任务开始/完成/失败、跳过原因 |
| 回测进度 | 内存 `backtest.STATUS` + 接口 | `msg/progress/error`，完成后无日志文件（只有结果 json） |

日志没有轮转，长期运行需自行清理或接 `logrotate`。
