# 12 · 接入 StockDB（真实数据）

> 本文记录 2026-11-29 实际跑通的一条链路：**从零下载 StockDB → 设备授权 → 同步 22GB 数据 → 灌进项目 SQLite → 重建选股池**。
> 相关脚本：[scripts/sync_stockdb.py](../scripts/sync_stockdb.py)、[scripts/enrich_stockdb.py](../scripts/enrich_stockdb.py)。

## 1. 为什么需要它

项目运行时只读本地 SQLite（`stocks` / `klines` / `bt_daily` / `bt_min`）。没有数据时：

- 选股池、梯队、K 线全是 `seed()` 的 56 只样例；
- `bt_daily` / `bt_min` 为空 → 回测 0 笔；
- Tushare 路线需要 token，东财/新浪只能补日线和近期 5m。

StockDB（作者原来的数据底座）能一次给出**2000 年至今的日线 + 2025 年起的 1 分钟线 + 申万行业/概念板块**，正好补上这个缺口。

## 2. 它是什么

| 项 | 内容 |
|---|---|
| 上游仓库 | https://github.com/hello245m/free-stockdb （README 里也叫 LGDB） |
| 版本 | `v0.3.5 more-power`（Release tag：`测试版本0.3.5`） |
| 发行包 | `free-stockdb-windows-v0.3.5-more-power.zip`，约 **4.3MB**（只是引擎，不含数据） |
| 组件 | `stockdb.exe`（数据库服务）、`数据更新.exe`（同步器）、`pybao/stock_sdk.py`（Python SDK）、`stockdb.conf`、`sync_url.txt` |
| 数据 | 日线 2000 起、1/5/15/30/60 分钟 2025 起、7000+ 标的、前/后复权、申万三级 + 1300+ 概念板块 |
| 磁盘 | 全量约 **22GB**（本次实测 22055MB） |
| 端口 | 127.0.0.1:7899 |

### 2.1 为什么和本项目无缝

`pybao/stock_sdk.py` 里的 `StockDBClient` 正是 [app/stockdb_source.py](../app/stockdb_source.py) 期望的 SDK：

```python
c.get_data(code6, start=..., end=..., frequency=..., limit=..., desc=True, fq=fq)
c.rd.vals("日k", prefix, today)
```

项目通过 `STOCKDB_PYBAO = ../stockdb/pybao` 把它加入 `sys.path`，因此**只要把发行包解压到 `small_star_stock/../stockdb`**，代码无需改动即可识别。

## 3. 获取与安装（实战步骤）

```powershell
# 1) GitHub 直连被墙时用镜像（本次 ghfast.top 可用）
$gh = 'https://ghfast.top/https://github.com/hello245m/free-stockdb/releases/download/%E6%B5%8B%E8%AF%95%E7%89%88%E6%9C%AC0.3.5'
curl.exe -sL -o stockdb.zip "$gh/free-stockdb-windows-v0.3.5-more-power.zip"
curl.exe -sL -o stockdb.SHA256.txt "$gh/free-stockdb-windows-v0.3.5-more-power.SHA256.txt"

# 2) 校验（务必做）
Get-FileHash stockdb.zip -Algorithm SHA256
# 期望 f7d32d2e…a1afd（见 SHA256.txt）

# 3) 解压到项目同级目录 ../stockdb，并把包内的 stockdb/ 摊平
Expand-Archive stockdb.zip -DestinationPath .\pkg
Move-Item .\pkg\stockdb\* .\
```

最终目录应为：

```
D:\00My\MakeMoney\
├── small_star_stock\
└── stockdb\
    ├── pybao\stock_sdk.py      ← 项目 import 的目标
    ├── stockdb.exe
    ├── 数据更新.exe
    ├── stockdb.conf            ← 7899
    └── sync_url.txt            ← 数据镜像
```

## 4. 设备授权（必须人工）

首次运行 `数据更新.exe` 会停在授权失败：

> 未初始化验证，请双击 stockdb 主程序或前往 `https://a.123128.xyz`
> error: auth failed，状态：授权失败
> ID: `<设备ID>`

设备 ID 写在 `stockdb/data/.node_id`。打开

```
https://a.123128.xyz/verify?id=<设备ID>
```

按页面提示（填 ID / 微信昵称 → 扫码）完成一次授权，之后 `数据更新.exe` 显示 **状态:有效**。该步骤涉及微信账号，只能由使用者本人完成。

## 5. 同步数据

```powershell
# 双击运行；支持中断后重跑续传，也可带 -run HH:MM:SS 定时
.\stockdb\数据更新.exe
```

实测：22GB / 18.7MB/s ≈ **11 分钟**，界面显示进度 `n/680 文件` 与百分比。完成后数据落在 `stockdb/data/`（LevelDB 分片 `.ldb`）。

## 6. 启动服务并接入项目

```powershell
# 1) 启动数据库（无窗口，监听 7899）
Start-Process .\stockdb\stockdb.exe -WorkingDirectory .\stockdb

# 2) 把股票清单 + 日线写进项目库（stocks / klines / bt_daily），并重建选股池
python scripts/sync_stockdb.py --start 20241201 --scan

# 3) 用 1 分钟线反推真实「首封时间 / 炸板次数」，回填梯队价量
python scripts/enrich_stockdb.py
```

### 6.1 `scripts/sync_stockdb.py`

| 参数 | 作用 |
|---|---|
| `--start` / `--end` | 日线区间（默认 20241201 ~ 20991231） |
| `--limit N` | 只处理前 N 只，试跑用 |
| `--scan` | 写完后调用 `strategy.scan_pools()` 重建池1/池2/梯队 |
| `--skip-bt` | 不写 `bt_daily` |
| `--all-boards` | 包含创业板/科创板/北交所（默认只主板，见第 8 节） |

写入内容：

- `klines(period='1d')`：扫描用，`volume` 统一为**手**（StockDB 是股，脚本 /100）；
- `bt_daily`：回测用，`volume` 保持**股**（与 `backtest` 的 `/100` 口径一致）；
- `stocks`：代码/名称/市场/申万一级/ST/价量/换手/PE/PB/总市值/流通市值；
- `meta`：`trade_date`（最新交易日 YYYYMMDD）、`built_at`。

### 6.2 `scripts/enrich_stockdb.py`

对 `ladder` + 池2 的涨停股，逐只取当日 1 分钟线：

```
涨停价 = round(昨收 × 1.1, 2)
首封   = 第一根 close >= 涨停价 - 0.005 的分钟（HH:MM:SS）
炸板   = 首封之后「跌回下方再封回」的次数
```

并回填 `ladder` 的 `gain / price / amount / turnover`。

## 7. 本次实测结果

| 项 | 数值 |
|---|---|
| 同步股票 | 3198 只（主板） |
| 日线 | 1,527,437 根（2024-12-02 ~ 2026-11-27） |
| 耗时 | 全量同步约 25~46 秒 |
| 池1（首板候选） | 2175 只 |
| 池2（一进二候选） | 163 只 |
| 涨停梯队 | 324 只，最高 6 板，板块 25 个 |
| 真实首封 | 324/324 补到秒；池2 163/163 |
| 炸板分布 | 0 次 146、1~2 次 120、3+ 次 58 |
| 面板验证 | `/api/overview`、`/api/pool/*`、`/api/rank/live`、`/api/ladder`、`/api/kline` 均 200 |

## 8. 数据范围：为什么只灌主板

`strategy` 的涨停判定写死 **10%**（`LIMIT_RATIO = 0.10`）。全市场灌入会把：

- 创业板/科创板（20% 涨停）里涨幅 10%~19% 的票误判为涨停；
- 北交所（30%）同理。

实测全市场 5539 只时：`pct>=9.8` 的 3xx/688 有 1010 只，而真正 20% 涨停只有 109 只 → 池2 虚增到 704、梯队虚增到 1403。

因此脚本默认只同步 **主板**（600/601/603/605/000/001/002/003），与 `tushare_source.MAIN_PREFIXES` 和 [docs/DATA_SOURCES.md](../docs/DATA_SOURCES.md) 的口径一致。若要用 `--all-boards`，请先把 `strategy` 与 `backtest` 的涨停幅度改成按板块（参考 `mytrade._limit_pct`：ST 5% / 300·301·688 20% / 8·4·92 30% / 其余 10%）。

## 9. 踩过的坑

| 坑 | 现象 | 处理 |
|---|---|---|
| SDK `start` 单传 | `get_data(code, start="20250101")` 返回 0 行 | 必须同时传 `end`（SDK 把「只有 start」当成精确单日查询） |
| `rd.get("股票代码")` | 直接迭代得到字符串 | 用 `.do()` 取 dict（键为 `0/3/6/8/9/...` 前缀） |
| 首次授权 | `数据更新.exe` 停在“授权失败” | 见第 4 节，需人工扫码 |
| 镜像 | `ah.123128.xyz` 根路径只回 `ok! connected` | 私有协议，别手搓 curl，直接用 `数据更新.exe` |
| 旧 seed 池残留 | 接口返回 21 只样例（`2026-11-26` 排在 `20261127` 之前） | 灌数后删除非当前交易日的 `pool` / `ladder` 行 |
| 编码 | 控制台中文乱码 | 只是 GBK 控制台显示问题；入库前用码点校验（`平安银行` = 5e73 5b89 94f6 884c） |
| `stockdb.exe` 启动早于数据 | `log.txt` 报 `open leveldb failed: ./data: does not exist` | 先同步数据再启动；已启动则重启 |
| 端口占用 | 7899 被占 | `Get-NetTCPConnection -LocalPort 7899`，必要时改 `stockdb.conf` |

## 10. 还没做的

| 项 | 说明 |
|---|---|
| `bt_min` 分钟数据 | 回测需要。可用 `python scripts/sync_from_stockdb.py minute --mode pool --start ... --end ...`，但池1 很大（2000+ 只/日），两三个月的数据量即可达千万行，需单独安排 |
| `ladder.fund`（封单） | StockDB 不提供盘口封单，梯队里显示 0 亿；只有东财实时涨停池能给出 |
| 一进二竞价占比 | 需要 9:25 快照；StockDB 的分钟线从 09:30 开始，仍只能用首根近似（见 [05-策略](05-strategy.md#10-竞价占比925-集合竞价)） |
| 实时行情 | 仍走东财/新浪，StockDB 只服务历史 |
| 创业板/科创板 | 见第 8 节，需先改成按板块的涨跌幅 |
