# 13 · 启动与联调踩坑记录

> 记录 2026-11-29 第一次把项目跑起来、接上真实数据、再优化交互的全过程。
> 每条都按「现象 → 原因 → 解决 → 验证」写，方便下次换机器时照着走。
> 环境：Windows + 无系统 Python + 无 Tushare token + 后来接入了本地 StockDB。

## 0. 时间线

| 阶段 | 做了什么 | 结果 |
|---|---|---|
| 1 | 读代码、生成工程文档 | 完成 |
| 2 | 启动项目 | 卡在「没有 Python」→ 用 DSH 自带解释器 |
| 3 | 首次访问页面 | 首板池 500、持仓 -100% → 修两处代码 |
| 4 | 接真实数据 | 下载 StockDB 22GB、授权、灌库 → 3198 只真实数据 |
| 5 | 优化按钮反馈 | toast + loading + 补 3 个接口 |

---

## 1. 环境与权限

### 1.1 shell 命令全部失败：workspace grant failed

**现象**：任何 `pwsh` 命令都返回

```
sandbox-local: windows-acl workspace grant failed: Win32Error: SetNamedSecurityInfoW failed (Win32 5):
grantWrite(D:\00My\MakeMoney)
```

命令根本没执行。文件读写（read/write 工具）却是正常的。

**原因**：DSH 的 Windows 沙箱在会话开始时尝试给工作区根目录加写权限，当前用户没有修改该目录 ACL 的权限（Win32 5 = 拒绝访问），沙箱初始化直接失败。

**解决**：

- 临时：需要跑命令时带 `sandbox_permissions: danger-full-access`（每次会弹一次确认）；
- 彻底：用 `diagnose-windows-sandbox-acl` 技能里的脚本一次性修复工作区权限（本机最终是走「按需提权」）。

**验证**：提权后 `Get-ChildItem`、`python -V`、`curl` 均正常。

> 这是环境问题，不是项目缺陷。换一台权限正常的机器不会遇到。

### 1.2 本机没有 Python

**现象**：

```powershell
> python -V
（无输出，退出码 9009）
> Get-Command python
C:\Users\<用户名>\AppData\Local\Microsoft\WindowsApps\python.exe
```

**原因**：这是 Windows Store 的占位程序，并未真正安装 Python。

**解决**：用 DSH 运行时自带的 Python 3.12 建虚拟环境：

```powershell
$py = 'C:\Users\<用户名>\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe'
& $py -m venv .venv
& .\.venv\Scripts\python.exe -m pip install fastapi "uvicorn[standard]" pandas numpy requests tushare six
```

**验证**：`& .\.venv\Scripts\python.exe -V` → `Python 3.12.14`。

### 1.3 tushare 导入报错：No module named 'six'

**现象**：依赖装完，`import tushare` 仍失败：

```
File "...\tushare\trader\trader.py", line 10, in <module>
    import six
ModuleNotFoundError: No module named 'six'
```

**原因**：`tushare` 的 `setup.py` 没有声明 `six` 依赖（老包遗留问题）。

**解决**：`pip install six`。

**验证**：`import fastapi, uvicorn, pandas, numpy, requests, tushare` 全部通过。

### 1.4 pandas 版本口径

**现象**：实际装到 pandas 3.1.1；`requirements.txt` 只写 `pandas>=2.0`。

**原因**：`main._resample` 用了 `df.resample("ME")`，而 `"ME"` 是 pandas **2.2** 才有的别名；2.0/2.1 会抛 `ValueError: Invalid frequency: ME`。

**解决**：本机 3.1.1 正常；若要兼容低版本，见 [10-已知问题](10-known-issues.md) 的 P2-14（建议把依赖下限提到 `pandas>=2.2`）。

---

## 2. 第一次启动

启动方式（Windows）：

```powershell
cd D:\00My\MakeMoney\small_star_stock
& .\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8008
```

`lifespan` 会依次：`db.init_db()` → `backtest.init()` → `seed.seed()` → `scheduler.start()`。
首次启动自动建库 `data/small_star.db` 并灌 56 只样例股票。

### 2.1 首板池 / 一进二池 500：no such table: bt_daily

**现象**：`GET /api/pool/first-board` 返回 500，服务端栈：

```
File "...\app\main.py", line 184, in pool_first_board
    codes, (db.one("SELECT MAX(trade_date) d FROM bt_daily") or {}).get("d") or "", allow_live=False)
sqlite3.OperationalError: no such table: bt_daily
```

**原因**：这两个接口要读 `bt_daily` 取竞价占比的基准日，但 `bt_daily`/`bt_min` 只在 `backtest.init()`（跑回测或访问回测接口时）才创建；全新库没有。

**解决**：在 `app/main.py` 的 `lifespan` 里、`db.init_db()` 之后加一行：

```python
backtest.init()   # 首板池/一进二池会读 bt_daily、bt_min，全新库需先建表
```

**验证**：删库重启后，`/api/pool/first-board` 与 `/api/pool/yijiner` 均 200。

### 2.2 持仓页显示 -100%

**现象**：持仓总资产 0、总盈亏 -99160、-100%。

**原因**：`GET /api/positions` 每次请求都先 `DELETE FROM positions`，再写死一只 `603608.SH`（6700 股 @14.80）；而这只票不在 `stocks` 表里，`price` 取到 0 → 市值 0 → 全亏。同时它还覆盖了 `seed()` 给的 3 条持仓。

**解决**：删掉 `DELETE`/`INSERT`，改成只读查询：

```python
@app.get("/api/positions")
def positions():
    rows = db.rows("SELECT p.code,p.volume,p.available,p.cost,s.name,s.sector,s.price,s.turnover "
                   "FROM positions p LEFT JOIN stocks s ON s.code=p.code")
```

并清空演示持仓（`DELETE FROM positions`），避免真实行情下出现虚假盈亏。

**验证**：页面显示 3 条样例持仓（+16.25%）；接真实数据后改为空仓状态。

### 2.3 页面能开但数据很少

**现象**：只有 56 只股票、池1 21 只。

**原因**：这就是 `seed()` 的样例数据，不是 bug；接真实数据前只能这样。

**解决**：见第 3 节。

### 2.4 端口占用 / 重启

```powershell
Get-NetTCPConnection -LocalPort 8008 -State Listen
# 有占用就杀掉进程再起
Stop-Process -Id <pid> -Force
```

本次为了加载代码改动重启过 3 次；重启后 `scheduler.STATE`（上次执行时间）会清空，属正常。

---

## 3. 接入 StockDB（真实数据）

完整安装/授权/同步步骤已单独写在 [12-StockDB 接入](12-stockdb.md)，这里只记踩过的坑。

### 3.1 GitHub 直连被墙

**现象**：`Invoke-WebRequest` 下载 Release 报「无法连接到远程服务器」；`curl https://github.com` 12 秒超时（`000`）。

**原因**：shell 没有代理，`github.com` 不可达；而 DSH 自带的 web 工具有出口代理，所以 `raw.githubusercontent.com` / `api.github.com` 能通。

**解决**：用镜像下载（本次 `ghfast.top`、`gh-proxy.com` 可用）：

```powershell
$gh = 'https://ghfast.top/https://github.com/hello245m/free-stockdb/releases/download/%E6%B5%8B%E8%AF%95%E7%89%88%E6%9C%AC0.3.5'
curl.exe -sL -o stockdb.zip "$gh/free-stockdb-windows-v0.3.5-more-power.zip"
```

**验证**：SHA256 与官方 `.SHA256.txt` 一致（`f7d32d2e…a1afd`）。

### 3.2 数据更新.exe 授权失败

**现象**：

```
正在验证设备状态...
未初始化验证,请双击stockdb主程序或前往: https://a.123128.xyz
error: auth failed, 状态:授权失败
```

**原因**：StockDB 的数据同步按设备 ID 授权（`stockdb/data/.node_id`），需人工在网页完成验证。

**解决**：打开 `https://a.123128.xyz/verify?id=<设备ID>`，按提示（设备 ID / 微信昵称 / 扫码）完成授权；之后更新器显示 **状态:有效**。

**验证**：`数据更新.exe` 开始下载，`n/680`、`22055.3M`、`18.7M/s`。

### 3.3 镜像根路径只回 ok! connected

**现象**：`curl http://ah.123128.xyz/` 返回 13 字节的 `ok! connected`，`/manifest.txt` 全部 404。

**原因**：这是私有同步协议，不是静态文件目录，无法用 curl 直接拉数据。

**解决**：不要手搓下载，直接用官方 `数据更新.exe`。

### 3.4 SDK 只传 start 会返回 0 行

**现象**：

```python
c.get_data("600633", start="20250101", frequency="1d")   # -> []
c.get_data("600633", start="20261101", end="20261127")   # -> 20 行
```

**原因**：`_build_time_query` 里「只有 start、没有 end」会被当成**单日点查询**，查的是 2025-01-01 那天（休市）。

**解决**：**始终同时传 `start` 和 `end`**（`end` 可以给 `"20991231"`）。`scripts/sync_stockdb.py` 已按此实现。

### 3.5 股票代码表不能直接迭代

**现象**：`rd.get("股票代码")` 迭代得到字符 `'M','i','s','s'...`。

**原因**：返回的是 `QueryResult`，需要物化。

**解决**：`.do()` 取 dict（键是 `0/3/6/8/9` 前缀）：

```python
by_prefix = client.rd.get("股票代码").do()
```

### 3.6 全市场灌入导致涨停误判

**现象**：全市场 5539 只灌入后，池2 变成 704 只、梯队 1403 只。

**原因**：`strategy` 的涨停判定写死 10%。创业板/科创板是 20%、北交所 30%，涨幅 10%~19% 的票被误判为涨停（实测 3xx/688 有 1010 只涨幅 ≥9.8，真涨停只有 109 只）。

**解决**：同步脚本默认只灌**主板**（600/601/603/605/000/001/002/003），与 Tushare 的 `MAIN_PREFIXES` 一致：

```powershell
python scripts/sync_stockdb.py --start 20241201 --scan
```

**验证**：3198 只、池1 2175、池2 163、梯队 324（最高 6 板）。

> 想让创业板/科创板也正确，需要先把 `strategy`/`backtest` 的涨停幅度改成按板块，再用 `--all-boards`。

### 3.7 seed 旧池抢在真实池前面

**现象**：灌完真实数据，接口仍返回 21 只样例。

**原因**：`_prev_pool_date()` 取 `MAX(trade_date) < 当前交易日`，seed 的 `2026-11-26`（带横线）字典序小于 `20261127`，被选中。

**解决**：灌数后清理非当前交易日的池与梯队：

```sql
DELETE FROM pool   WHERE trade_date <> '20261127';
DELETE FROM ladder WHERE trade_date <> '20261127';
```

### 3.8 控制台中文乱码

**现象**：打印股票名显示 `�����Ļ�`。

**原因**：只是 GBK 控制台显示问题，数据本身没坏。

**解决**：用码点校验，例如「平安银行」应为 `5e73 5b89 94f6 884c`。入库后同样用码点抽查一次即可。

### 3.9 stockdb.exe 启动早于数据目录

**现象**：`stockdb/log.txt` 报 `open leveldb failed: ./data: does not exist`。

**解决**：先跑 `数据更新.exe` 生成 `./data`，再启动 `stockdb.exe`；已启动则先停掉再重启。

### 3.10 数据体量与耗时

| 项 | 实测 |
|---|---|
| 下载 | 22,055 MB / 11 分钟 / 18.7 MB/s |
| 落盘 | `stockdb/` 约 27 GB |
| 灌库 | 3198 只 × 480 根 ≈ 152 万根，25 秒 |
| 项目库 | `data/small_star.db` 约 571 MB |
| 首封回填 | 324 只涨停股逐只取 1 分钟线，约 10 秒 |

---

## 4. 交互与接口

### 4.1 按钮点了没反应、失败也不提示

**现象**：所有按钮点击后没有 loading，接口报错时页面毫无反馈。

**原因**：`api()` 失败直接抛错，而多数点击回调是 `async` 且没有 `catch` → Promise 未处理；同时没有任何按钮级 loading。

**解决**（详见 [08-前端](08-frontend.md) 的「操作反馈」一节）：

- `toast(msg, type, detail)`：右上角堆叠提示，`ok/err/warn/info`，错误 9s 并显示后端 `detail`；
- `runAction(btn, fn, opts)`：按钮禁用 + 旋转圈 + 文案，成功/失败自动提示；
- `api()` 把网络异常/HTTP 4xx/5xx 转成可读 `Error`；
- 全局 `unhandledrejection` 兜底。

**验证**：无头 Edge 渲染复盘页正常；点击「重新扫描」约 7 秒后出现绿色成功提示。

### 4.2 两个按钮请求不存在的接口

**现象**：「同步数据」→ `POST /api/data/sync` 404；「重新扫描」→ `POST /api/strategy/scan` 404。

**解决**：

- `POST /api/strategy/scan`：`scan_pools()` + `backfill_ladder_seal()`，带并发锁（3198 只约 7 秒），并保留已回填的真实首封；
- `POST /api/data/sync` + `GET /api/data/sync/status`：后台线程调用 `scripts/sync_stockdb.py`（约 32 秒），前端轮询进度；StockDB 未启动返回 503 并提示启动命令。

**验证**：两个接口实测 200，日志无异常。

### 4.3 改了前端不生效

**现象**：改完 JS/CSS 刷新页面没变化。

**原因**：静态资源带 `?v=` 版本号，浏览器按旧 URL 缓存。

**解决**：改 `static/index.html` 里的三处版本号（本次升到 `20261129u`），再 Ctrl+F5。

---

## 5. 本次改动的文件清单

| 文件 | 改动 |
|---|---|
| [app/main.py](../app/main.py) | `lifespan` 加 `backtest.init()`；`/api/positions` 只读化；新增 `/api/strategy/scan`、`/api/data/sync`、`/api/data/sync/status`；`/api/refresh` 文案 |
| [app/strategy.py](../app/strategy.py) | `scan_pools` 保留已回填的真实首封时间/炸板次数与梯队价量 |
| [scripts/sync_stockdb.py](../scripts/sync_stockdb.py) | 新增：StockDB → stocks/klines/bt_daily + 重建池（`main(argv)` 可被接口调用） |
| [scripts/enrich_stockdb.py](../scripts/enrich_stockdb.py) | 新增：用 1 分钟线回填真实首封/炸板与梯队价量 |
| [static/js/app.js](../static/js/app.js) | toast 重写、`runAction`、`api()` 错误处理、所有按钮接入 |
| [static/css/app.css](../static/css/app.css) | toast 堆叠样式、按钮 loading 样式 |
| [static/index.html](../static/index.html) | toast 容器、资源版本号 |
| `doc/` → `engineering-docs/` | 工程文档目录改名，与业务 `docs/` 区分 |

---

## 6. 启动后自检清单

```bash
BASE=http://127.0.0.1:8008
curl -s $BASE/api/overview            # 服务活着、交易日、计数
curl -s $BASE/api/scheduler/status    # 调度线程已启动
curl -s $BASE/api/backtest/window     # daily_ready 是否为 true
curl -s $BASE/api/pool/first-board?limit=1
curl -s $BASE/api/ladder | head -c 200
```

预期（本次数据）：`stocks 3198`、`first_board 2175`、`yijiner 163`、`ladder 324`、`daily_ready true`。

## 7. 常用命令速查

```powershell
# 启动（前台）
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8008

# 启动 StockDB
Start-Process .\..\stockdb\stockdb.exe -WorkingDirectory .\..\stockdb

# 全量同步（命令行，等价于页面「同步数据」）
.\.venv\Scripts\python.exe scripts\sync_stockdb.py --start 20241201 --scan

# 回填真实首封
.\.venv\Scripts\python.exe scripts\enrich_stockdb.py

# 重建选股池（命令行，等价于页面「重新扫描」）
curl.exe -s -X POST http://127.0.0.1:8008/api/strategy/scan
```
