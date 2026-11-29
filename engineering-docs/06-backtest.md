# 06 · 回测系统

回测是本项目里**最复杂的模块**（591 行），实现思路来自作者原来的 QMT 脚本：**日线选池 + 1 分钟线撮合**。入口在「策略」页顶部，也可以直接调 API。

## 1. 设计原则

| 原则 | 做法 |
|---|---|
| 不做未来函数 | 扫描日 D 只用 D 收盘及之前的日线选池；买入发生在 D 的下一交易日 B |
| 用分钟线决定“能不能买到” | 只有 B 日 1 分钟线出现“涨幅首次 ≥9.7%”才买；开盘就已达标的不追 |
| 简化撮合 | 无盘口、无滑点、无成交量约束；触发即按触发价成交，数量按资金/100 股取整 |
| 可复现 | 不带随机数；同一数据、同一参数结果一致 |
| 缓存优先 | 日线一次性入 `bt_daily`；分钟线按需抓取并写 `bt_min`，下次直接读 |

## 2. 数据准备

| 表 | 覆盖 | 来源 | 同步方式 |
|---|---|---|---|
| `bt_daily` | 2019-01 起（取决于同步脚本参数） | StockDB / 东财 / 通达信 | `scripts/sync_history.py`、`scripts/sync_from_stockdb.py daily` |
| `bt_min` | 2025-01 起（StockDB 实际覆盖） | StockDB 或 `DATA_SOURCES` 路由 | 回测时按需抓取；`scripts/sync_from_stockdb.py minute` 预灌 |

**首次回测的自动准备**（[backtest.sync_daily](../app/backtest.py#L72)）：

```
daily_ready()  # SELECT COUNT(DISTINCT code) FROM bt_daily >= 3000 ?
  └─ 否 → sync_daily()
        对 stocks 里每个 bt_daily 缺失的代码：
          fetch_kline(code, "1d", 500, fq="qfq", start=BT_START)   # BT_START = "20260101"
```

> ⚠️ 注意三个差异：
> 1. 自动同步只从 **2026-01-01** 开始（`BT_START`），而同步脚本默认 **2019-01-01**；
> 2. 自动同步用**前复权 qfq**，`scripts/sync_history.py` 与 `sync_from_stockdb.py` 用**不复权 none**；
> 3. 自动同步是逐票单线程 HTTP，官方注释约 3 分钟，实际取决于网络与 StockDB 是否启动。

`daily_ready()` 的门槛是「去重代码 ≥3000」，只判断**有没有日线**，不判断区间是否覆盖你请求的起止日。

## 3. 逐日循环

```python
days = 交易日序列（含 start 的前一交易日作为首个扫描日）
for i in range(len(days)-1):
    D, B = days[i], days[i+1]

    # ① 持仓卖出（T+1）
    if 有持仓:
        用 B 日 1 分钟线 + 昨收 → 涨停价 → _sim_sell()
        卖出则回款、记订单；竞价卖出允许当天再买，炸板卖出要等卖点之后

    # ①.5 月末最后一个交易日：收盘强制清仓
    if 有持仓 and B in 月末集合: 按 B 收盘价卖出

    # ② 买入（空仓才买，月末不买）
    p1, p2 = _pools(D)        # 用 D 日线选池
    按 mode 过滤 p1/p2
    对候选：B 日最高涨幅 < 9.7% 直接跳过
            读 B 日 1 分钟线 → _trigger() 找买点
            同一分钟多只触发 → 按 eff 排序取第一只
    全仓买入（risk 模式半仓/减半）

    # ③ 收盘净值
    equity = cash + 持仓市值(按 B 收盘价)
    记录 curve、更新回撤、risk 模式调整 throttled
```

### 3.1 选池（`_pools`）

与线上 `scan_pools` 的判定一致（①②/涨停/ST/价格/近 30 日无涨停），差别在于：

- 用 numpy 预计算**逐日**的 `t1/t2/lim/had` 矩阵（`_types`），而不是逐股算；
- 池2 用 `t1[j] or t2[j]`（**涨停前一日**的形态），池1 用 `t1[i] or t2[i]`（当日形态）。

### 3.2 买点判定（`_trigger`）

```python
if 开盘价（bars[0] 的 open）涨幅 >= 9.7%:        return None   # 竞价已达标，不追
for 每根分钟 bar:
    if not_before 且 时间 <= not_before:          continue      # 同一天卖出后才可再买
    if 收盘 >= 涨停价 - 0.005:
        if 开盘 >= 涨停价 - 0.005:                continue      # 一字/封死，不挂单
        成交价 = min(涨停价, max(该分钟开盘, 昨收*1.097))
    elif 收盘/昨收 - 1 >= 9.7%:
        成交价 = 该分钟收盘
    else: continue
    return {time, price}
```

### 3.3 涨停价修正（`_limit_price`）

复权或四舍五入会让 `round(昨收×1.1, 2)` 比真实涨停价高 1~2 分。修正逻辑：

```
若 真实最高收盘 比 计算涨停价 低 0.005~0.02 元，
且 真实最高收盘/昨收-1 >= 9.5%，
且 该价位在当日分钟线中出现的比例 >= 20%，
则 以该价位作为涨停价
```

### 3.4 卖出判定（`_sim_sell`）

```
开盘价 >= 涨停价 - 0.005  → 一字板：
      遍历分钟，收盘 < 涨停价-0.005 的第一根 → 卖出（“一字板开板卖出”）
      全天封死 → 不卖，持仓过夜
否则 → 按开盘价卖出（“竞价卖出（非一字）”），at_open=True
```

### 3.5 月末规则

- `month_end_all` = 每个自然月的**最后一个交易日**（由 `bt_daily` 实际日期推导，不依赖交易日历）；
- 月末日：先执行卖出逻辑，未卖出的一律按收盘价清仓，**当天不再买入**；
- 下月第一个交易日恢复正常。

### 3.6 仓位与费用

| 项 | 值 |
|---|---|
| 默认仓位 | 全仓：`lots = int(cash / (price*100))`，实际 `vol = lots*100` |
| `risk` 模式 | `frac = 0.5 × (熔断时 0.5)` → 25% 或 50% 仓 |
| 手续费 | 单边 `amount × 0.00008`（万 0.8），买卖各收一次 |
| 资金检查 | `amount + fee <= cash` 才成交（100 股整数倍可能留下零头） |
| 滑点/冲击成本 | 无 |

## 4. 五种选池模式

| `mode` | 选池 | 特殊规则 |
|---|---|---|
| `both`（默认） | 池1 + 池2 | 同一分钟触发时取 `eff` 最高；一进二需竞价量 >9 万手才 +0.5% |
| `first` | 只池1 | — |
| `yijiner` | 只池2 | — |
| `risk` | 只池1 | 基础仓位 50%；账户回撤 ≥15% → 仓位再减半（25%）；回撤 ≤8% 恢复 |
| `yj_ratio` | 池1 + 过滤后的池2 | 池2 只保留 `9:25 竞价量/昨日成交量 ∈ [0.10, 0.25]` 的票；其余当天不买也不参与排行 |

> 页面的「盘中实时排行」也使用了同一组 `YJ_RATIO_MIN/MAX`（0.10/0.25）来剔除一进二，见 [05-策略与选股](05-strategy.md) 的 5.2 节。

## 5. 结果结构

`data/backtest.json` / `GET /api/backtest/result`：

```json
{
  "start": "2025-01-02", "end": "2026-11-27",
  "capital": 100000.0, "final": 3528157.38,
  "total_return": 3428.16, "total_pnl": 3428157.38,
  "trades": 371, "win_rate": 59.6, "avg_return": 1.12,
  "max_drawdown": 42.24, "max_win": 574318.37, "max_loss": -207869.25,
  "fee_rate": 0.00008, "trigger_pct": 9.7, "holding": false,
  "mode": "yj_ratio", "minute_misses": 21,
  "yj_ratio_range": [0.1, 0.25], "risk_params": null,
  "yijiner_bonus": 0.005, "yijiner_min_hand": 90000.0,
  "curve":  [{"date":"2025-01-02","equity":100231.03,"pnl":231.03,"ret":0.23}],
  "orders": [{"buy_date","buy_time","code","name","pool","buy_price","fee",
              "seal_time","trigger_pct","sell_date","sell_time","sell_price",
              "shares","pnl","ret","reason"}],
  "generated_at": "2026-11-29 12:41:07"
}
```

指标口径：

| 指标 | 定义 |
|---|---|
| `total_return` | `final/capital - 1`（%） |
| `trades` | 订单数（含回测结束时仍持有的那一笔） |
| `win_rate` | `pnl > 0` 的订单占比 |
| `avg_return` | 每笔 `ret` 的算术均值（%） |
| `max_drawdown` | 由 `curve` 逐日计算的最大回撤（%） |
| `minute_misses` | 取不到 1 分钟线而跳过的次数（越大结果越不可信） |
| `holding` | 结束时是否仍持仓 |

## 6. 历史结果快照

同一份代码在不同时间、不同模式下的结果差异很大，**引用数字时必须带模式和日期**：

| 来源 | 模式 | 区间 | 总收益 | 笔数 | 胜率 | 最大回撤 |
|---|---|---|---|---|---|---|
| `data/backtest.json`（最近一次落盘） | `yj_ratio` | 2025-01-02 ~ 2026-11-27 | **+3428.16%** | 371 | 59.6% | 42.24% |
| `docs/STRATEGY_CORE.md` | `risk` | 同上 | +1116.78% | 402 | 61.2% | 17.69% |
| `docs/STRATEGY_CORE.md` | `both` | 同上 | +6307.64% | — | — | 44.21% |
| `docs/STRATEGY_CORE.md` | `first` | 同上 | +6210.71% | — | — | 36.62% |
| `docs/STRATEGY_CARDS.md` | `both` | 同上 | +6307.64% | 347 | 59.7% | 44.21% |
| `backups/snapshot-20261128/backtest-result.json` | 旧版（无 mode） | 2026-11-02 ~ 2026-11-27 | +38.40% | 8 | 75.0% | 4.70% |

> 这些数字**不可直接横向比较**：模式不同、代码版本不同（`backups/` 里的 `backtest.py` 还没有 `POOL_MODES`）、数据覆盖可能不同。回测收益极高（上千%）主要来自「全仓 + 连续复利 + 打板高波动」，也意味着对成交假设极其敏感，实盘几乎不可能复现。

## 7. 性能与资源

| 环节 | 复杂度/开销 | 备注 |
|---|---|---|
| `_load_daily` | 全表读入内存，按代码分组为 numpy 数组 | 3000 只 × ~1700 交易日 ≈ 500 万行 |
| `_types` | 每股 O(n)，`sliding_window_view` 向量化 | 峰值内存较高（多个 n 长布尔数组 + 浮点窗口） |
| 逐日循环 | 每个买入日对每只候选调 `load_min` | 有 `bt_min` 缓存时是一次 SQL；否则一次 HTTP |
| `load_min` 缺失 | 拿不到就跳过并计数 | 结果里 `minute_misses` 会体现 |

优化建议见 [10-已知问题](10-known-issues.md) 的 P2 部分。

## 8. 已知近似与潜在前视

| 项 | 说明 | 影响 |
|---|---|---|
| 成交价 | 触发分钟的收盘价，或 `max(开盘, 昨收×1.097)` 与涨停价取小 | 实际打板可能买在更高/更低 |
| 成交概率 | 100%（只要触发就成交） | 弱化了“扫不到板”的现实约束 |
| 排序用的涨幅 | 同一分钟多只触发时，`eff` 用的是**当日收盘涨幅**（`c[j]/prev-1`），而非触发时刻涨幅 | 轻微前视，可能选到当日更强的票 |
| 竞价量 | 用 B 日**第一根 1 分钟线**的量代替 9:25 集合竞价量 | 一进二 +0.5% 的判定偏宽松 |
| 涨停价 | 用昨收 ×1.1 并做 1~2 分修正 | 复权数据下仍可能误判 |
| 停牌/一字跌停 | 无特殊处理：取不到分钟线就跳过；跌停卖不出未建模 | 极端行情结果偏乐观 |
| 月末清仓 | 按 `bt_daily` 日期推导月末，不识别节假日 | 与真实月末可能差一天 |
| 数据区间 | 自动同步只到 2026 起，分钟线只有 2025 起 | 更早区间无法精确回测 |

## 9. 如何运行

**页面**：策略页 → 填初始资金/起止日/选池 → 开始回测 → 轮询进度 → 展示曲线与订单表。

**API**：

```bash
curl -X POST http://127.0.0.1:8008/api/backtest/run \
  -H 'Content-Type: application/json' \
  -d '{"start":"2025-01-02","end":"2026-11-27","capital":100000,"mode":"both"}'

curl http://127.0.0.1:8008/api/backtest/status
curl http://127.0.0.1:8008/api/backtest/result
```

**注意**：同一时间只允许一个回测（`_LOCK` + `STATUS["running"]`），重复提交返回 `{"ok": false, "error": "回测正在运行"}`；结果会覆盖 `data/backtest.json`。
