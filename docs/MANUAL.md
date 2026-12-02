# 系统说明书（v20261204）

> 本版新增五项能力，设计参考 **vnpy / VeighNa**（事件驱动、网关抽象、BarGenerator、DataRecorder、RiskManager），按本项目（A 股打板）的实际需要做了裁剪。

---

## 一、五项能力总览

| # | 能力 | 借鉴自 | 作用 | 入口 |
|---|---|---|---|---|
| 1 | **滑点与成交量约束** | vnpy 回测引擎 | 让回测结果接近实盘，不再“理论无限收益” | 回测页 |
| 2 | **统一行情源** | Gateway 抽象 | 代理/超时/重试/缓存/熔断集中处理 | `app/feed.py` |
| 3 | **Tick→分钟合成** | BarGenerator | 盘中实时生成 1 分钟线，不依赖外部数据 | `app/bargen.py` |
| 4 | **行情录制** | DataRecorder | 把关注池的实时快照落盘，回测/复盘自给自足 | 持仓页卡片 |
| 5 | **交易风控** | RiskManager | 日亏熔断、连亏停手、单票上限 | 持仓页卡片 |

---

## 二、滑点与成交量约束（回测）

### 参数

`app/backtest.py` 顶部：

```python
TRIGGER_PCT = 9.7      # 买入触发涨幅
SLIPPAGE    = 0.0015   # 滑点：单边 0.15%（买入上滑、卖出下滑）
VOL_LIMIT   = 0.25     # 单笔买入 ≤ 该分钟成交量的 25%
```

### 规则

```
买入价 = min(涨停价, 触发价 × (1 + SLIPPAGE))
卖出价 = 卖出价 × (1 - SLIPPAGE)
买入股数 = min(全仓可买股数, 该分钟成交量 × VOL_LIMIT)，向下取整到 100 股
```

### 影响（2025-01-02 ~ 2026-11-27，10 万本金）

| 模式 | 旧（无成本） | **新（0.15% 滑点 + 25% 量限）** |
|---|---|---|
| 两者 | +6307.64% / 回撤 44.21% | **+4279.94% / 48.50%** |
| 只打首板 | +6210.71% / 36.62% | **+3766.10% / 40.38%** |
| 只打一进二 | -44.28% / 82.12% | **-62.79% / 85.14%** |
| 风控版 | +1116.78% / 17.69% | **+663.66% / 19.18%** |
| 竞价占比 10~25% | +3700.44% / 42.24% | **+2741.30% / 49.35%** |
| v2 双仓 | +6564.95% / 38.76% | **+2128.25% / 47.20%** |

### 怎么调

- 想更保守：`SLIPPAGE=0.002`、`VOL_LIMIT=0.1`
- 想看纯策略上限：`SLIPPAGE=0`、`VOL_LIMIT=1.0`

> 结论变化：加入成本后 **v2 双仓不再是第一**（滑点对高频、双仓伤害最大），"只打首板"的性价比重新领先。

---

## 三、统一行情源 `app/feed.py`

### 设计

```
feed.quotes(codes) ──► SinaFeed（主）
                   └─► LocalFeed（兜底：本地库收盘价）
```

统一处理：

| 事项 | 做法 |
|---|---|
| 系统代理 | 强制 `proxies=None` 直连 |
| 超时 | 6 秒 |
| 缓存 | 逐码缓存 5 秒（可传 ttl 覆盖） |
| 批量 | 每批 600 只 |
| 熔断 | 连续失败后 15 秒内不再请求 |

### 接口

```python
from app import feed
feed.quotes(["600000.SH"])          # {code: {...}}
feed.live_price("600000.SH")        # float
feed.SOURCES["sina"].cache          # 缓存可见
```

返回字段：`code / price / prev_close / open / open_pct / pct / high / low / volume / amount / bid1_vol / time`

### 兼容

`market._sina_quotes()` 已改为委托 `feed.quotes()`，老代码无需改动。

---

## 四、Tick → 分钟线 `app/bargen.py`

```python
from app.bargen import BarGenerator
bg = BarGenerator(on_bar=lambda bar: print(bar))
bg.update("600000.SH", "09:31:05", price=10.2, volume=1200, amount=12240)
bg.flush()   # 收盘时把最后一根推出去
```

输出：

```python
{"code": "600000.SH", "minute": "2026-12-04 09:31",
 "open": 10.2, "high": 10.25, "low": 10.18, "close": 10.21,
 "volume": 1200, "amount": 12240}
```

跨分钟时自动收尾上一根并回调。

---

## 五、行情录制 `app/recorder.py`

### 录制范围

```
池2（一进二）+ 持仓   ← 默认
```

### 落盘表

| 表 | 字段 | 说明 |
|---|---|---|
| `tick_record` | code, ts, price, pct, bid1_vol, volume, amount | 逐次快照（默认 10 秒一次） |
| `live_min` | code, minute, open, high, low, close, volume | 由快照合成的 1 分钟线 |

### 开关 / 配置

```python
CFG = {"enabled": True, "interval": 10, "scope": "yijiner+pos"}
```

接口：

```
GET  /api/recorder            # 状态（录制只数、条数、上次时间）
POST /api/recorder {"enabled": false}   # 关闭
POST /api/recorder {"interval": 5}      # 改频率
GET  /api/live_min?code=600000.SH       # 读合成的分钟线
```

### 注意

- 只在交易日 9:25~15:00 录制
- 每 10 秒一次，20 只票一天约 1.4 万条，磁盘压力很小

---

## 六、交易风控 `app/risk.py`

### 默认规则

| 规则 | 默认 | 效果 |
|---|---|---|
| 单日最大亏损 | **5%** | 触发后当天不再开新仓 |
| 连续亏损笔数 | **3 笔** | 触发后当天不再开新仓 |
| 单票最大占比 | 100% | 预留，暂不限制 |

### 判定逻辑

```
当日已实现盈亏 = Σ(卖出金额 - 对应买入金额)
若 已实现亏损 <= -本金 × 5%      → 停手
若 最近连续亏损笔数 >= 3         → 停手
```

模拟盘买入前会调用 `risk.check()`，被拦截时日志打印原因，不执行买入。

### 接口

```
GET  /api/risk
POST /api/risk {"daily_loss_limit": 3, "max_streak_loss": 2}
```

---

## 七、页面变化

### 持仓页新增「风控与录制」卡片

```
风控正常
日亏上限 5%     连亏停手 3 笔     行情录制 开启     已录数据 0
当日已实现 0    当前连亏 0 笔     20 只 · 每 10 秒   分钟线 0 根
```

### 回测页

结果区会显示本次使用的滑点与量限（`SLIPPAGE` / `VOL_LIMIT`），保证对比口径可追溯。

---

## 八、文件结构（新增部分）

```
app/
├── feed.py        # 统一行情源（Gateway 抽象）
├── bargen.py      # Tick→分钟合成（BarGenerator）
├── recorder.py    # 行情录制（DataRecorder）
└── risk.py        # 交易风控（RiskManager）
```

---

## 九、运行与运维

| 事项 | 命令 / 接口 |
|---|---|
| 服务状态 | `./scripts/service.sh status` |
| 重启 | `./scripts/service.sh restart` |
| 日志 | `./scripts/service.sh logs 100` |
| 暂停自动交易 | 复盘页按钮 / `POST /api/engine {"on": false}` |
| 关闭录制 | `POST /api/recorder {"enabled": false}` |
| 调整风控 | `POST /api/risk {...}` |

---

## 十、与 vnpy 的对应关系

| vnpy | 本项目 | 差异 |
|---|---|---|
| Gateway（CTP/XTP…） | `feed.py` 的 SinaFeed/LocalFeed | 只做行情，不做交易 |
| EventEngine | 各模块线程 + 轮询 | 规模小，未引入事件总线 |
| BarGenerator | `bargen.py` | 逻辑一致，接口简化 |
| DataRecorder | `recorder.py` | 只录关注池，不录全市场 |
| RiskManager | `risk.py` | 只保留日亏/连亏两条核心规则 |
| CtaBacktester | `backtest.py` | 增加滑点与成交量约束 |
| MainEngine | `main.py` | FastAPI 路由替代 Qt 主窗口 |

---

## 十一、已知限制

1. **滑点模型是线性的**，未考虑涨停板排队（真实打板可能买不到）
2. **成交量约束基于分钟量**，秒级冲击未建模
3. **录制的是快照**，不是逐笔成交，重建分钟线是近似值
4. **风控只作用于模拟盘**，QMT 实盘脚本需单独改（`sell_pool1.py` 已有类似逻辑）
