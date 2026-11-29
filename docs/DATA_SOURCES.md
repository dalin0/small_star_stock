# 数据源与 Token

## 零、项目已与 StockDB 解耦（2026-11-29）

- 项目运行时**只读本地 SQLite**（`bt_daily` / `bt_min`），不需要启动 stockdb。
- 需要更新数据时，手动执行一次同步（此时才需要 stockdb 服务在 7899 运行）：
  ```bash
  python scripts/sync_from_stockdb.py daily            # 日线（全部主板，2019 起）
  python scripts/sync_from_stockdb.py minute --start 2025-01-01 --end 2026-11-27
  python scripts/sync_from_stockdb.py stocks           # 全市场股票清单
  ```
- 路由默认 `local,sina,em`：本地没有才去新浪/东财补（分钟数据基本只有本地有）。

# 数据源与 Token

## 一、可用数据源

| 源 | 地址 | 日线 | 分钟 | Token | 说明 |
|---|---|---|---|---|---|
| **StockDB（本地 LGDB）** | 127.0.0.1:7899 | 2019 起全量 | 2025-01 起全量 | 无 | 原始数据 22GB，最完整；回测主力 |
| **东方财富** | push2his.eastmoney.com | 全历史 | **1m 只给最近 1 天**；5/15/30/60m 也仅近期 | **不需要** | 免费公开接口；⚠️ 2026-11-29 实测：当前网络对 `/api/qt/stock/kline/get` 直接重置（同域名 `/` 可访问） |
| **新浪** | money.finance.sina.com.cn | 日线≈4 年（1023 根） | 5/15/30/60 分钟仅近期 | **不需要** | 备用源，实测可用 |
| **同花顺** | d.10jqka.com.cn | 全历史（差分编码） | 无稳定免费接口 | **不需要**（网页接口）；iFinD 需**付费账号** | 日线为差分编码，当前只做连通性探测 |
| **通达信** | pytdx 行情服务器 | 有 | 1m 约最近几个月 | **不需要** | 需 `pip install pytdx`；⚠️ 2026-11-29 实测：能连服务器、能取证券数量（27930），但 `get_security_bars`/`quotes` 返回空（服务端协议较新，老 pytdx 解析不了） |
| **Tushare** | api.tushare.pro | 有（需积分） | `stk_mins` 需高积分 | **需要 token** | 项目已接入，用于日线增量 |

**结论：只有 Tushare 需要 token（项目里已配置或通过环境变量提供）；东财、同花顺、通达信都是免费源，不需要 token。**

## 二、路由顺序

`app/stockdb_source.py:fetch_kline` 按环境变量 `DATA_SOURCES` 依次尝试，默认：

```
DATA_SOURCES=stockdb,em,sina,tdx
```

任一源失败自动换下一个，全部失败返回 `[]`（不抛异常）。

`DATA_SOURCES=em` 就是只用东方财富。

## 三、回测的分钟数据策略

- `bt_min` 本地优先（回测只读这里）
- 本地没有再按 `DATA_SOURCES` 抓，抓不到就**跳过该票**，并累加 `minute_misses`（结果里可见）
- 目前 `bt_min` 已落库：2025-01-02 ~ 2026-11-27，2601 只，398 万根

## 四、覆盖限制（重要）

| 需求 | 现状 |
|---|---|
| 日线 7 年全市场 | 本地只有主板 3194 只；创业板/科创板/北交所未入 `bt_daily` |
| 分钟 2 年 | 本地 2601 只（回测用到的），全市场 5444 只需要按需补 |
| 分钟 2025 之前 | 所有免费源都没有；需付费数据 |

## 五、扩展

```bash
# 用东财补日线（无需 token）
python scripts/sync_history.py --source em --start 20190101

# 只用本地 StockDB 服务
python scripts/sync_history.py --source stockdb
```
