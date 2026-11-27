# Small Star Stock

A 股首板 / 一进二 / 十字星复盘与监控面板（本地优先，FastAPI + SQLite + 原生前端）。

> 版本：**version_0.01**

## 预览

![复盘总览](docs/复盘总览.png)

![涨停榜示例](docs/涨停榜示例.jpg)

## 功能

| 模块 | 说明 |
|---|---|
| 复盘总览 | 今日闸门、情绪周期、市场温度、连板天梯、主线题材、龙虎榜、复盘笔记、交易统计 |
| 首板选股池 | `scan_pool1` 的盘后池1：未涨停 + ①下跌后 / ②横盘 |
| 一进二选股池 | `scan_pool1` 的池2：今日首板 + 前30日无涨停 + 涨停前①② |
| 盘中实时排行 | 首板 / 一进二按有效涨幅排序（一进二 +0.5%，同值优先） |
| 十字星首板 | 待启动股池（连跌2/3天 + 红色十字星）+ 已验证池（十字星后1~2日首板） |
| 持仓 | 成本、市值、盈亏、仓位、可用、卖出信号 |
| 策略 | 买入 / 卖出模板分开，隐藏卡片可编辑、可新增多个 |
| 涨停梯队 | 按连板数横向排列，标注每个板块的龙头（时间/封单/连板/跟随四维评分） |
| 历史数据 | 日/周/月/1/5/15/30分钟/Tick，CSV 导入导出 |

## 快速开始

```bash
git clone https://github.com/dalin0/small_star_stock.git
cd small_star_stock

python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

./run.sh
# 浏览器打开 http://127.0.0.1:8008
```

首次启动会自动建库并写入样例数据（`data/small_star.db`）。

## Tushare 配置

不要把 token 提交到仓库。二选一：

**方式一：本地配置文件**

```bash
cp app/config.example.py app/config_local.py
# 编辑 app/config_local.py，填入 TUSHARE_TOKEN
```

**方式二：环境变量**

```bash
export TUSHARE_TOKEN=你的token
./run.sh
```

`app/config_local.py` 与 `.env` 已加入 `.gitignore`。

## 同步真实数据

```bash
# 拉取最近 130 个交易日的沪深主板日线
python3 fetch_tushare.py --days 130
```

也可以点页面右上角的 **「同步数据」**，后台线程同步并显示进度。

数据来源：

- **日线**：Tushare `daily`
- **股票列表 / 名称 / PE / PB / 市值 / 换手**：`stock_basic` 限频时回退新浪列表（缓存 `data/stock_basic.json`，24h）
- **实时指数 / 涨跌家数 / 成交额 / 涨停池 / 龙虎榜**：东方财富
- **交易日**：不依赖 `trade_cal`，从今天往前逐日调 `daily` 探测

> 当前 token 的 `stock_basic` / `trade_cal` 限频约 1 次/小时；限频时股票列表回退新浪，行业字段可能显示“其他”。等限频恢复后删掉 `data/stock_basic.json` 再同步一次即可补全行业。

## 目录

```
small_star_stock/
├── app/
│   ├── main.py            # FastAPI 路由 + 静态服务
│   ├── db.py              # SQLite schema / 查询
│   ├── seed.py            # 样例数据（首次启动）
│   ├── strategy.py        # scan_pool1 / rank / buy / sell / 十字星
│   ├── review.py          # 复盘总览聚合
│   ├── market.py          # 东财实时行情 / 涨停池 / 龙虎榜
│   ├── tushare_source.py  # Tushare 日线同步
│   └── config.py          # token 配置（env / config_local）
├── static/
│   ├── index.html
│   ├── css/app.css
│   └── js/app.js
├── data/                  # 运行期数据库（gitignore）
├── docs/                  # 截图
├── fetch_tushare.py       # 命令行同步
├── run.sh
├── requirements.txt
└── README.md
```

## 说明

- 本项目是**复盘 / 选股 / 监控**工具，不构成投资建议。
- 默认样例数据仅用于演示；接真实数据请先同步 Tushare。
- 后续可接 QMT / xtquant 替换实时行情与交易执行。
