# 数据源与容灾

> 原则：**StockDB 只作为「增强源」，不是唯一依赖**。它来自第三方项目，随时可能停用。
> 任何功能在 StockDB 不可用时，都必须能降级到其他源或本地库。

## 一、数据源优先级

| 数据 | 第一优先 | 第二优先 | 兜底 |
|---|---|---|---|
| 日 / 周 / 月 K | StockDB（含复权） | **腾讯 fqkline（含 qfq/hfq）** | 本地 `bt_daily` 聚合 |
| 1 分钟 K | StockDB | **腾讯 mkline (m1)** | 本地 `bt_min` |
| 5/15/30/60 分钟 | StockDB | **腾讯 mkline (m5/m15/m30/m60)** | 本地 `bt_min` 聚合 |
| 实时报价 / 五档 | 新浪（`feed.py`） | 本地收盘价 | — |
| 涨停池 / 梯队 | 东财 | 本地 `ladder` 表 | — |
| 板块 / 概念成分 | StockDB | — | 本地 `stocks.sector`（较粗） |
| 指数蓝图 | **本地重算**（`app/idxblueprint.py`） | — | — |

## 二、各数据源说明

### StockDB（第三方，可选）
- 本机 `127.0.0.1:7899`
- 优点：全周期 + 复权因子 + 板块成分，数据最全
- 风险：**第三方项目，可能被终止**
- 用法：`app/stockdb_source.py`，失败自动跳过

### 腾讯行情（免费，无鉴权）
- 日线：`https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param=sh600000,day,,,320,qfq`
- 分钟：`https://ifzq.gtimg.cn/appstock/app/kline/mkline?param=sh600000,m5,,320`
- 支持：day / week / month（qfq、hfq、不复权）+ m1 / m5 / m15 / m30 / m60
- 成交量单位是「手」，入库时 ×100 转成「股」
- 实现：`app/tencent.py`

### 新浪行情（免费）
- 实时报价、五档盘口
- 实现：`app/feed.py`

### 本地库（最终兜底）
- `bt_daily`：日线（2019 起，不复权）
- `bt_min`：1 分钟（2025 起）
- 实现：`app/multi_kline.py`（周期聚合）

## 三、接口

| 接口 | 说明 |
|---|---|
| `/api/kline_multi?code=&period=&fq=&start=&end=` | 多周期 K 线，按上表优先级自动降级；返回 `source` 字段标明实际来源 |
| `/api/kline?code=&period=` | 历史数据页用，同样带腾讯兜底 |
| `/api/local_codes` | 本地代码清单（离线联调用） |

返回示例：

```json
{"code":"603608","period":"1d","source":"tencent","warn":"","count":320,"bars":[...]}
```

## 四、数据自给：不依赖 StockDB 的更新

### 手动

```bash
# 补最近 10 天日线（全部股票，约 10 分钟）
python3 scripts/sync_tencent.py --days 10

# 只补指定股票
python3 scripts/sync_tencent.py --days 30 --codes 603608,600000
```

### 自动

调度器每天 **15:10** 自动执行一次腾讯日线补全（`scheduler.SCHEDULE["tencent"]`），
即使 StockDB 停用，本地日线也会持续更新。

```python
SCHEDULE = {"pool": "08:00", "ladder_doji": "15:01", "tencent": "15:10"}
```

## 五、能力边界（诚实说明）

| 能力 | StockDB 在线 | StockDB 停用 |
|---|---|---|
| 复权（前/后） | ✅ | ✅ 腾讯日线支持；**分钟线不复权** |
| 分钟历史 | 全量 | 腾讯只给最近 320 根 |
| 板块 / 概念成分 | ✅ | ❌ 只剩行业字段 |
| 指数蓝图（本地版） | ✅ | ✅ **完全不依赖** |
| 原版 `/zslt`（obfuscated） | ✅ | ❌ 仍强依赖（保留为可选） |
| 多周期视图 `/dkb` | ✅ | ✅ 自动切腾讯/本地 |
| 选股 / 回测 / 模拟盘 | 不依赖 | 不依赖 |

## 六、结论

- **核心链路（选股、回测、模拟盘、实时看盘、指数蓝图）已完全不依赖 StockDB**
- 日线可持续自更新（腾讯，15:10 定时）
- 唯一仍依赖第三方的是「概念成分」（身位等指标），以及可选的 `/zslt` 原版页面
