# 08 · 前端说明

## 1. 结构

```
static/
├── index.html          # 壳：侧栏 + 顶栏 + 空 <main id="view"> + toast + 新闻弹窗容器
├── css/app.css         # 全站样式（单文件）
└── js/
    ├── app.js          # 全部逻辑（1853 行）：路由、12 个页面、图表、事件
    └── vendor/echarts.min.js
```

无构建、无 npm、无框架。`<script>` 顺序：先 ECharts，再 `app.js`；`DOMContentLoaded` 后执行 `init()`。

**静态资源版本号**（改前端后必须同步改，否则浏览器用旧缓存）：

```html
<link rel="stylesheet" href="/static/css/app.css?v=20261129s">
<script src="/static/js/vendor/echarts.min.js?v=20261129c"></script>
<script src="/static/js/app.js?v=20261129s"></script>
```

## 2. 运行机制

### 2.1 路由

- 侧栏 12 个入口来自常量 `NAV`，点击改 `location.hash = '#/' + key`；
- `hashchange` → `render()`；`currentRoute()` 校验 hash 是否在 `NAV` 中，非法回落到 `review`；
- 页面标题/副标题取自 `NAV` 的 `label/sub`。

### 2.2 渲染

```js
render()
├─ seq = ++renderSeq                        // 防止旧请求覆盖新页面
├─ 清掉排行页的定时器
├─ 命中 pageCache（15s 内）→ 克隆 <template> 直接渲染
└─ 否则 await pages[route]()                // 返回 HTML 字符串
     ├─ seq 不一致 → 丢弃
     ├─ 存进 pageCache（template + 时间戳）
     ├─ $('#view').replaceChildren(...)     // 整体替换
     ├─ bindPage(route)                     // 逐页绑事件
     └─ 结束进度条
```

- 页面级缓存 `state.pageCache`：15 秒内重复进入同一页不重新请求；
- `refreshPage()` 清空缓存后重渲染（各页「刷新」按钮都走它）；
- 全局状态 `state` 保存跨页数据：`historyCode/historyPeriod/klineCache/poolCache/dojiList/...`。

### 2.3 顶栏与侧栏

| 元素 | 行为 |
|---|---|
| 交易日 `#trade-date` | 启动时 `/api/overview` 写入 `交易日 YYYYMMDD` |
| 市场状态圆点 | 「交易中」加 `live` 类闪烁 |
| 「同步数据」 | `POST /api/data/sync` + 每 2s 轮询 `/api/data/sync/status` —— **两个接口后端都没有实现** |
| 「刷新」 | `POST /api/refresh` + `refreshPage()`（后端实际是空操作） |
| 重要新闻弹窗 | 启动后每 60s 拉 `/api/news?limit=20`，`important` 且未弹过的显示右上角卡片（最多 3 条/轮，20s 自动消失），已读 id 存 `localStorage.ss_seen_news` |

## 3. 12 个页面

| 路由 | 标题 | 主要接口 | 核心内容 |
|---|---|---|---|
| `review` | 复盘总览 | `/api/review/overview`、`/api/review/note` | 今日闸门卡片、情绪周期（指数/成交额/涨跌家数条）、连板天梯、主线题材、龙虎榜、复盘笔记（可保存）、交易统计；支持导出 JSON、锚点标签滚动 |
| `first-board` | 首板选股池 | `/api/pool/first-board?limit=500` | 池1 明细（类型/现价/开盘涨幅/涨幅/涨停时间/换手/竞价占比/回撤/箱30/箱60/触发）；前端搜索过滤；「重新扫描」调**不存在的** `/api/strategy/scan` |
| `doji` | 十字星首板 | `/api/doji/pending`、`/api/doji/scan` | 两个统计行 + 待启动表（连跌/十字星日/距今/剩余窗口）+ 验证表（首板日/间隔/首板涨幅）；点行弹 K 线大图 |
| `rank` | 盘中实时排行 | `/api/rank/live?limit=50` | 合并候选计数、模拟买点横幅、表格（开盘涨幅/涨幅/涨停时间/炸板/封单/成交额/龙头）；自动刷新 10s 可关；「刷新」调 `/api/ladder/refresh` |
| `yijiner` | 一进二选股池 | `/api/pool/yijiner` | 池2 明细；前端按首封时间/①②/代码二次排序；统计 10:00 前首封、无炸板、平均量能 |
| `positions` | 持仓 | `/api/positions`、`/api/trades`、`/api/equity` | 总资产/市值/盈亏/手续费四卡 + 持仓明细 + ECharts 盈亏曲线（数据实际来自恒为空的 `equity` 表） |
| `trades` | 历史成交 | `/api/trades` | 只读成交表 + 累计盈亏（表当前无写入链路） |
| `mytrades` | 我的操作 | `/api/mytrades`、`/curve`、`/context`、`/style` | 记录一笔（方向/代码/日期/时间/价格/股数/备注）、收益曲线（权益+当日盈亏+回撤三联动）、操作记录表（点行看当日盘面特征 + 40 根迷你 K 线）、操作模式长文本编辑 |
| `strategies` | 策略 | `/api/strategies`、`/api/backtest/*`、`/api/mytrades/style` | 回测面板（资金/起止/5 种选池/进度/结果表与曲线）、我的操作风格预览、买入/卖出策略卡（折叠编辑、启用开关、新增弹窗） |
| `ladder` | 涨停梯队 | `/api/ladder` | 按连板分组卡片（首封时间/涨幅/名称/板块/龙头标记/一字/T字/换手标签）+ 板块涨停汇总条形图；「更新梯队」调 `/api/ladder/refresh` |
| `news` | 新闻 | `/api/news?limit=60` | 关联个股云（点击筛选）、含「国家」高亮与过滤、重要标记、正文、原文链接 |
| `history` | 历史数据 | `/api/pool/*`、`/api/stock/{code}`、`/api/kline`、`/api/ticks`、`/api/import/kline` | 左侧今日池列表（搜索）、个股资料卡、8 周期切换（日/周/月/1m/5m/15m/30m/60m/Tick）、K 线主图、CSV 导入导出 |

> 侧栏共 12 个入口，`history` 与其他页面同级，只是顶栏没有额外按钮。

## 4. 图表（全部 ECharts）

| 图表 | 函数 | 结构 |
|---|---|---|
| 持仓盈亏曲线 | `renderEquityChart` | 总资产折线（渐变面积）+ 累计盈亏折线（右轴） |
| 回测曲线 | `renderBacktestChart` | 三 grid：总资产+累计盈亏 / 回撤%（0 轴以上为负，markPoint 标最大回撤）/ 联动十字光标；下方文案给出峰谷日期与金额 |
| 我的操作曲线 | `renderMyTradeCurve` | 三系列：账户权益（面积）、当日盈亏（红涨绿跌柱）、回撤%（右轴） |
| 历史 K 线 | `renderKlineChart` | 三 grid：K 线（含 MA5/10/20/60 + 涨停/跌停三角标记）/ 成交量（红绿柱）/ MACD（DIF/DEA/柱）；`dataZoom` inside + slider，默认显示后 45% |
| 十字星 K 线 | `renderDojiKline` | 弹窗内蜡烛图 + 成交量 + `markArea` 高亮「连跌→十字星→首板」区间；上方文案给出连跌天数/日期/间隔 |
| 迷你 K 线 | `renderMiniKline` | 「我的操作」详情里的 40 根蜡烛 + 成交量 |

通用细节：

- 每次渲染先 `echarts.getInstanceByDom(el).dispose()` 再 `init`，避免实例泄漏；
- `animation: false`，整体偏“行情终端”风格（涨红 `#e23a3a`、跌绿 `#1a9c6b`、主蓝 `#2f80ed`、回撤橙 `#f0a020`）；
- `limitMarkers` 按板块推断涨停幅度（创业板/科创板 20%、北交所 30%、ST 5%、其余 10%），用 `pct_chg` 或 `close/pre_close` 判断；
- ECharts 加载失败时 `ensureEcharts()` 会重试一次并提示（但 `renderDojiKline` 的提示文案仍写“需要联网加载”，实际是本地文件）。

## 5. 交互与轮询小结

| 位置 | 频率 | 说明 |
|---|---|---|
| 排行页 | 10s | `scheduleRank()` → 删 `rank` 缓存 → `render()`；取消勾选即停 |
| 新闻弹窗 | 60s | 见上；另有页面内手动「刷新」`force=1` |
| 回测进度 | 1.5s | `pollBacktest()` 直到 `running=false` |
| 页面缓存 | 15s | 避免切页重复请求 |
| 搜索框 | 实时 | 首板池/历史数据都在前端过滤 DOM，不发请求 |
| CSV 导入 | 手动 | `<input type=file>` 读文本 → `POST /api/import/kline` |
| 复盘导出 | 手动 | 把 `/api/review/overview` 结果下载为 `复盘总览_{date}.json` |

## 5.1 操作反馈：按钮 loading + 悬浮提示（2026-11-29 新增）

之前所有按钮都是「点了没反应」：没有 loading、失败也不提示（`await api()` 抛错后成了未处理的 Promise）。现在统一为三层：

| 层 | 实现 | 作用 |
|---|---|---|
| 提示 | `toast(msg, type, detail)` | 右上角堆叠，4 种类型：`ok`（绿勾）/`err`（红叉）/`warn`（黄叹号）/`info`（蓝 i）；成功 3.2s、错误 9s 自动消失，悬停暂停，可手动关闭；错误会附带后端 `detail` |
| 按钮 | `runAction(btn, fn, {loading, success, error})` | 点击后立刻禁用 + 旋转圈 + 自定义文案，完成后恢复；成功/失败各弹一条提示；同一按钮防重复点击 |
| 兜底 | `api()` + `window.onunhandledrejection` | 网络异常、HTTP 4xx/5xx 都转成带状态码的 `Error`；没有经过 `runAction` 的异步错误也会弹「操作未完成」 |

已接入 `runAction` 的按钮：同步数据、刷新、重新扫描、更新梯队、排行刷新、一进二刷新、十字星重扫、保存笔记、导出复盘、策略保存/删除/新增、记录一笔、删除记录、保存操作模式、新闻刷新、开始回测、CSV 导入。

错误提示示例：

```
✕ 重新扫描失败
  StockDB 未就绪：请先启动 ../stockdb/stockdb.exe（监听 127.0.0.1:7899）
```

![操作反馈预览：四种提示与按钮 loading](toast-preview.png)

> 改动同时把 `index.html` 的资源版本号升到 `?v=20261129u`，避免浏览器用旧 JS/CSS。

## 6. 安全与健壮性

- **转义**：所有动态文本基本都过 `esc()`（`& < > " '`），模板里拼接的 `title` 属性也做了转义；新闻正文额外用 `hlCountry()` 高亮「国家」（先 `esc` 再替换，安全）。
- **XSS 风险点**：`renderBacktestHtml` 等直接拼接数值（`num()` 已 `toFixed`），风险低；若后端返回非预期类型可能显示 `NaN`。
- **同步渲染**：`innerHTML` 一次性插入大表（首板池最多 500 行、排行 50 行），可接受。
- **无重试/无错误边界**：任一 `api()` 抛错，页面显示“加载失败：…”并终止该页渲染（`render()` 的 catch）。
- **常用词的语义**：`'--'` 表示无数据，`'—'` 表示不适用，两者混用。

## 7. 已知前端问题

1. ~~**两个按钮必然报错**：顶栏「同步数据」、首板池「重新扫描」调用了后端不存在的接口~~ —— **2026-11-29 已修复**：后端补了三个接口，按钮现在有 loading 与成功/失败提示。
2. **排行页「刷新」语义错误**：调 `/api/ladder/refresh`（只刷涨停缓存），不会重算排行。
3. **`leaders` 的 `reason` 未定义**：复盘页题材卡片渲染 `x.leader.reason`，但后端 `leaders` 项只有 `sector/code/name/board_count/seal_time/fund/followers/score`，会显示 `undefined` 或空白。
4. **窗口缩放只生效一次**：所有图表用 `window.addEventListener('resize', ..., { once: true })`，之后再缩放不会自适应（切页重建图表才恢复）。
5. **`renderDojiKline` 提示过时**：说“需要联网加载 ECharts”，实际是本地 vendor 文件。
6. **`isYizi` 判定依赖数据**：`seal_time && open_times===0 && open_pct>=9.8`，当 `open_pct` 为空（新浪取不到）时不会标记一字板。
7. **持仓页无卖出信号**：`sell_decision` 后端恒为空，表格也没有该列，卖出规则在页面上不可见。
8. **移动端未适配**：只有 `viewport` meta，布局为固定侧栏 + 多列表格，窄屏体验差。
