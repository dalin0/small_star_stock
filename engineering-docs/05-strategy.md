# 05 · 策略与选股逻辑

> 本文描述**代码实际执行的判定**。业务基线文档在 [docs/STRATEGY_CORE.md](../docs/STRATEGY_CORE.md)，两者有少量口径差异，见本文第 12 节。

## 1. 全景链路

```
日线（132 根）
   │
   ├─ _features()  ──► 是否涨停 / 连板数 / 量比 / ①②形态
   │                        │
   │            ┌───────────┴────────────┐
   │      未涨停 + ①②                涨停 + ①② + 近30日无涨停
   │            ▼                        ▼
   │        池1 first_board          池2 yijiner
   │            │                        │
   │            └────────┬───────────────┘
   │                     ▼
   │            rank_buy(): 有效涨幅排序 + 可买性
   │                     ▼
   │            盘中实时排行 / 模拟买点 target
   │
   └─ scan_doji(): 连跌 2/3 天 → 红色十字星 → 1~2 日内首板
```

两条独立的“时间线”：

- **选池在盘后**：D 日收盘后用 D 日及之前的日线选池，供 D+1 使用（`_prev_pool_date()`）。
- **交易在次日**：D+1 盘中按实时涨幅触发买点判定。

## 2. 参数总表

### 2.1 选股与买入（[strategy.CFG](../app/strategy.py#L12)）

| 键 | 值 | 含义 |
|---|---|---|
| `DD_WINDOW` | 120 | 回撤观察窗口（交易日） |
| `DD_MIN` | 0.15 | ① 要求的最小回撤 15% |
| `MA_LINE` | 60 | ① 要求的均线周期，收盘需 < MA60 |
| `BOX_N1` | 30 | ② 短箱体窗口 |
| `BOX_AMP1` | 0.12 | ② 30 日振幅上限 12% |
| `BOX_CHG1` | 0.10 | ② 30 日涨跌幅绝对值上限 10% |
| `BOX_N2` | 60 | ② 长箱体窗口 |
| `BOX_AMP2` | 0.18 | ② 60 日振幅上限 18% |
| `MIN_BARS` | 61 | 少于 61 根日线不参与 |
| `LIMIT_RATIO` | 0.10 | 涨停幅度（主板 10%） |
| `FIRST_BOARD_LOOKBACK` | 30 | “近 30 日无涨停”的回看天数 |
| `MIN_PRICE` | 3.0 | 最低股价（元） |
| `DATA_COUNT` | 132 | 参与计算的最大日线根数 |
| `TRIGGER_PCT` | 9.5 | **页面口径**买入触发涨幅 |
| `ASK_MULT` | 2.0 | 卖一~卖三合计 ≤ 可买手数 × 2 |
| `YIJINER_BONUS` | 0.005 | 一进二排序加成 +0.5% |
| `SEAL_AMT_MIN` | 1e7 | 一字板封单下限（1000 万） |
| `GAP_MIN` | 0.01 | 低开/高开分界 1% |
| `STOP_LOSS` | 0.01 | 止损 1% |
| `WAIT_GAIN` | 0.07 | 9:35 前需达到 7% |
| `LIMIT_EPS` | 0.005 | 判定“已封板”的价格容差 |

### 2.2 回测专用常量（[backtest.py](../app/backtest.py#L28-L40)）

| 常量 | 值 | 与页面口径的差异 |
|---|---|---|
| `FEE_RATE` | 0.00008 | 单边万 0.8 |
| `TRIGGER_PCT` | **9.7** | 页面是 9.5 |
| `YIJINER_BONUS` | 0.005 | 一致 |
| `YIJINER_MIN_AUCTION_HAND` | 90000 | 竞价量 >9 万手才给加成（页面不做此限制） |
| `LIMIT_RATIO` / `LIMIT_EPS` | 0.10 / 0.005 | 一致 |
| `MIN_PRICE` | 3.0 | 一致 |
| `DD_WINDOW/DD_MIN/MA_LINE` | 120/0.15/60 | 一致 |
| `BOX_N1/BOX_AMP1/BOX_CHG1` | 30/0.12/0.10 | 一致 |
| `BOX_N2/BOX_AMP2` | 60/0.18 | 一致 |
| `MIN_BARS` | 61 | 一致 |
| `FIRST_BOARD_LOOKBACK` | 30 | 一致 |
| `YJ_RATIO_MIN/MAX` | 0.10 / 0.25 | 一进二竞价占比最优区间（仅 `yj_ratio` 模式与排行过滤使用） |
| `RISK_FRAC` | 0.5 | 风控版单票基础仓位 |
| `RISK_THROTTLE_DD` / `RISK_RECOVER_DD` | 15 / 8 | 账户回撤熔断/恢复阈值（%） |

## 3. 特征计算

### 3.1 `_features(code)`：逐股画像

取最近 132 根日线（不足 61 根返回 `None`）：

```
last, prev = c[-1], c[-2]
up         = round(prev * 1.10, 2)
is_limit   = last >= up - 0.004          # 收盘价贴住涨停价
pct        = last / prev - 1
vol_ratio  = v[-1] / mean(v[-6:-1])      # 今量 / 前 5 日均量
board_count= 从末尾往前数连续涨停天数（至少 1）
①②形态    = _shape(c[:-1] if is_limit else c, ...)
```

> **关键细节**：涨停当天的 ①② 用**不含当天**的数据计算（`c[:-1]`），因此 ①② 描述的是“涨停之前的形态”。这对应策略里“涨停前①/②”的说法。

### 3.2 `_shape()`：①超跌 / ②箱体

设 `base = 最后一根收盘价`，`n = 可用根数`：

**① 超跌**

```
dd = 1 - base / max(high[-120:])          # 需要 n >= 120
ma = mean(close[-60:])                    # 需要 n >= 60
① = dd >= 0.15 且 base < ma
```

**② 箱体**

```
amp30 = (max(high[-30:]) - min(low[-30:])) / min(low[-30:])
chg30 = base / close[-(30+1)] - 1
amp60 = (max(high[-60:]) - min(low[-60:])) / min(low[-60:])
② = (amp30 <= 0.12 且 |chg30| <= 0.10) 或 (amp60 <= 0.18)
```

返回 `types`（可能同时含 ① 和 ②）、`dd`、`ma`、`amp30/chg30/amp60/chg60`。

### 3.3 `_had_limit_recent(closes, 30)`

检查末尾之前 30 根内是否有涨停：

```
for i in [n-1-k, n-2]:                     # 不含今天
    if close[i] >= round(close[i-1] * 1.1, 2) - 0.004: return True
```

### 3.4 `_board_count(closes)`

从末尾往前数连续涨停（`c[i]/c[i-1]-1 >= 0.095`），返回 `max(cnt, 1)`。

## 4. 池1 / 池2 的生成

入口：[strategy.scan_pools()](../app/strategy.py#L146)，每天 08:00（或 Tushare 同步末尾）执行一次，先删当日池再重写。

### 4.1 通用过滤

| 过滤 | 条件 |
|---|---|
| ST / 退市 | `is_st=1` 或名称含 `ST` / `退` |
| 低价 | `price < 3.0` |
| 数据不足 | 日线 < 61 根 |

### 4.2 入池规则

| 池 | `pool_type` | 条件 | 用途 |
|---|---|---|---|
| **池1** | `first_board` | **今日未涨停** 且 满足 ① 或 ② | 次日打首板 |
| **池2** | `yijiner` | **今日涨停** 且 满足 ① 或 ② 且 **近 30 日无涨停**（首板） | 次日打一进二 |
| （梯队） | — | 所有涨停股（含连板）都进 `ladder`，不受 ①② 限制 | 涨停梯队展示 |

> 池2 的 `board_count` 在库里固定写 1（首板），因为“近 30 日无涨停”已排除连板。

### 4.3 写入字段

- 池1：`rank`（按涨幅降序）、`gain`、`turnover`、`pullback=dd`、`box30=amp30`、`box60=amp60`、`trigger`
- 池2：`rank`（按 `seal_time`、`-vol_ratio` 排序）、`gain`、`turnover`、`seal_time`、`open_times`、`vol_ratio`、`trigger`

> `seal_time` 与 `open_times` 在本地扫描阶段是**模拟值**（`_rand_seal` 用 `crc32("seal-"+code)` 定种子，75% 落在 9:30–11:29，25% 落在 13:00–14:57；`open_times` 从 `[0,0,0,1,2]` 里取）。真实值由 15:01 的东财涨停池或 `backfill_ladder_seal` 覆盖/补齐；**接 StockDB 后**可运行 [scripts/enrich_stockdb.py](../scripts/enrich_stockdb.py) 用当日 1 分钟线反推真实首封（精确到秒）与炸板次数，见 [12-StockDB 接入](12-stockdb.md)。

## 5. 排序与买点判定（页面口径）

### 5.1 `rank_buy(cash=100000)`

```
首板项： eff_pct = pct
一进二： eff_pct = pct + 0.5%
排序：  eff_pct 降序 → 一进二优先（同分） → 代码升序
```

每项补充：

| 字段 | 公式 |
|---|---|
| `up` | `round(prev_close * 1.10, 2)` |
| `max_lots` | `int(cash / up / 100)` |
| `ask_sum` | **模拟**：`crc32("ask-"+code)` → 100~6000 手 |
| `near_limit` | `pct >= 9.5` |
| `sealed` | `pct >= 9.8` |
| `buyable` | `9.5 <= pct < 9.8` 且 `max_lots > 0` 且 `ask_sum <= 2 * max_lots` |
| `dist_limit` | `max(0, 10 - pct)` |

### 5.2 盘中实时排行（`/api/rank/live`）的二次加工

1. 首板 + 一进二合并去重（同代码优先保留一进二）。
2. 时间标签：`label_date = now - 7h`，若池日期 < label_date 则一进二显示“一进二”并享受 +0.5%，否则统一显示“首板”且不加成。
3. 用东财涨停池覆盖 `seal_time / open_times / is_limit / fund / amount / is_leader`。
4. **一进二竞价占比过滤**：`auc_ratio` 不在 `[0.10, 0.25]` 的从排行剔除。
5. 排序：有 `seal_time` 优先 → `seal_time` 升序 → `eff_pct` 降序 → 代码。
6. 选 `target`：已涨停、且（开盘涨幅 <9.8% 或无开盘价但首封晚于 9:30）的候选中，首封最早的一只 → `is_buy=true`。
7. 仅对展示行请求新浪实时价，覆盖 `pct/open_pct` 并重算 `eff_pct`（**不重排**）。

### 5.3 页面口径 vs 策略卡口径

| 项 | 页面 | 回测 / docs 策略卡 |
|---|---|---|
| 触发涨幅 | 9.5% | 9.7% |
| 卖盘约束 | `ask_sum <= 2×max_lots`（模拟盘口） | 无盘口，100% 成交 |
| 一进二加成 | 恒 +0.5% | 需竞价量 >9 万手 |
| 一字板 | `sealed` 字段标记“不买” | 开盘即涨停 → 不买（`o >= up - 0.005` 跳过） |

## 6. 卖出规则

### 6.1 回测实际执行（[backtest._sim_sell](../app/backtest.py#L302)）

```
一字板（open >= 涨停价 - 0.005）：
    持有；当天任意分钟收盘跌破 涨停价-0.005 → 卖出（记“一字板开板卖出”）
非一字：
  开盘价直接卖出（记“竞价卖出（非一字）”），并允许当天再买
月末最后一个交易日：未卖出的一律按收盘价清仓，当天不再买入
```

### 6.2 页面上的卖出决策树（[strategy.sell_signals](../app/strategy.py#L247)）⚠️

代码里有一套完整的 9:25/9:32/9:35/9:39 决策树：

| 情形 | 决策 |
|---|---|
| 9:25 涨幅 ≥9.8%（一字） | 封单 <1000 万 → 卖；否则持有（开板才卖） |
| 9:25 涨幅 <1%（低开） | 9:32 前跌破 -1% 卖；9:32 ≤1% 卖；9:35 <7% 卖；9:39 未涨停卖；否则持有 |
| 9:25 涨幅 ≥1%（高开） | 9:35 <7% 卖；9:39 未涨停卖；否则持有 |

**但是**：`sell_signals()` **没有任何调用方**（`main.py` 未引用），`/api/positions` 的 `sell_decision` 恒为空字符串。该函数的输入 `g25/v25/seal_amt/p32/p35/p39` 全部由 `crc32("sell-"+code)` 生成的**伪随机数**，与真实盘面无关。

结论：**卖出规则目前只活在回测和策略文档里，页面上没有可用的卖出提示。** 这是与 `docs/STRATEGY_CARDS.md` 描述最大的落差。

## 7. 十字星首板

### 7.1 红色十字星判定（[strategy._is_red_doji](../app/strategy.py#L294)）

```
c > o                                  # 红盘
body = c - o
range = h - l
body / c <= 0.006                      # 实体 ≤ 收盘价的 0.6%
body <= 0.35 * range                   # 实体不超过全幅的 35%
(h - c) >= body * 0.8                  # 上影线明显
(o - l) >= body * 0.8                  # 下影线明显
```

### 7.2 已验证池 `scan_doji()`

取 80 根日线（不足 40 跳过），遍历 `i ∈ [4, n-2]`：

1. 从 `i-1` 往前数连续下跌天数（`c[j] < c[j-1]`，最多数 3 天），要求 ≥2；
2. 第 `i` 根是红色十字星；
3. 检查 `i+1`、`i+2` 是否涨停（`>= round(prev*1.1,2)-0.004`）且 `not _had_limit_recent(c[:k], 30)`。

命中输出：`code,name,sector,price,pct,down_days,doji_date,board_date,gap,board_pct,doji_open/close/high/low`，按 `(board_date, code)` 倒序。

### 7.3 待启动池 `scan_doji_pending()`

取 60 根日线（不足 30 跳过），只看**最后 1~2 根**是否十字星，且首板尚未出现（若十字星在倒数第 2 根，要求最后一根不是涨停）。

输出额外字段：`days_since`（距十字星几天）、`window_left = 2 - days_since`（还剩几天窗口）。

## 8. 涨停梯队与板块龙头

### 8.1 梯队数据来源

优先 `market.fetch_ladder()`（东财涨停池，实时/收盘后），失败回退 `ladder` 表；15:01 定时任务负责把收盘涨停池落库。

每只票的字段：`board_count(lbc)`、`seal_time(fbt, 补到秒)`、`open_times(zbc)`、`gain(zdp/100)`、`price(p/1000)`、`amount(amount/1e8)`、`fund(fund/1e8)`、`turnover(hs)`、`sector(hybk)`。

### 8.2 板块龙头评分（[market.fetch_ladder](../app/market.py#L255)）

对每个板块内每只票：

```
time_score = clamp(1 - (fbt_sec - 9:25) / (15:00 - 9:25), 0, 1)     # 越早封板越高
strength   = min(1, (fund/amount)/1.5) * (1 - min(open_times,3)*0.15)
board      = min(board_count/6, 1)
follow     = 同板块中比它封板更晚的家数 / (板块家数-1)
score      = 0.35*time_score + 0.25*strength + 0.20*board + 0.20*follow
```

板块内最高分者为龙头（`is_leader=true`），并写入 `leaders` 列表。

## 9. 情绪周期与今日闸门

### 9.1 分数（[review.build_review](../app/review.py#L95)）

```
红盘率 red_rate = 上涨家数 / (上涨+下跌+平盘)
平均指数涨幅 avg_index = 四大指数涨幅均值（%）
最高板 height

score = clamp(50 + (red_rate - 0.5)*80 + avg_index*2 + height*1.5, 0, 100)
```

### 9.2 分档

| 分数 | 标签 | 描述 | 仓位上限 | 允许动作 |
|---|---|---|---|---|
| <30 | 冰点 | 涨停少、跌停多、接力亏钱 | 0–10% | 只允许 ETF/一篮子；禁买强势股、禁打板 |
| 30–45 | 退潮 | 情绪回落，控制仓位 | 10–30% | 小仓位试错，不打高位板 |
| 45–60 | 修复 | 局部回暖 | 30–50% | 可做首板/一进二，控制单票 |
| 60–75 | 发酵 | 主线扩散 | 50–70% | 主线明确，可加仓 |
| ≥75 | 高潮 | 情绪过热 | 70–100% | 注意次日兑现 |

其他：`promotion = 2板+ / (首板 + 2板+)`；`premium = (score-50)*0.06`（昨日涨停溢价，近似值）；`big_loss` 恒为 0（未实现）。

> 注意：`gate` 里的涨停/跌停/炸板数优先取东财实时值，失败才用 `stocks` 表统计；`gate.note` 自称“4/7 指标为实时值”。

## 10. 竞价占比（9:25 集合竞价）

[auction.py](../app/auction.py)：`占比 = 竞价量(手) / 昨日成交量(手)`。

取数优先级：

1. `bt_min` 中当日第一根分钟线的量（`/100` 转手）；
2. 新浪实时行情第 9 个字段（成交量，股）/100（仅 `morning_ratios`，且限 9:25–9:35 的工作日）。

用途：

- 池1/池2/排行页展示“竞价占比”列；
- 排行页用它剔除一进二（`<10%` 或 `>25%` 不参与）；
- 回测 `yj_ratio` 模式用它筛池2；`一进二 bonus` 用 `auction_hand > 9 万手` 判定。

> 局限：`bt_min` 的首根是 09:30，**不是 9:25 的真实竞价量**；新浪字段在收盘后是全天量。因此“竞价占比”只在盘中 9:25–9:35 可靠。

## 11. 哪些是模拟的（读代码时必须知道）

| 数据 | 位置 | 说明 |
|---|---|---|
| 池2 的 `seal_time` | `strategy._rand_seal` | 确定性伪随机；真实值由东财历史涨停池（`fbt`）覆盖 |
| 池2 的 `open_times` | `scan_pools` | 从 `[0,0,0,1,2]` 随机 |
| 卖一~卖三合计 | `strategy._ask_sum` | 100–6000 手随机，用于 `buyable` 判定 |
| 一字板封单 | `sell_signals` | 0–3000 万随机 |
| 9:25/9:32/9:35/9:39 涨幅 | `sell_signals` | 以 9:25 为基准随机游走 |
| 分钟 K 线（数据源全失败时） | `main._gen_minute` | 以现价为终点反向生成，`crc32` 定种子 |
| 60m K 线 | `main._kline` | 无分支，直接返回空 |
| 样例数据（56 只） | `seed.py` | 首次启动演示用 |

## 12. 与 `docs/` 业务文档的差异对照

| 议题 | docs 说法 | 代码实际 | 影响 |
|---|---|---|---|
| 买入触发 | `STRATEGY_CORE` 写 9.5% | 页面 9.5%，回测 9.7% | 回测与页面口径不同 |
| 一进二加成 | “竞价量 >9 万手才 +0.5%” | 页面 `rank_buy` **无条件** +0.5%；回测有条件 | 页面排行会高估一进二 |
| 卖出 | 9:32/9:35/9:39 决策树 | 只存在于未被调用的 `sell_signals` 与回测的简化规则 | 页面无卖出提示 |
| 池1 定义 | “当日涨停的首板”（`STRATEGY_CORE` 第二节 1） | 代码里池1 = **未涨停** + ①②（同文第三节“次日首板候选”一致，与第二节表述矛盾） | 文档内部就存在两种说法，以代码为准 |
| 池2 定义 | “当日涨停的 1 板 + 2 板” | 代码只收**首板**（近 30 日无涨停），2 板进 `ladder` 不进池2 | 一进二池不含已经 2 板的票 |
| 定时时间 | “08:00 更新前一交易日” | `SCHEDULE` 08:00，但同文件注释/日志写 20:00 | 见问题清单 |
| 回测收益 | +6307.64%（both） | `data/backtest.json` 最近一次是 +3428.16%（yj_ratio） | 见 06 文档 |

**结论**：判定阈值（①②、涨停、ST、价格、回看 30 日）代码与基线一致；**买卖时点与加成规则**存在页面/回测/文档三套口径，修改前务必确认改的是哪一层。
