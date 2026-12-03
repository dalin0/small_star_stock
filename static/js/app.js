/* Small Star Stock — 前端 SPA（无构建步骤） */
'use strict';

// ============================== 基础 ==============================
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => Array.from(el.querySelectorAll(s));

const state = {
  route: 'review',
  overview: null,
  rankAuto: true,
  rankTimer: null,
  historyCode: null,
  historyPeriod: '1d',
  historyStocks: [],
  klineCache: {},
  profileCache: {},
  poolCache: null,
  reviewDate: '',
  dojiList: [],
  dojiPending: [],
  dojiVerified: [],
  newsStockFilter: '',
  pageCache: {},
};

const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const num = (v, d = 2) => (v === null || v === undefined || v === '' || isNaN(v) ? '--' : Number(v).toFixed(d));
const pct = (v, d = 2) => (v === null || v === undefined || v === '' || isNaN(v) ? '--' : (Number(v) >= 0 ? '+' : '') + Number(v).toFixed(d) + '%');
const clsPct = (v) => (Number(v) > 0 ? 'up' : Number(v) < 0 ? 'down' : 'flat');
const money = (v) => {
  const n = Number(v);
  if (!isFinite(n)) return '--';
  if (Math.abs(n) >= 1e8) return (n / 1e8).toFixed(2) + ' 亿';
  if (Math.abs(n) >= 1e4) return (n / 1e4).toFixed(1) + ' 万';
  return n.toFixed(0);
};
const periodLabel = (p) => ({ '1d': '日线', '1w': '周线', '1M': '月线', '1m': '1 分', '5m': '5 分', '15m': '15 分', '30m': '30 分', '60m': '60 分', tick: 'Tick' }[p] || p);
const ladderTag = (s) => (s.open_times > 0 ? 'T字板' : (s.seal_time && s.seal_time <= '09:25' ? '一字板' : '换手板'));
const hlCountry = (s) => esc(s).replace(/国家/g, '<mark class="hl-country">国家</mark>');

async function api(path, opts = {}) {
  const res = await fetch(path, opts);
  if (!res.ok) throw new Error(await res.text());
  return res.json();
}

function toast(msg) {
  const t = $('#toast');
  t.textContent = msg;
  t.classList.add('show');
  clearTimeout(toast._t);
  toast._t = setTimeout(() => t.classList.remove('show'), 2200);
}

// ============================== 图标 / 导航 ==============================
const ICONS = {
  review: '<path d="M4 5h16v14H4z"/><path d="M8 9h8"/><path d="M8 13h5"/>',
  news: '<path d="M4 5h16v14H4z"/><path d="M7 9h10"/><path d="M7 13h6"/>',
  doji: '<path d="M12 3v18"/><path d="M8 8h8"/><path d="M8 16h8"/>',
  'first-board': '<path d="M4 19V5"/><path d="M4 19h16"/><path d="M7 15l4-4 3 2 5-6"/>',
  rank: '<path d="M5 20V10"/><path d="M12 20V4"/><path d="M19 20v-7"/>',
  yijiner: '<path d="M12 3l8 4-8 4-8-4 8-4z"/><path d="M4 12l8 4 8-4"/><path d="M4 17l8 4 8-4"/>',
  positions: '<rect x="3" y="6" width="18" height="13" rx="2"/><path d="M3 10h18"/><circle cx="16" cy="14.5" r="1.4"/>',
  strategies: '<path d="M4 7h10"/><circle cx="17" cy="7" r="2"/><path d="M4 17h6"/><circle cx="13" cy="17" r="2"/><path d="M20 7h-1"/><path d="M20 17h-3"/>',
  ladder: '<path d="M4 20h4v-4H4z"/><path d="M10 16h4v-4h-4z"/><path d="M16 12h4V8h-4z"/><path d="M8 20V9"/><path d="M14 16V8"/>',
  history: '<ellipse cx="12" cy="6" rx="8" ry="3"/><path d="M4 6v12c0 1.7 3.6 3 8 3s8-1.3 8-3V6"/><path d="M4 12c0 1.7 3.6 3 8 3s8-1.3 8-3"/>',
};

const isYizi = (r) => !!r.seal_time && (r.open_times || 0) === 0 && (r.open_pct || 0) >= 9.8;

const NAV = [
  { key: 'review', label: '复盘总览', sub: '今日闸门 · 情绪周期 · 连板天梯 · 复盘笔记' },
  { key: 'first-board', label: '首板选股池', sub: '盘后筛选 · 次日首板候选' },
  { key: 'doji', label: '十字星首板', sub: '连续跌 2/3 天 → 红色十字星 → 1~2 日内首板' },
  { key: 'rank', label: '盘中实时排行', sub: '一进二与首板一起按有效涨幅排序' },
  { key: 'yijiner', label: '一进二选股池', sub: '昨日首板 · 今日一进二候选' },
  { key: 'positions', label: '持仓', sub: '成本 / 市值 / 盈亏 / 仓位' },
  { key: 'trades', label: '历史成交', sub: '买入卖出留痕 · 盈亏记录' },
  { key: 'mytrades', label: '我的操作', sub: '买入卖出留痕 · 盘面特征 · 操作模式沉淀' },
  { key: 'strategies', label: '策略', sub: '买入 / 卖出模板，可编辑、可新增' },
  { key: 'blacklist', label: '黑名单', sub: '这些股票不会被买入，也不会出现在选股池' },
  { key: 'blueprint', label: '指数蓝图', sub: '本地重算：全市场 / 行业加权与平权指数（不依赖第三方）' },
  { key: 'dkb', label: '多周期视图', sub: '单只股票的多周期数据表，支持导出' },
  { key: 'ticks', label: '实时行情', sub: '全市场逐笔快照，可按板块/市场筛选' },
  { key: 'orderbook', label: '五档盘口', sub: '一进二池的买卖五档、封单与委比' },
  { key: 'ladder', label: '涨停梯队', sub: '连板分组 + 板块涨停汇总' },
  { key: 'news', label: '新闻', sub: '财经快讯 · 含国家关键词 · 关联股票' },
  { key: 'history', label: '历史数据', sub: '日/周/月/分钟/Tick · CSV 导入导出' },
];

function icon(name) {
  return `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">${ICONS[name] || ''}</svg>`;
}

function renderNav() {
  $('#nav').innerHTML = NAV.map((n) => `
    <div class="nav-item ${state.route === n.key ? 'active' : ''}" data-route="${n.key}">
      ${icon(n.key)}<span>${n.label}</span>
    </div>`).join('');
  $$('.nav-item').forEach((el) => el.addEventListener('click', () => navigate(el.dataset.route)));
}

function navigate(route) {
  if (location.hash === '#/' + route) return render();
  location.hash = '#/' + route;
}

// ============================== 页面 ==============================
const pages = {};

pages['review'] = async () => {
  const [d, eng] = await Promise.all([api('/api/review/overview'), api('/api/engine').catch(() => ({ on: true }))]);
  state.reviewDate = d.date;
  const g = d.gate, e = d.emotion, t = d.temperature;
  const totalLadder = d.ladder.reduce((a, g) => a + g.stocks.length, 0) || 1;
  const ladder = d.ladder.map((grp) => `
    <div class="ladder-group">
      <div class="ladder-head">
        <span class="board-num">${grp.board_count === 1 ? '首板' : grp.board_count + ' 板'}</span>
        <span class="badge">${grp.stocks.length} 家</span>
        <span class="ladder-share">占 ${(grp.stocks.length / totalLadder * 100).toFixed(1)}%</span>
      </div>
      <div class="ladder-cards">
        ${grp.stocks.map((s) => `
          <div class="ladder-card ${s.is_leader ? 'is-leader' : ''}">
            <div class="lc-top"><span class="lc-time">${esc(s.seal_time || '--')}</span><span class="lc-pct ${clsPct(s.gain * 100)}">${pct(s.gain * 100)}</span></div>
            <div class="lc-name" title="${esc(s.name)}">${esc(s.name)}</div>
            <div class="lc-bottom"><span class="lc-sector">${esc(s.sector)}</span>${s.is_leader ? '<span class="lc-king">龙头</span>' : `<span class="lc-tag">${ladderTag(s)}</span>`}</div>
          </div>`).join('')}
      </div>
    </div>`).join('');
  const themes = d.themes.map((x) => `
    <div class="theme-item">
      <div class="theme-head"><b>${esc(x.sector)}</b><span>${x.count} 家</span></div>
      <div class="theme-leader">${x.leader ? `<span class="badge badge-buy">龙头</span> <b>${esc(x.leader.name)}</b> <span class="muted">${esc(x.leader.reason)}</span>` : '<span class="muted">暂无龙头</span>'}</div>
      <div class="theme-stocks">${x.stocks.map((s) => `<span class="chip">${esc(s)}</span>`).join('')}</div>
    </div>`).join('');
  const dragon = d.dragon.map((x) => `
    <tr><td class="code">${x.code}</td><td>${esc(x.name)}</td><td>${esc(x.sector)}</td>
    <td class="num ${clsPct(x.pct)}">${pct(x.pct)}</td><td class="num">${num(x.amount)} 亿</td>
    <td class="num ${clsPct(x.net)}">${num(x.net)} 亿</td><td class="muted">${esc(x.reason || '')}</td></tr>`).join('');
  return `
    <div class="review-top">
      <div class="tabs review-tabs">
        <button class="tab active" data-anchor="rv-gate">复盘总览</button>
        <button class="tab" data-anchor="rv-theme">主线题材</button>
        <button class="tab" data-anchor="rv-dragon">龙虎榜</button>
        <button class="tab" data-anchor="rv-note">复盘笔记</button>
        <button class="tab" data-anchor="rv-trade">交易统计</button>
      </div>
      <div class="row-gap">
        <span class="trade-date">本地 ${d.date} · 行情 ${e.market_date || ''} ${e.updated_at || '样例'}</span>
        <button class="btn btn-ghost" id="rv-refresh">刷新</button>
        <button class="btn ${eng.on ? 'btn-ghost' : 'btn-primary'}" id="rv-toggle-engine" title="关闭后模拟盘自动买卖与定时任务暂停，网页仍可正常浏览">${eng.on ? '⏸ 暂停自动运行' : '▶ 恢复自动运行'}</button>
        <button class="btn btn-ghost" id="rv-export">导出复盘</button>
      </div>
    </div>

    <div class="card gate-card" id="rv-gate">
      <div class="gate-grid">
        <div class="gate-left">
          <div class="gate-eyebrow">今日闸门 · 盘中实时</div>
          <div class="gate-score"><span class="score-num">${g.score}</span><span class="score-label">${g.label}</span></div>
          <div class="gate-desc">${esc(e.desc)}</div>
          <div class="gate-note">${esc(g.note)}</div>
        </div>
        <div class="gate-metrics">
          <div class="gm"><span>涨停</span><b>${g.limit_up}</b><i class="${g.limit_up >= 20 ? 'ok' : 'bad'}">${g.limit_up >= 20 ? '达标' : '不足'}</i></div>
          <div class="gm"><span>跌停</span><b>${g.limit_down}</b><i class="${g.limit_down >= 20 ? 'bad' : 'ok'}">${g.limit_down >= 20 ? '未低于20' : '正常'}</i></div>
          <div class="gm"><span>炸板</span><b>${g.broken}</b><i>${g.limit_up + g.broken ? (g.broken / (g.limit_up + g.broken) * 100).toFixed(1) + '%' : '--'}</i></div>
          <div class="gm"><span>连板高度</span><b>${g.height} 板</b><i>梯队最高</i></div>
          <div class="gm"><span>首板 / 2板+</span><b>${g.first_board} / ${g.two_plus}</b><i>晋级 ${t.promotion}%</i></div>
          <div class="gm"><span>两市成交额</span><b>${num(e.amount, 0)} 亿</b><i>${e.amount_sh ? '沪 ' + num(e.amount_sh, 0) + ' · 深 ' + num(e.amount_sz, 0) : '两市合计'}</i></div>
        </div>
        <div class="gate-actions">
          <div class="ga"><span>总仓位上限</span><b>${g.position_limit}/100</b></div>
          <div class="ga"><span>允许动作</span><b class="blue">${g.allow}</b></div>
          <div class="ga"><span>口径</span><p>${esc(g.allow_desc)}</p></div>
          <div class="ga"><span>情绪分</span><b>${e.score}<small style="font-weight:400;color:#8b94a6"> /100 · ${esc(e.label)}</small></b></div>
        </div>
      </div>
      <div class="gate-extra">
        ${e.indexes && e.indexes.length ? `<div class="index-grid">
          ${e.indexes.map((x) => `<div class="index-item"><span>${x.name}</span><b class="${clsPct(x.pct)}">${num(x.value, 2)}</b><i class="${clsPct(x.pct)}">${x.change >= 0 ? '+' : ''}${num(x.change, 2)}（${pct(x.pct)}）</i></div>`).join('')}
        </div>` : ''}
        <div class="breadth">
          <div class="breadth-head"><span>涨跌家数（两市）</span><span>上涨 <b class="up">${e.up}</b> · 平盘 <b class="flat">${e.flat}</b> · 下跌 <b class="down">${e.down}</b></span></div>
          <div class="breadth-bar">
            <span class="up" style="width:${(e.up / (e.up + e.down + e.flat) * 100).toFixed(1)}%"></span>
            <span class="flat" style="width:${(e.flat / (e.up + e.down + e.flat) * 100).toFixed(1)}%"></span>
            <span class="down" style="width:${(e.down / (e.up + e.down + e.flat) * 100).toFixed(1)}%"></span>
          </div>
        </div>
        <div class="temp-row">
          <div class="temp-item"><span>晋级率</span><b>${t.promotion}%</b></div>
          <div class="temp-item"><span>昨日涨停溢价</span><b class="${clsPct(t.premium)}">${pct(t.premium)}</b></div>
          <div class="temp-item"><span>红盘率</span><b>${t.red_rate}%</b></div>
          <div class="temp-item"><span>大面率</span><b>${t.big_loss}%</b></div>
        </div>
      </div>
    </div>

    <div class="card" id="rv-ladder" style="margin-top:16px">
      <div class="card-head"><div><div class="card-title">连板天梯</div><div class="card-sub">实时涨停池（今日）· 按连板数从高到低</div></div></div>
      <div class="ladder-themes">${d.themes.slice(0, 9).map((t) => `<span class="theme-pill">${esc(t.sector)}<b>${t.count}</b></span>`).join('')}</div>
      <div class="ladder-groups">${ladder || '<div class="empty">暂无梯队</div>'}</div>
    </div>
    <div class="card" id="rv-theme" style="margin-top:16px">
      <div class="card-head"><div><div class="card-title">主线题材</div><div class="card-sub">按涨停数取前 12 个板块 · 每板块前 6 只 · 标注板块龙头</div></div></div>
      <div class="theme-list">${themes || '<div class="empty">暂无题材</div>'}</div>
    </div>

    <div class="card" id="rv-dragon" style="margin-top:16px">
      <div class="card-head"><div><div class="card-title">龙虎榜</div><div class="card-sub">东财龙虎榜 · 净买入为真实值（今日未发布时取最近一日）</div></div></div>
      <div class="table-wrap"><table class="table">
        <thead><tr><th>代码</th><th>名称</th><th>板块</th><th class="num">涨幅</th><th class="num">成交额</th><th class="num">净买入</th><th>上榜原因</th></tr></thead>
        <tbody>${dragon}</tbody>
      </table></div>
    </div>

    <div class="card" id="rv-note" style="margin-top:16px">
      <div class="card-head"><div><div class="card-title">复盘笔记</div><div class="card-sub">${d.date} · 自动保存到本地</div></div><button class="btn btn-primary" id="rv-save-note">保存笔记</button></div>
      <div style="padding:14px 16px"><textarea class="textarea" id="rv-note-text" rows="6" placeholder="今天的主线、龙头、明日计划…">${esc(d.note || '')}</textarea></div>
    </div>

    <div class="card" id="rv-trade" style="margin-top:16px">
      <div class="card-head"><div><div class="card-title">交易统计</div><div class="card-sub">来自当前持仓</div></div></div>
      <div class="stat-row" style="padding:14px 16px 0">
        <div class="stat"><div class="stat-label">持仓数</div><div class="stat-value">${d.trade.positions}</div></div>
        <div class="stat"><div class="stat-label">持仓市值</div><div class="stat-value">${money(d.trade.total_pv)}</div></div>
        <div class="stat"><div class="stat-label">总盈亏</div><div class="stat-value ${clsPct(d.trade.total_pnl)}">${money(d.trade.total_pnl)}</div></div>
        <div class="stat"><div class="stat-label">胜率</div><div class="stat-value">${d.trade.win_rate}%</div></div>
      </div>
    </div>`;
};

pages['doji'] = async () => {
  const [pending, verified] = await Promise.all([api('/api/doji/pending'), api('/api/doji/scan')]);
  const p = pending.list;
  const v = verified.list;
  state.dojiPending = p;
  state.dojiVerified = v;
  state.dojiList = [...v, ...p];
  const p2 = p.filter((r) => r.down_days === 2).length;
  const p3 = p.filter((r) => r.down_days === 3).length;
  const avgGap = v.length ? v.reduce((a, r) => a + r.gap, 0) / v.length : 0;
  const pendingBody = p.map((r) => `
    <tr>
      <td class="code">${r.code}</td>
      <td>${esc(r.name)}</td>
      <td>${esc(r.sector)}</td>
      <td class="num">${r.down_days} 天</td>
      <td>${r.doji_date}</td>
      <td class="num">${r.days_since === 0 ? '今天' : r.days_since + ' 天前'}</td>
      <td class="num">${r.window_left} 天</td>
      <td class="num">${num(r.price)}</td>
      <td class="num ${clsPct(r.pct)}">${pct(r.pct)}</td>
      <td><button class="btn btn-sm" data-kline="${r.code}" data-kind="pending">查看K线</button></td>
    </tr>`).join('');
  const verifiedBody = v.map((r) => `
    <tr>
      <td class="code">${r.code}</td>
      <td>${esc(r.name)}</td>
      <td>${esc(r.sector)}</td>
      <td class="num">${r.down_days} 天</td>
      <td>${r.doji_date}</td>
      <td>${r.board_date}</td>
      <td class="num">${r.gap} 天</td>
      <td class="num ${clsPct(r.board_pct)}">${pct(r.board_pct)}</td>
      <td class="num ${clsPct(r.pct)}">${pct(r.pct)}</td>
      <td><button class="btn btn-sm" data-kline="${r.code}" data-kind="verified">查看K线</button></td>
    </tr>`).join('');
  return `
    <div class="stat-row">
      <div class="stat"><div class="stat-label">待启动</div><div class="stat-value">${p.length}</div><div class="stat-sub">十字星已出，等首板</div></div>
      <div class="stat"><div class="stat-label">已验证</div><div class="stat-value">${v.length}</div><div class="stat-sub">十字星后已首板</div></div>
      <div class="stat"><div class="stat-label">待启动连跌</div><div class="stat-value sm">2天 ${p2} · 3天 ${p3}</div><div class="stat-sub">连跌天数分布</div></div>
      <div class="stat"><div class="stat-label">平均间隔</div><div class="stat-value">${num(avgGap, 1)} 天</div><div class="stat-sub">十字星 → 首板</div></div>
    </div>

    <div class="card">
      <div class="card-head">
        <div><div class="card-title">十字星首板待启动股池</div><div class="card-sub">连续跌 2/3 天 → 红色十字星（最近 1~2 根内）→ 等 1~2 日内首板</div></div>
        <button class="btn btn-primary" id="doji-refresh">重新扫描</button>
      </div>
      <div class="table-wrap"><table class="table">
        <thead><tr><th>代码</th><th>名称</th><th>板块</th><th class="num">连跌</th><th>十字星</th><th class="num">距今天数</th><th class="num">剩余窗口</th><th class="num">现价</th><th class="num">涨幅</th><th>K线</th></tr></thead>
        <tbody>${pendingBody || '<tr><td colspan="10" class="empty">暂未命中</td></tr>'}</tbody>
      </table></div>
      <div class="table-foot">红色十字星：收盘 &gt; 开盘、实体 ≤ 0.6%、上下影线明显；剩余窗口 = 还能等首板的天数</div>
    </div>

    <div class="card" style="margin-top:16px">
      <div class="card-head">
        <div><div class="card-title">十字星首板验证</div><div class="card-sub">十字星后 1~2 日内已出现首板（已验证形态）</div></div>
      </div>
      <div class="table-wrap"><table class="table">
        <thead><tr><th>代码</th><th>名称</th><th>板块</th><th class="num">连跌</th><th>十字星</th><th>首板</th><th class="num">间隔</th><th class="num">首板涨幅</th><th class="num">现价涨幅</th><th>K线</th></tr></thead>
        <tbody>${verifiedBody || '<tr><td colspan="10" class="empty">暂未命中</td></tr>'}</tbody>
      </table></div>
      <div class="table-foot">首板：涨停且前 30 日无涨停；验证池用于回看形态是否有效</div>
    </div>`;
};

pages['first-board'] = async () => {
  const data = await api('/api/pool/first-board?limit=500');
  const all = data.list || [];
  const total = data.total || all.length;
  const rows = all;
  const avgDd = all.length ? all.reduce((a, r) => a + (r.pullback || 0), 0) / all.length : 0;
  const t1 = all.filter((r) => (r.trigger || '').includes('①')).length;
  const t2 = all.filter((r) => (r.trigger || '').includes('②')).length;
  const body = rows.map((r) => `
    <tr data-code="${r.code}" data-name="${esc(r.name)}">
      <td class="num">${r.rank}</td>
      <td class="code">${r.code}</td>
      <td>${esc(r.name)}</td>
      <td>${esc(r.sector)}</td>
      <td><span class="badge badge-blue">首板候选</span>${isYizi(r) ? ' <span class="badge badge-yizi">一字板</span>' : ''}</td>
      <td class="num">${num(r.price)}</td>
      <td class="num ${clsPct(r.open_pct)}">${pct(r.open_pct)}</td>
      <td class="num ${clsPct(r.pct)}">${pct(r.pct)}</td>
      <td>${r.seal_time ? `<b>${esc(r.seal_time)}</b>` : '--'}</td>
      <td class="num">${num(r.turnover)}%</td>
      ${aucCell(r, 'fb')}
      <td class="num">${r.zhaban_rate == null ? '--' : Number(r.zhaban_rate).toFixed(2) + '%'}</td>
      <td class="num">${r.seal_rate == null ? '--' : Number(r.seal_rate).toFixed(2) + '%'}</td>
      <td>${levelBadge(r.level)}</td>
      <td class="num">${num((r.pullback || 0) * 100, 1)}%</td>
      <td class="num">${num((r.box30 || 0) * 100, 1)}%</td>
      <td class="num">${num((r.box60 || 0) * 100, 1)}%</td>
      <td><span class="badge badge-line">${esc(r.trigger)}</span></td>
    </tr>`).join('');
  return `
    <div class="stat-row">
      <div class="stat"><div class="stat-label">候选数量</div><div class="stat-value">${total}</div><div class="stat-sub">池1 · scan_pool1</div></div>
      <div class="stat"><div class="stat-label">平均回撤</div><div class="stat-value">${num(avgDd * 100, 1)}%</div><div class="stat-sub">距 120 日高点</div></div>
      <div class="stat"><div class="stat-label">触发分布</div><div class="stat-value sm">① ${t1} · ② ${t2}</div><div class="stat-sub">下跌后 / 横盘</div></div>
      <div class="stat"><div class="stat-label">说明</div><div class="stat-value sm">T+1 观察</div><div class="stat-sub">按涨幅降序</div></div>
    </div>
    <div class="card">
      <div class="card-head">
        <div><div class="card-title">首板候选</div><div class="card-sub">scan_pool1：未涨停 + ①下跌后 / ②横盘（共 ${total} 只，显示前 ${rows.length}）· 竞价占比=9:25量/昨量，无分钟缓存的票显示 —</div></div>
        <div class="row-gap">
          <input class="input search" id="fb-search" placeholder="搜索代码 / 名称">
          <button class="btn btn-primary" id="fb-scan">重新扫描</button>
        </div>
      </div>
      <div class="table-wrap"><table class="table" id="fb-table">
        <thead><tr><th class="num">#</th><th>代码</th><th>名称</th><th>板块</th><th>类型</th><th class="num">现价</th><th class="num">开盘涨幅</th><th class="num">涨幅</th><th>涨停时间</th><th class="num">换手</th><th class="num">竞价占比</th><th class="num">炸板率</th><th class="num">封板率</th><th>活跃度</th><th class="num">回撤</th><th class="num">箱30</th><th class="num">箱60</th><th>触发</th></tr></thead>
        <tbody>${body}</tbody>
      </table></div>
      <div class="table-foot">回撤 = 距 120 日高点；箱30/箱60 = 箱体振幅；数据由 scan_pool1 逻辑扫描生成</div>
    </div>`;
};

function levelBadge(level) {
  if (!level) return '--';
  const cls = level === '活跃' ? 'ar-good' : (level === '冷清' ? 'ar-dim' : '');
  return `<span class="${cls}">${esc(level)}</span>`;
}

function aucCell(r, kind) {
  const v = r.auc_ratio;
  if (v == null) return '<td class="num muted" title="9:25 竞价占比（盘中 9:25~9:35 才有）">—</td>';
  const p = (v * 100).toFixed(1) + '%';
  let cls = '';
  if (kind === 'yj') {
    if (v >= 0.10 && v <= 0.25) cls = 'ar-good';
    else if (v < 0.03 || v > 0.25) cls = 'ar-warn';
  } else {
    if (v >= 0.10) cls = 'ar-good';
    else if (v < 0.03) cls = 'ar-dim';
  }
  return `<td class="num ${cls}"><b>${p}</b></td>`;
}

pages['rank'] = async () => {
  const data = await api('/api/rank/live?limit=50');
  const rows = data.list || [];
  const first = data.first != null ? data.first : rows.filter((r) => r.pool_label === '首板').length;
  const second = data.second != null ? data.second : rows.filter((r) => r.pool_label === '一进二').length;
  const broken = data.broken != null ? data.broken : rows.filter((r) => (r.open_times || 0) > 0).length;
  const body = rows.map((r, i) => `
    <tr>
      <td class="num">${r.is_buy ? '<span class="buy-mark">买</span>' : ''}${r.rank || (i + 1)}</td>
      <td class="code">${r.code}</td>
      <td>${esc(r.name)}</td>
      <td>${esc(r.sector)}</td>
      <td><span class="badge ${r.pool_label === '一进二' ? 'badge-amber' : 'badge-blue'}">${esc(r.pool_label || '首板')}</span>${isYizi(r) ? ' <span class="badge badge-yizi">一字板</span>' : ''}</td>
      <td class="num">${num(r.price, 2)}</td>
      <td class="num ${clsPct(r.open_pct)}">${pct(r.open_pct)}</td>
      <td class="num ${clsPct(r.pct)}">${pct(r.pct)}</td>
      <td class="num"><b>${esc(r.seal_time || '--')}</b>${r.seal_time && (r.open_times||0) > 0 && !r.seal_live ? '<i class="si-tag" title="炸板后重新封板，这里显示的是首次封板时间">首封</i>' : ''}</td>
      <td class="num">${num(r.turnover, 2)}%</td>
      ${aucCell(r, r.pool_label === '一进二' ? 'yj' : 'fb')}
      <td class="num">${r.zhaban_rate == null ? '--' : Number(r.zhaban_rate).toFixed(2) + '%'}</td>
      <td class="num">${r.seal_rate == null ? '--' : Number(r.seal_rate).toFixed(2) + '%'}</td>
      <td>${levelBadge(r.level)}</td>
      <td class="num">${r.pullback == null ? '--' : num(r.pullback * 100, 1) + '%'}</td>
      <td class="num">${r.box30 == null ? '--' : num(r.box30 * 100, 1) + '%'}</td>
      <td class="num">${r.box60 == null ? '--' : num(r.box60 * 100, 1) + '%'}</td>
      <td><span class="badge badge-line">${esc(r.trigger || '--')}</span></td>
      <td>${(r.open_times || 0) > 0 ? `<span class="badge badge-amber">炸板 ${r.open_times} 次</span>` : '<span class="badge">否</span>'}</td>
      <td class="num">${r.fund != null ? num(r.fund, 2) + ' 亿' : '--'}</td>
      <td class="num">${r.amount != null ? num(r.amount, 2) + ' 亿' : '--'}</td>
      <td>${r.is_leader ? '<span class="lc-king">龙头</span>' : '<span class="muted">—</span>'}</td>
    </tr>`).join('');
  return `
    <div class="stat-row">
      <div class="stat"><div class="stat-label">合并候选</div><div class="stat-value">${data.total}</div><div class="stat-sub">首板 + 一进二 · 去重</div></div>
      <div class="stat"><div class="stat-label">首板</div><div class="stat-value">${first}</div><div class="stat-sub">池1</div></div>
      <div class="stat"><div class="stat-label">一进二</div><div class="stat-value">${second}</div><div class="stat-sub">池2</div></div>
      <div class="stat"><div class="stat-label">炸板</div><div class="stat-value">${broken}</div><div class="stat-sub">开板过的</div></div>
    </div>
    <div id="rank-book" data-code="${data.target ? esc(data.target.code) : ''}"></div>
    ${data.target ? `<div class="buy-banner">盘中模拟买入：<b>${esc(data.target.name)}</b> ${esc(data.target.code)} · ${esc(data.target.pool_label)} · 首封 ${esc(data.target.seal_time || '--')} · 开盘 ${pct(data.target.open_pct)} / 收盘 ${pct(data.target.pct)}</div>` : (data.blocked ? `<div class="buy-banner" style="background:#fff7e6;border-color:#ffe0a3;color:#8a5a00">${esc(data.blocked)}</div>` : '')}
    <div class="card">
      <div class="card-head">
        <div><div class="card-title">盘中实时排行</div><div class="card-sub">首板 + 一进二 · 按有效涨幅排序（一进二 +0.5%）· 工作日开盘阶段实时刷新</div></div>
        <div class="row-gap">
          <label class="check"><input type="checkbox" id="rank-auto" ${state.rankAuto ? 'checked' : ''}> 自动刷新 10s</label>
          <button class="btn btn-ghost" id="rank-refresh">刷新</button>
        </div>
      </div>
      <div class="table-wrap"><table class="table">
        <thead><tr><th class="num">#</th><th>代码</th><th>名称</th><th>板块</th><th>类型</th><th class="num">现价</th><th class="num">开盘涨幅</th><th class="num">涨幅</th><th class="num">涨停时间</th><th class="num">换手</th><th class="num">竞价占比</th><th class="num">炸板率</th><th class="num">封板率</th><th>活跃度</th><th class="num">回撤</th><th class="num">箱30</th><th class="num">箱60</th><th>触发</th><th>炸板</th><th class="num">封单</th><th class="num">成交额</th><th>龙头</th></tr></thead>
        <tbody>${body || '<tr><td colspan="12" class="empty">暂无候选</td></tr>'}</tbody>
      </table></div>
      <div class="table-foot">更新 ${data.updated_at} · 共 ${data.total} 只 · 显示前 ${rows.length} 只 · 首板 + 一进二 合并去重，不包含 3 板及以上</div>
    </div>`;
};

pages['yijiner'] = async () => {
  const rows = (await api('/api/pool/yijiner')).slice().sort((a, b) =>
    (a.seal_time || '99:99').localeCompare(b.seal_time || '99:99')
    || (a.both ? 0 : 1) - (b.both ? 0 : 1)
    || String(a.code).localeCompare(String(b.code)));
  const early = rows.filter((r) => r.seal_time && r.seal_time <= '10:00').length;
  const noBroken = rows.filter((r) => !r.open_times).length;
  const avgVol = rows.length ? rows.reduce((a, r) => a + (r.vol_ratio || 0), 0) / rows.length : 0;
  const body = rows.map((r) => `
    <tr>
      <td class="num">${r.rank}</td>
      <td class="code">${r.code}</td>
      <td>${esc(r.name)}</td>
      <td>${esc(r.sector)}</td>
      <td><span class="badge badge-amber">一进二</span>${isYizi(r) ? ' <span class="badge badge-yizi">一字板</span>' : ''}</td>
      <td class="num">${num(r.price)}</td>
      <td class="num ${clsPct(r.open_pct)}">${pct(r.open_pct)}</td>
      <td class="num ${clsPct(r.pct)}">${pct(r.pct)}</td>
      <td><b>${esc(r.seal_time || '--')}</b></td>
      <td class="num">${num(r.turnover)}%</td>
      <td class="num">${r.zhaban_rate == null ? '--' : Number(r.zhaban_rate).toFixed(2) + '%'}</td>
      <td class="num">${r.seal_rate == null ? '--' : Number(r.seal_rate).toFixed(2) + '%'}</td>
      <td>${levelBadge(r.level)}</td>
      ${aucCell(r, 'yj')}
      <td>${r.open_times > 0 ? `<span class="badge badge-amber">炸板 ${r.open_times} 次</span>` : '<span class="badge">否</span>'}</td>
      <td class="num">${num(r.vol_ratio, 2)}</td>
      <td><span class="badge badge-line">${esc(r.trigger || '--')}</span></td>
    </tr>`).join('');
  return `
    <div class="stat-row">
      <div class="stat"><div class="stat-label">一进二候选</div><div class="stat-value">${rows.length}</div><div class="stat-sub">池2 · 明日一进二候选</div></div>
      <div class="stat"><div class="stat-label">10:00 前首封</div><div class="stat-value">${early}</div><div class="stat-sub">越早越强</div></div>
      <div class="stat"><div class="stat-label">无炸板</div><div class="stat-value">${noBroken}</div><div class="stat-sub">封得死</div></div>
      <div class="stat"><div class="stat-label">平均量能</div><div class="stat-value">${num(avgVol, 2)}</div><div class="stat-sub">今量 / 5 日均量</div></div>
    </div>
    <div class="card">
      <div class="card-head">
        <div><div class="card-title">一进二候选</div><div class="card-sub">scan_pool1：当日首板 + ①/② · 明日一进二候选 · 竞价占比 10%~25% 为最优区（绿），<3% 或 >25% 标红</div></div>
        <button class="btn btn-ghost" id="yj-refresh">刷新</button>
      </div>
      <div class="table-wrap"><table class="table">
        <thead><tr><th class="num">#</th><th>代码</th><th>名称</th><th>板块</th><th>类型</th><th class="num">现价</th><th class="num">开盘涨幅</th><th class="num">涨幅</th><th>首封时间</th><th class="num">换手</th><th class="num">炸板率</th><th class="num">封板率</th><th>活跃度</th><th class="num">竞价占比</th><th>炸板</th><th class="num">量能比</th><th>形态</th></tr></thead>
        <tbody>${body || '<tr><td colspan="17" class="empty">暂无一进二候选</td></tr>'}</tbody>
      </table></div>
      <div class="table-foot">候选来自池2（scan_pool1 当日首板 + ①/②），明日盘中盯一进二</div>
    </div>`;
};

pages['positions'] = async () => {
  const [data, tr, eq, rk, rc] = await Promise.all([api('/api/positions'), api('/api/trades'), api('/api/equity'),
    api('/api/risk').catch(() => null), api('/api/recorder').catch(() => null)]);
  const s = data.summary;
  const body = data.list.map((r) => `
    <tr>
      <td class="code">${r.code}</td><td>${esc(r.name)}</td><td>${esc(r.sector)}</td>
      <td class="num">${r.volume}</td><td class="num">${r.available}</td>
      <td class="num ${clsPct(r.entry_pct)}">${pct(r.entry_pct)}</td>
      <td class="num">${num(r.cost)}</td><td class="num">${num(r.price)}</td>
      <td class="num">${money(r.market_value)}</td>
      <td class="num">${money(r.fee || 0)}</td>
      <td class="num ${clsPct(r.pnl)}">${money(r.pnl)}</td>
      <td class="num ${clsPct(r.pnl_pct)}">${pct(r.pnl_pct)}</td>
      <td class="num">${num(r.weight, 1)}%</td>
    </tr>`).join('');
  state.equity = eq;
  return `
    <div class="stat-row">
      <div class="stat"><div class="stat-label">总资产</div><div class="stat-value">${money(s.total_asset)}</div><div class="stat-sub">全仓 · 现金 ${money(s.cash)}</div></div>
      <div class="stat"><div class="stat-label">持仓市值</div><div class="stat-value">${money(s.total_mv)}</div><div class="stat-sub">仓位 ${s.position_pct}%</div></div>
      <div class="stat"><div class="stat-label">总盈亏</div><div class="stat-value ${clsPct(s.total_pnl)}">${money(s.total_pnl)}</div><div class="stat-sub">${pct(s.total_pnl_pct)} · 含手续费</div></div>
      <div class="stat"><div class="stat-label">手续费</div><div class="stat-value">${money(s.total_fee || 0)}</div><div class="stat-sub">万 0.8 双边</div></div>
    </div>
    <div class="card">
      <div class="card-head"><div><div class="card-title">持仓明细</div><div class="card-sub">模拟盘按策略自动交易 · 共 ${data.list.length} 只 · 每日 9:25 判一字（行情未到则顺延到 9:26 起任一时点）、9:30 后按 9.7% 触发买入</div></div></div>
      <div class="table-wrap"><table class="table">
        <thead><tr><th>代码</th><th>名称</th><th>板块</th><th class="num">持仓</th><th class="num">可用</th><th class="num">买入涨幅</th><th class="num">成本</th><th class="num">现价</th><th class="num">市值</th><th class="num">手续费</th><th class="num">盈亏</th><th class="num">盈亏%</th><th class="num">仓位</th></tr></thead>
        <tbody>${body || '<tr><td colspan="11" class="empty">暂无持仓</td></tr>'}</tbody>
      </table></div>
    </div>
    <div class="card" style="margin-top:16px">
      <div class="card-head"><div><div class="card-title">风控与录制</div>
        <div class="card-sub">借鉴 vnpy RiskManager / DataRecorder</div></div>
        <span class="badge ${rk && rk.ok ? 'badge-green' : 'badge-amber'}">${rk && rk.ok ? '风控正常' : '已触发限制'}</span></div>
      <div class="stat-row" style="padding:6px 16px 14px">
        <div class="stat"><div class="stat-label">日亏上限</div><div class="stat-value">${rk ? (rk.config.daily_loss_limit > 0 ? rk.config.daily_loss_limit + '%' : '已关闭') : '-'}</div><div class="stat-sub">当日已实现 ${rk ? money(rk.stats.realized_pnl) : '-'}</div></div>
        <div class="stat"><div class="stat-label">连亏停手</div><div class="stat-value">${rk ? rk.config.max_streak_loss : '-'} 笔</div><div class="stat-sub">当前连亏 ${rk ? rk.stats.loss_streak : 0} 笔</div></div>
        <div class="stat"><div class="stat-label">行情录制</div><div class="stat-value">${rc && rc.enabled ? '开启' : '关闭'}</div><div class="stat-sub">${rc ? rc.watch + ' 只 · 每 ' + rc.interval + ' 秒' : '-'}</div></div>
        <div class="stat"><div class="stat-label">已录数据</div><div class="stat-value">${rc ? rc.tick_rows : 0}</div><div class="stat-sub">分钟线 ${rc ? rc.bar_rows : 0} 根</div></div>
      </div>
    </div>
    <div class="card" style="margin-top:16px">
      <div class="card-head"><div><div class="card-title">盈亏曲线</div><div class="card-sub">总资产 + 累计盈亏</div></div></div>
      <div id="equity-chart" class="chart" style="height:320px"></div>
    </div>`;
};

function renderEquityChart(eq) {
  const el = $('#equity-chart');
  if (!el || !window.echarts) return;
  const old = echarts.getInstanceByDom(el);
  if (old) old.dispose();
  const chart = echarts.init(el);
  const rows = eq || [];
  const dates = rows.map((x) => String(x.trade_date).slice(5));
  const asset = rows.map((x) => Number(x.total_asset));
  // 初始本金
  const cap = rows.length ? (Number(rows[0].total_asset) - Number(rows[0].pnl || 0)) : 0;
  // 收益率（同花顺式）
  const ret = asset.map((v) => (cap > 0 ? +(((v / cap) - 1) * 100).toFixed(2) : 0));
  chart.setOption({
    animation: false,
    grid: { left: 70, right: 60, top: 34, bottom: 30 },
    legend: { top: 2, left: 10, textStyle: { fontSize: 10, color: '#666' }, itemWidth: 14, itemHeight: 8 },
    tooltip: { trigger: 'axis', axisPointer: { type: 'cross' }, backgroundColor: 'rgba(255,255,255,.97)', borderColor: '#e6e9ee', textStyle: { color: '#333', fontSize: 11 },
      formatter: (ps) => {
        if (!ps || !ps.length) return '';
        const i = ps[0].dataIndex;
        const a = asset[i], r = ret[i];
        return `<div style="line-height:1.7">${rows[i].trade_date}<br>总资产 <b>${Number(a).toFixed(0)}</b><br>收益率 <b style="color:${r >= 0 ? '#e23a3a' : '#1a9c6b'}">${r >= 0 ? '+' : ''}${r}%</b></div>`;
      } },
    xAxis: { type: 'category', data: dates, boundaryGap: false, axisLine: { lineStyle: { color: '#e6e9ee' } }, axisTick: { show: false }, axisLabel: { color: '#8b94a6', fontSize: 10 } },
    yAxis: [
      { type: 'value', scale: true, name: '总资产', nameTextStyle: { fontSize: 9, color: '#8b94a6' },
        axisLabel: { color: '#8b94a6', fontSize: 10 }, splitLine: { lineStyle: { color: '#f0f2f5' } } },
      { type: 'value', scale: true, name: '收益率', nameTextStyle: { fontSize: 9, color: '#8b94a6' },
        axisLabel: { color: '#8b94a6', fontSize: 10, formatter: '{value}%' }, splitLine: { show: false } },
    ],
    series: [
      { name: '总资产', type: 'line', data: asset, smooth: true, showSymbol: true, symbolSize: 5,
        lineStyle: { color: '#2f80ed', width: 2 }, itemStyle: { color: '#2f80ed' },
        areaStyle: { color: new echarts.graphic.LinearGradient(0, 0, 0, 1, [{ offset: 0, color: 'rgba(47,128,237,.18)' }, { offset: 1, color: 'rgba(47,128,237,0)' }]) },
        markLine: cap > 0 ? { symbol: 'none', silent: true, label: { formatter: '本金 ' + num(cap, 0), fontSize: 9, color: '#8b94a6' },
          lineStyle: { type: 'dashed', color: '#c3cbd8' }, data: [{ yAxis: cap }] } : undefined },
      { name: '收益率', type: 'line', yAxisIndex: 1, data: ret, smooth: true, showSymbol: false,
        lineStyle: { color: '#e23a3a', width: 1.6 }, itemStyle: { color: '#e23a3a' },
        markLine: { symbol: 'none', silent: true, label: { show: false }, lineStyle: { type: 'dotted', color: '#d9dee7' }, data: [{ yAxis: 0 }] } },
    ],
  });
  window.addEventListener('resize', () => chart.resize(), { once: true });
}



pages['trades'] = async () => {
  const rows = await api('/api/trades');
  const body = rows.map((r) => `
    <tr>
      <td>${r.trade_date}</td><td class="muted">${esc((r.trade_time || '').slice(0, 8))}</td>
      <td class="code">${r.code}</td><td>${esc(r.name)}</td>
      <td><span class="badge ${r.side === 'buy' ? 'badge-buy' : 'badge-amber'}">${r.side === 'buy' ? '买入' : '卖出'}</span></td>
      <td class="num">${num(r.price)}</td>
      <td class="num ${clsPct(r.pct)}">${pct(r.pct)}</td>
      <td class="num">${r.volume}</td>
      <td class="num">${money(r.amount)}</td>
      <td class="num">${money(r.fee || (r.amount || 0) * 0.00008)}</td>
      <td class="num ${clsPct(r.pnl)}">${r.pnl == null ? '—'
        : (r.pnl_kind === 'buyday' ? '<span class="muted">当日</span> ' : '') + money(r.pnl)}</td>
      <td class="num ${clsPct(r.pnl_pct)}">${r.pnl_pct == null ? '—' : (r.pnl_pct > 0 ? '+' : '') + r.pnl_pct.toFixed(2) + '%'}</td>
      <td class="muted">${esc(r.note || '')}</td>
    </tr>`).join('');
  const buys = rows.filter((r) => r.side === 'buy').length;
  const sells = rows.filter((r) => r.side === 'sell').length;
  const pnl = rows.reduce((a, r) => a + (r.pnl || 0), 0);
  return `
    <div class="stat-row">
      <div class="stat"><div class="stat-label">总笔数</div><div class="stat-value">${rows.length}</div><div class="stat-sub">买入 ${buys} · 卖出 ${sells}</div></div>
      <div class="stat"><div class="stat-label">累计盈亏</div><div class="stat-value ${clsPct(pnl)}">${money(pnl)}</div><div class="stat-sub">已实现</div></div>
    </div>
    <div class="card">
      <div class="card-head"><div><div class="card-title">历史成交</div><div class="card-sub">每笔买入/卖出留痕</div></div></div>
      <div class="table-wrap"><table class="table">
        <thead><tr><th>日期</th><th>时间</th><th>代码</th><th>名称</th><th>方向</th><th class="num">价格</th><th class="num">成交涨幅</th><th class="num">数量</th><th class="num">金额</th><th class="num">手续费</th><th class="num">盈亏</th><th class="num">盈亏%</th><th>备注</th></tr></thead>
        <tbody>${body || '<tr><td colspan="13" class="empty">暂无成交</td></tr>'}</tbody>
      </table></div>
    </div>`;
};

function obRow(lv, label, side) {
  const has = lv && lv.price > 0;
  const cls = side === 'bid' ? 'ob-bid' : 'ob-ask';
  return `<div class="ob-line ${has ? cls : 'ob-empty'}">
    <span class="ob-side">${label}</span>
    <span class="ob-price">${has ? lv.price.toFixed(2) : '--'}</span>
    <span class="ob-vol">${has ? Math.round(lv.vol).toLocaleString() : ''}</span>
  </div>`;
}

function obCard(r) {
  const pct = r.pct == null ? '--' : (r.pct > 0 ? '+' : '') + r.pct.toFixed(2) + '%';
  const cls = r.pct > 0 ? 'up' : (r.pct < 0 ? 'down' : '');
  const seal = r.seal_amt > 0 ? (r.seal_amt / 1e4).toFixed(0) + ' 万' : '--';
  const bidSum = r.bids.reduce((a, b) => a + (b.price > 0 ? b.vol : 0), 0);
  const askSum = r.asks.reduce((a, b) => a + (a2 => a2)(b.price > 0 ? b.vol : 0), 0);
  const ratio = (bidSum + askSum) > 0 ? ((bidSum - askSum) / (bidSum + askSum) * 100).toFixed(1) + '%' : '--';
  return `<div class="ob-card">
    <div class="ob-head">
      <div><b>${esc(r.name)}</b> <span class="muted">${esc(r.code)}</span></div>
      <div class="${cls}"><b>${r.price.toFixed(2)}</b> <span>${pct}</span></div>
    </div>
    <div class="ob-ladder">
      ${[4,3,2,1,0].map((i) => obRow(r.asks[i], '卖' + (i + 1), 'ask')).join('')}
      <div class="ob-mid">现价 ${r.price.toFixed(2)} · 封单 ${seal} · 委比 ${ratio}</div>
      ${[0,1,2,3,4].map((i) => obRow(r.bids[i], '买' + (i + 1), 'bid')).join('')}
    </div>
    <div class="ob-foot muted">高 ${r.high.toFixed(2)} 低 ${r.low.toFixed(2)} · ${esc(r.time || '')}</div>
  </div>`;
}

pages['orderbook'] = async () => {
  const data = await api('/api/orderbook?scope=yijiner');
  const items = data.items || [];
  return `
    <div class="card">
      <div class="card-head">
        <div><div class="card-title">一进二池 · 五档盘口</div>
          <div class="card-sub">买卖五档实时快照，每 5 秒刷新 · 更新时间 ${esc(data.ts || '--')}</div></div>
        <button class="btn btn-ghost" id="ob-refresh">刷新</button>
      </div>
      <div class="ob-grid">${items.length ? items.map(obCard).join('') : '<div class="empty">暂无数据</div>'}</div>
    </div>`;
};

pages['ticks'] = async () => `
  <div class="card" style="padding:0;overflow:hidden">
    <div style="display:flex;align-items:center;justify-content:space-between;padding:10px 14px;border-bottom:1px solid #eef1f5">
      <div><b>全市场实时行情</b>
        <span class="muted" style="margin-left:8px;font-size:12px">数据由本机新浪行情源刷新，逐 8 秒更新</span></div>
      <a class="btn btn-ghost" href="/ticks/" target="_blank">新窗口打开 ↗</a>
    </div>
    <iframe src="/ticks/" style="width:100%;height:calc(100vh - 170px);border:0;display:block"></iframe>
  </div>`;

pages['dkb'] = async () => `
  <div class="card" style="padding:0;overflow:hidden">
    <div style="display:flex;align-items:center;justify-content:space-between;padding:10px 14px;border-bottom:1px solid #eef1f5">
      <div><b>多周期股票数据视图</b>
        <span class="muted" style="margin-left:8px;font-size:12px">数据由本机 StockDB（127.0.0.1:7899）提供</span></div>
      <a class="btn btn-ghost" href="/dkb/" target="_blank">新窗口打开 ↗</a>
    </div>
    <iframe src="/dkb/" style="width:100%;height:calc(100vh - 170px);border:0;display:block"></iframe>
  </div>`;

const bpState = { days: 60, mode: 'eq', board: '' };

pages['blueprint'] = async () => {
  const d = await api(`/api/index/blueprint?days=${bpState.days}&mode=${bpState.mode}`);
  const all = d.all || {};
  const boards = d.boards || [];
  const sel = boards.find((b) => b.name === bpState.board) || boards[0] || null;
  const rows = boards.map((b, i) => `<tr data-bp="${esc(b.name)}" class="${sel && sel.name === b.name ? 'on' : ''}">
    <td class="num">${i + 1}</td>
    <td>${esc(b.name)}</td>
    <td class="num">${b.count}</td>
    <td class="num ${clsPct(b.pct1)}">${pct(b.pct1)}</td>
    <td class="num ${clsPct(b.pct5)}">${pct(b.pct5)}</td>
    <td class="num ${clsPct(b.pct20)}">${pct(b.pct20)}</td>
    <td class="num">${num(b.value, 2)}</td>
  </tr>`).join('');
  return `
  <div class="card">
    <div class="card-head">
      <div><div class="card-title">指数蓝图（本地重算）</div>
        <div class="card-sub">基期 1000 点 · 起点往前 ${d.days} 个交易日 · 口径：${esc(d.weight_name || '')} · 不依赖 StockDB</div></div>
      <div class="row-gap">
        <select class="input" id="bp-mode" style="width:150px">
          <option value="eq" ${bpState.mode === 'eq' ? 'selected' : ''}>等权</option>
          <option value="fc" ${bpState.mode === 'fc' ? 'selected' : ''}>流通市值加权</option>
          <option value="mc" ${bpState.mode === 'mc' ? 'selected' : ''}>总市值加权</option>
          <option value="amt" ${bpState.mode === 'amt' ? 'selected' : ''}>成交额加权</option>
        </select>
        <select class="input" id="bp-days" style="width:110px">
          <option value="30" ${bpState.days === 30 ? 'selected' : ''}>30 日</option>
          <option value="60" ${bpState.days === 60 ? 'selected' : ''}>60 日</option>
          <option value="120" ${bpState.days === 120 ? 'selected' : ''}>120 日</option>
        </select>
      </div>
    </div>
    <div class="stat-row" style="padding:10px 16px 0">
      <div class="stat"><div class="stat-label">全市场指数</div><div class="stat-value">${num(all.value, 2)}</div>
        <div class="stat-sub ${clsPct(all.pct1)}">${pct(all.pct1)}</div></div>
      <div class="stat"><div class="stat-label">近 5 日</div><div class="stat-value ${clsPct(all.pct5)}">${pct(all.pct5)}</div></div>
      <div class="stat"><div class="stat-label">近 20 日</div><div class="stat-value ${clsPct(all.pct20)}">${pct(all.pct20)}</div></div>
      <div class="stat"><div class="stat-label">成分股</div><div class="stat-value">${all.count || 0}</div></div>
      <div class="stat"><div class="stat-label">板块数</div><div class="stat-value">${boards.length}</div></div>
    </div>
    <div id="bp-chart" style="height:320px;margin:8px 10px"></div>
  </div>
  <div class="card" style="margin-top:16px">
    <div class="card-head"><div><div class="card-title">板块指数</div>
      <div class="card-sub">点击行切换上方走势 · 共 ${boards.length} 个板块</div></div></div>
    <div class="table-wrap" style="max-height:520px;overflow:auto">
      <table class="table">
        <thead><tr><th class="num">#</th><th>板块</th><th class="num">成分</th>
          <th class="num">今日</th><th class="num">5 日</th><th class="num">20 日</th><th class="num">指数</th></tr></thead>
        <tbody>${rows || '<tr><td colspan="7" class="empty">暂无数据</td></tr>'}</tbody>
      </table>
    </div>
  </div>`;
};

function renderBpChart(d) {
  const el = $('#bp-chart');
  if (!el || !window.echarts) return;
  const old = echarts.getInstanceByDom(el);
  if (old) old.dispose();
  const chart = echarts.init(el);
  const all = d.all || {};
  const boards = d.boards || [];
  const sel = boards.find((b) => b.name === bpState.board) || boards[0] || null;
  const dates = (all.series || []).map((x) => String(x[0]).slice(5));
  const allS = (all.series || []).map((x) => x[1]);
  const selS = (sel && sel.series || []).map((x) => x[1]);
  chart.setOption({
    animation: false,
    grid: { left: 52, right: 20, top: 30, bottom: 26 },
    legend: { top: 0, left: 8, textStyle: { fontSize: 11, color: '#666' } },
    tooltip: { trigger: 'axis' },
    xAxis: { type: 'category', data: dates, axisLabel: { fontSize: 10, color: '#8b94a6' },
      axisLine: { lineStyle: { color: '#e6e9ee' } } },
    yAxis: { type: 'value', scale: true, axisLabel: { fontSize: 10, color: '#8b94a6' },
      splitLine: { lineStyle: { color: '#f0f2f5' } } },
    series: [
      { name: '全市场', type: 'line', data: allS, smooth: true, showSymbol: false,
        lineStyle: { width: 2, color: '#2f80ed' }, itemStyle: { color: '#2f80ed' } },
      sel ? { name: sel.name, type: 'line', data: selS, smooth: true, showSymbol: false,
        lineStyle: { width: 1.6, color: '#e23a3a' }, itemStyle: { color: '#e23a3a' } } : null,
    ].filter(Boolean),
  });
  window.addEventListener('resize', () => chart.resize(), { once: true });
}

pages['ticks'] = async () => `
  <div class="card" style="padding:0;overflow:hidden">
    <div style="display:flex;align-items:center;justify-content:space-between;padding:10px 14px;border-bottom:1px solid #eef1f5">
      <div><b>全市场实时行情</b>
        <span class="muted" style="margin-left:8px;font-size:12px">数据由本机新浪行情源刷新，逐 8 秒更新</span></div>
      <a class="btn btn-ghost" href="/ticks/" target="_blank">新窗口打开 ↗</a>
    </div>
    <iframe src="/ticks/" style="width:100%;height:calc(100vh - 170px);border:0;display:block"></iframe>
  </div>`;

pages['dkb'] = async () => `
  <div class="card" style="padding:0;overflow:hidden">
    <div style="display:flex;align-items:center;justify-content:space-between;padding:10px 14px;border-bottom:1px solid #eef1f5">
      <div><b>多周期股票数据视图</b>
        <span class="muted" style="margin-left:8px;font-size:12px">数据由本机 StockDB（127.0.0.1:7899）提供</span></div>
      <a class="btn btn-ghost" href="/dkb/" target="_blank">新窗口打开 ↗</a>
    </div>
    <iframe src="/dkb/" style="width:100%;height:calc(100vh - 170px);border:0;display:block"></iframe>
  </div>`;

pages['zslt'] = async () => `
  <div class="card" style="padding:0;overflow:hidden">
    <div style="display:flex;align-items:center;justify-content:space-between;padding:10px 14px;border-bottom:1px solid #eef1f5">
      <div><b>全市场指数蓝图</b>
        <span class="muted" style="margin-left:8px;font-size:12px">数据由本机 StockDB（127.0.0.1:7899）提供</span></div>
      <a class="btn btn-ghost" href="/zslt/" target="_blank">新窗口打开 ↗</a>
    </div>
    <iframe src="/zslt/" style="width:100%;height:calc(100vh - 170px);border:0;display:block"></iframe>
  </div>`;

pages['blacklist'] = async () => {
  const list = await api('/api/blacklist').catch(() => []);
  const rows = list.map((x) => `
    <tr data-code="${esc(x.code)}">
      <td class="code">${esc(x.code)}</td>
      <td>${esc(x.name || '')}</td>
      <td>${esc(x.reason || '')}</td>
      <td class="muted">${esc(x.created_at || '')}</td>
      <td><button class="btn btn-ghost btn-mini" data-del="${esc(x.code)}">移除</button></td>
    </tr>`).join('');
  return `
    <div class="stat-row">
      <div class="stat"><div class="stat-label">黑名单数量</div><div class="stat-value">${list.length}</div><div class="stat-sub">不会买入</div></div>
    </div>
    <div class="card" style="margin-top:16px">
      <div class="card-head"><div><div class="card-title">添加黑名单</div>
        <div class="card-sub">输入代码（600156 或 600156.SH），加入后选股池、排行、模拟买入都会排除</div></div></div>
      <div class="row-gap" style="flex-wrap:wrap">
        <input class="input" id="bl-code" placeholder="代码" style="width:200px">
        <input class="input" id="bl-reason" placeholder="原因（可选）" style="width:260px">
        <button class="btn btn-primary" id="bl-add">加入</button>
      </div>
    </div>
    <div class="card" style="margin-top:16px">
      <div class="card-head"><div class="card-title">黑名单列表</div></div>
      <div class="table-wrap"><table class="table">
        <thead><tr><th>代码</th><th>名称</th><th>原因</th><th>加入时间</th><th></th></tr></thead>
        <tbody>${rows || '<tr><td colspan="5" class="empty">暂无黑名单</td></tr>'}</tbody>
      </table></div>
    </div>`;
};

pages['strategies'] = async () => {
  const [list, win] = await Promise.all([api('/api/strategies'), api('/api/backtest/window').catch(() => ({ min: '', max: '', daily_ready: false }))]);
  let bt = null;
  try { bt = await api('/api/backtest/result'); } catch (e) { bt = null; }
  state.backtest = bt;
  const buy = list.filter((s) => s.side === 'buy');
  const sell = list.filter((s) => s.side === 'sell');
  return `
    <div class="card" id="my-style-card" style="margin-bottom:16px">
      <div class="card-head"><div><div class="card-title">我的操作风格</div>
        <div class="card-sub">根据「我的操作」里记录的真实买卖持续沉淀，不影响下方现有策略</div></div>
        <a class="btn btn-ghost" href="#mytrades">去记录 / 编辑</a></div>
      <div id="my-style-preview" class="muted">加载中…</div>
    </div>
    <div class="card" id="bt-card">
      <div class="card-head"><div><div class="card-title">策略回测</div><div class="card-sub">日线选池 + 1 分钟撮合 · 9.7% 触发 · 滑点 0.15% · 单笔≤分钟量 25% · 非一字竞价卖 · 月末清仓</div></div>
        <span class="badge">可回测 ${win.min || '—'} ~ ${win.max || '—'}</span></div>
      <div class="bt-form">
        <div class="field"><label>初始资金</label><input class="input" id="bt-capital" value="100000"></div>
        <div class="field"><label>开始</label><input class="input" id="bt-start" type="date" value="${win.min || ''}"></div>
        <div class="field"><label>结束</label><input class="input" id="bt-end" type="date" value="${win.max || ''}"></div>
        <div class="field"><label>选池</label><select class="input" id="bt-mode">
          <option value="both">两者（首板 + 一进二）</option>
          <option value="first">只打首板</option>
          <option value="yijiner">只打一进二</option>
          <option value="risk">风控版（半仓 + 回撤熔断 + 仅首板）</option>
          <option value="yj_ratio">一进二竞价占比 10%~25%</option>
          <option value="v2">新规则（最多2只 + 9:24判定）</option>
        </select></div>
        <button class="btn btn-primary" id="bt-run">开始回测</button>
        <span class="bt-status" id="bt-status">${win.daily_ready ? '' : '首次运行需同步日线，约 3 分钟'}</span>
      </div>
      <div id="bt-result">${bt ? renderBacktestHtml(bt) : '<div class="empty">尚未回测，点「开始回测」</div>'}</div>
    </div>
    <div class="strategy-toolbar">
      <button class="btn btn-primary" data-new="buy">+ 新增买入策略</button>
      <button class="btn" data-new="sell">+ 新增卖出策略</button>
    </div>
    ${strategySection('买入策略', 'buy', buy)}
    ${strategySection('卖出策略', 'sell', sell)}`;
};

function renderMyTradeCurve(cv) {
  const el = $('#mt-curve');
  const note = $('#mt-curve-note');
  if (!el) return;
  if (!window.echarts) return;
  const old = echarts.getInstanceByDom(el);
  if (old) old.dispose();
  const chart = echarts.init(el);
  if (!cv || !cv.curve || !cv.curve.length) {
    if (note) note.textContent = '还没有已平仓交易，先记录买入和卖出';
    return;
  }
  const dates = cv.curve.map((p) => String(p.date).slice(5));
  const eq = cv.curve.map((p) => p.equity);
  const pnl = cv.curve.map((p) => p.pnl);
  let pk = cv.capital, peakIdx = 0, peakAt = 0, troughIdx = 0, mdd = 0;
  const dd = cv.curve.map((p, i) => {
    if (p.equity > pk) { pk = p.equity; peakIdx = i; }
    const v = (p.equity / pk - 1) * 100;
    if (v < mdd) { mdd = v; troughIdx = i; peakAt = peakIdx; }
    return +v.toFixed(2);
  });
  if (note) {
    note.textContent = `累计 ${money(cv.total_pnl)}（${pct(cv.total_return)}），已平仓 ${cv.days} 天` +
      (mdd < 0 ? `；最大回撤 ${mdd.toFixed(2)}%：${cv.curve[peakAt].date} → ${cv.curve[troughIdx].date}` : '');
  }
  chart.setOption({
    animation: false,
    grid: [{ left: 68, right: 56, top: 26, height: '44%' }, { left: 68, right: 56, top: '64%', height: '16%' }],
    legend: { top: 0, left: 8, textStyle: { fontSize: 10, color: '#666' }, itemWidth: 14, itemHeight: 8 },
    tooltip: { trigger: 'axis', axisPointer: { type: 'cross' }, backgroundColor: 'rgba(255,255,255,.97)', borderColor: '#e6e9ee', textStyle: { color: '#333', fontSize: 11 } },
    axisPointer: { link: [{ xAxisIndex: 'all' }] },
    xAxis: [
      { type: 'category', data: dates, gridIndex: 0, boundaryGap: false, axisLabel: { show: false }, axisTick: { show: false }, axisLine: { lineStyle: { color: '#e6e9ee' } } },
      { type: 'category', data: dates, gridIndex: 1, boundaryGap: false, axisLabel: { color: '#8b94a6', fontSize: 10 }, axisTick: { show: false }, axisLine: { lineStyle: { color: '#e6e9ee' } } },
    ],
    yAxis: [
      { type: 'value', scale: true, gridIndex: 0, axisLabel: { color: '#8b94a6', fontSize: 10 }, splitLine: { lineStyle: { color: '#f0f2f5' } } },
      { type: 'value', gridIndex: 1, max: 0, axisLabel: { color: '#8b94a6', fontSize: 10, formatter: '{value}%' }, splitLine: { lineStyle: { color: '#f0f2f5' } } },
    ],
    series: [
      { name: '账户权益', type: 'line', data: eq, smooth: true, symbolSize: 4,
        lineStyle: { color: '#2f80ed', width: 2 }, itemStyle: { color: '#2f80ed' },
        areaStyle: { color: new echarts.graphic.LinearGradient(0, 0, 0, 1, [{ offset: 0, color: 'rgba(47,128,237,.24)' }, { offset: 1, color: 'rgba(47,128,237,0)' }]) } },
      { name: '当日盈亏', type: 'bar', data: pnl, itemStyle: { color: (p) => (p.value >= 0 ? '#e23a3a' : '#1a9c6b') }, barWidth: '45%' },
      { name: '回撤%', type: 'line', xAxisIndex: 1, yAxisIndex: 1, data: dd, showSymbol: false,
        lineStyle: { color: '#f0a020', width: 1.2 }, itemStyle: { color: '#f0a020' },
        areaStyle: { color: 'rgba(240,160,32,.18)' } },
    ],
  });
}

async function showMyTradeDetail(code, date) {
  const box = $('#mt-detail');
  if (!box) return;
  box.style.display = '';
  $('#mt-detail-title').textContent = `${code} ${date} 当日特征`;
  $('#mt-detail-body').innerHTML = '<div class="muted">加载中…</div>';
  try {
    const [ctx, kl] = await Promise.all([
      api(`/api/mytrades/context?code=${encodeURIComponent(code)}&date=${encodeURIComponent(date)}`),
      api(`/api/kline?code=${encodeURIComponent(code)}&period=1d&limit=40`),
    ]);
    const cells = [
      ['板块', ctx.sector || '—'], ['当日涨幅', ctx.pct == null ? '—' : pct(ctx.pct)],
      ['强度', ctx.strength || '—'], ['9:25 量', ctx.auction_hand == null ? '—（未缓存）' : num(ctx.auction_hand, 0) + ' 手'],
      ['量比', ctx.vol_ratio == null ? '—' : ctx.vol_ratio], ['封板时间', ctx.seal_time || '—'],
      ['板块资金', ctx.sector_flow || '—'],
      ['板块排名', ctx.sector_rank ? `#${ctx.sector_rank}/${ctx.sector_count || '?'}` : '—'],
      ['全市场排名', ctx.market_rank ? `#${ctx.market_rank}/${ctx.market_count || '?'}` : '—'],
      ['板块龙头', ctx.leader_name ? `${ctx.leader_name}（${ctx.leader_code}）` : '—'],
    ];
    $('#mt-detail-body').innerHTML = `<div class="stat-row" style="grid-template-columns:repeat(5,1fr);gap:10px">
      ${cells.map(([k, v]) => `<div class="stat"><div class="stat-label">${k}</div><div class="stat-value" style="font-size:15px">${esc(String(v))}</div></div>`).join('')}
    </div>`;
    renderMiniKline($('#mt-chart'), (kl.bars || []).slice(-40));
  } catch (e) {
    $('#mt-detail-body').innerHTML = `<div class="empty">读取失败：${esc(e.message)}</div>`;
  }
}

function renderMiniKline(el, bars) {
  if (!el || !window.echarts || !bars || !bars.length) return;
  const old = echarts.getInstanceByDom(el);
  if (old) old.dispose();
  const chart = echarts.init(el);
  chart.setOption({
    animation: false, backgroundColor: '#fff',
    grid: [{ left: 50, right: 16, top: 16, height: '62%' }, { left: 50, right: 16, top: '80%', height: '14%' }],
    tooltip: { trigger: 'axis', axisPointer: { type: 'cross' } },
    xAxis: [
      { type: 'category', data: bars.map((b) => b.time.slice(5)), gridIndex: 0, axisLabel: { show: false }, axisTick: { show: false } },
      { type: 'category', data: bars.map((b) => b.time.slice(5)), gridIndex: 1, axisLabel: { fontSize: 9, color: '#8b94a6' }, axisTick: { show: false } },
    ],
    yAxis: [
      { scale: true, gridIndex: 0, axisLabel: { fontSize: 9 }, splitLine: { lineStyle: { color: '#f0f2f5' } } },
      { gridIndex: 1, axisLabel: { show: false }, splitLine: { show: false } },
    ],
    series: [
      { type: 'candlestick', data: bars.map((b) => [b.open, b.close, b.low, b.high]),
        itemStyle: { color: '#e23a3a', color0: '#1a9c6b', borderColor: '#e23a3a', borderColor0: '#1a9c6b' } },
      { type: 'bar', xAxisIndex: 1, yAxisIndex: 1, data: bars.map((b) => b.volume), itemStyle: { color: '#9fb6d9' } },
    ],
  });
}

function renderBacktestHtml(r) {
  if (!r || !r.curve) return '<div class="empty">还没有回测结果</div>';
  const orders = (r.orders || []).slice().reverse();
  const rows = orders.map((o) => `
    <tr>
      <td>${o.buy_date}</td><td class="num">${esc(o.buy_time || '—')}</td><td class="code">${o.code}</td><td>${esc(o.name)}</td>
      <td><span class="badge badge-blue">${esc(o.pool || '')}</span></td>
      <td class="num">${esc(o.seal_time || '—')}</td>
      <td class="num">${num(o.buy_price)}</td>
      <td>${o.sell_date || '—'}</td>
      <td class="num">${o.sell_price ? num(o.sell_price) : '—'}</td>
      <td class="num">${o.shares || '—'}</td>
      <td class="num ${clsPct(o.pnl)}">${o.pnl == null ? '—' : money(o.pnl)}</td>
      <td class="num ${clsPct(o.ret)}">${o.ret == null ? '—' : pct(o.ret)}</td>
      <td class="muted">${esc(o.reason || '')}</td>
    </tr>`).join('');
  return `
    <div class="stat-row bt-stats" style="margin-top:14px">
      <div class="stat"><div class="stat-label">选池</div><div class="stat-value" style="font-size:15px">${({both:'首板 + 一进二',first:'只打首板',yijiner:'只打一进二',risk:'风控版（半仓+熔断+仅首板）',yj_ratio:'一进二竞价占比 10%~25%',v2:'新规则（最多2只+9:24判定）'})[r.mode || 'both'] || '首板 + 一进二'}</div><div class="stat-sub">${r.start} ~ ${r.end}</div></div>
      <div class="stat"><div class="stat-label">总收益</div><div class="stat-value ${clsPct(r.total_pnl)}">${pct(r.total_return)}</div><div class="stat-sub">${money(r.total_pnl)}</div></div>
      <div class="stat"><div class="stat-label">期末资产</div><div class="stat-value">${money(r.final)}</div><div class="stat-sub">初始 ${money(r.capital)}</div></div>
      <div class="stat"><div class="stat-label">胜率</div><div class="stat-value">${num(r.win_rate, 1)}%</div><div class="stat-sub">${r.trades} 笔 · 均 ${pct(r.avg_return)}</div></div>
      <div class="stat"><div class="stat-label">最大回撤</div><div class="stat-value">${num(r.max_drawdown, 2)}%</div><div class="stat-sub">${r.start} ~ ${r.end}</div></div>
    </div>
    <div id="bt-chart" style="height:340px;margin-top:14px"></div>
    <div id="bt-dd-note" class="stat-sub" style="margin-top:6px;color:#8b94a6"></div>
    <div class="table-wrap" style="margin-top:12px"><table class="table">
      <thead><tr><th>买入日</th><th class="num">买入时间</th><th>代码</th><th>名称</th><th>池</th><th class="num">首封时间</th><th class="num">买价</th><th>卖出日</th><th class="num">卖价</th><th class="num">股数</th><th class="num">盈亏</th><th class="num">收益</th><th>卖出原因</th></tr></thead>
      <tbody>${rows || '<tr><td colspan="13" class="empty">区间内没有成交</td></tr>'}</tbody>
    </table></div>`;
}

function renderBacktestChart(r) {
  const el = $('#bt-chart');
  if (!el || !window.echarts || !r || !r.curve || !r.curve.length) return;
  const old = echarts.getInstanceByDom(el);
  if (old) old.dispose();
  const chart = echarts.init(el);
  const dates = r.curve.map((p) => String(p.date).slice(5));
  const eq = r.curve.map((p) => p.equity);
  const pnl = r.curve.map((p) => p.pnl);
  // 回撤序列 + 峰谷定位
  let pk = r.capital || eq[0];
  let peakIdx = 0, peakIdxAtMdd = 0, troughIdx = 0, mdd = 0;
  const dd = r.curve.map((p, i) => {
    if (p.equity > pk) { pk = p.equity; peakIdx = i; }
    const v = (p.equity / pk - 1) * 100;
    if (v < mdd) { mdd = v; troughIdx = i; peakIdxAtMdd = peakIdx; }
    return +v.toFixed(2);
  });
  const note = $('#bt-dd-note');
  if (note) {
    note.textContent = mdd < 0
      ? `最大回撤 ${mdd.toFixed(2)}%：${r.curve[peakIdxAtMdd].date} 峰值 ${money(r.curve[peakIdxAtMdd].equity)} → ${r.curve[troughIdx].date} 谷值 ${money(r.curve[troughIdx].equity)}（${troughIdx - peakIdxAtMdd} 个交易日）`
      : '';
  }
  chart.setOption({
    animation: false,
    grid: [
      { left: 68, right: 56, top: 30, height: '42%' },
      { left: 68, right: 56, top: '64%', height: '16%' },
    ],
    legend: { top: 0, left: 8, textStyle: { fontSize: 10, color: '#666' }, itemWidth: 14, itemHeight: 8 },
    tooltip: { trigger: 'axis', axisPointer: { type: 'cross' }, backgroundColor: 'rgba(255,255,255,.97)', borderColor: '#e6e9ee', textStyle: { color: '#333', fontSize: 11 } },
    axisPointer: { link: [{ xAxisIndex: 'all' }] },
    xAxis: [
      { type: 'category', data: dates, gridIndex: 0, boundaryGap: false, axisLine: { lineStyle: { color: '#e6e9ee' } }, axisTick: { show: false }, axisLabel: { show: false } },
      { type: 'category', data: dates, gridIndex: 1, boundaryGap: false, axisLine: { lineStyle: { color: '#e6e9ee' } }, axisTick: { show: false }, axisLabel: { color: '#8b94a6', fontSize: 10 } },
    ],
    yAxis: [
      { type: 'value', scale: true, gridIndex: 0, axisLabel: { color: '#8b94a6', fontSize: 10 }, splitLine: { lineStyle: { color: '#f0f2f5' } } },
      { type: 'value', scale: true, gridIndex: 0, axisLabel: { color: '#8b94a6', fontSize: 10 }, splitLine: { show: false } },
      { type: 'value', gridIndex: 1, max: 0, axisLabel: { color: '#8b94a6', fontSize: 10, formatter: '{value}%' }, splitLine: { lineStyle: { color: '#f0f2f5' } } },
    ],
    series: [
      { name: '总资产', type: 'line', data: eq, smooth: true, symbolSize: 5,
        lineStyle: { color: '#2f80ed', width: 2 }, itemStyle: { color: '#2f80ed' },
        areaStyle: { color: new echarts.graphic.LinearGradient(0, 0, 0, 1, [{ offset: 0, color: 'rgba(47,128,237,.26)' }, { offset: 1, color: 'rgba(47,128,237,0)' }]) } },
      { name: '累计盈亏', type: 'line', yAxisIndex: 1, data: pnl, smooth: true, showSymbol: false,
        lineStyle: { color: '#e23a3a', width: 1.4 }, itemStyle: { color: '#e23a3a' } },
      { name: '回撤%', type: 'line', xAxisIndex: 1, yAxisIndex: 2, data: dd, showSymbol: false, smooth: false,
        lineStyle: { color: '#f0a020', width: 1.2 }, itemStyle: { color: '#f0a020' },
        areaStyle: { color: 'rgba(240,160,32,.18)' },
        markPoint: { symbol: 'pin', symbolSize: 34, label: { fontSize: 9, color: '#fff' },
          data: [{ type: 'min', name: '最大回撤', itemStyle: { color: '#e23a3a' } }] } },
    ],
  });
}


async function runBacktest() {
  const start = ($('#bt-start') || {}).value || '';
  const end = ($('#bt-end') || {}).value || '';
  const capital = Number(($('#bt-capital') || {}).value) || 100000;
  const mode = ($('#bt-mode') || {}).value || 'both';
  const btn = $('#bt-run');
  const st = $('#bt-status');
  if (btn) btn.disabled = true;
  if (st) st.textContent = '启动中…';
  try {
    const r = await api('/api/backtest/run', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ start, end, capital, mode }) });
    if (!r.ok) { if (st) st.textContent = r.error || '启动失败'; if (btn) btn.disabled = false; return; }
    pollBacktest();
  } catch (e) {
    if (st) st.textContent = '启动失败：' + e.message;
    if (btn) btn.disabled = false;
  }
}

async function pollBacktest() {
  const btn = $('#bt-run');
  const st = $('#bt-status');
  try {
    const s = await api('/api/backtest/status');
    if (st) st.textContent = `${s.msg || ''} ${s.progress || 0}%`;
    if (s.running) { setTimeout(pollBacktest, 1500); return; }
    if (btn) btn.disabled = false;
    if (s.error) { if (st) st.textContent = '失败：' + s.error; return; }
    const res = await api('/api/backtest/result');
    const box = $('#bt-result');
    if (box) box.innerHTML = renderBacktestHtml(res);
    state.backtest = res;
    renderBacktestChart(res);
    if (st) st.textContent = `完成 · ${res.start} ~ ${res.end} · ${res.trades} 笔`;
  } catch (e) {
    if (st) st.textContent = '轮询失败：' + e.message;
    if (btn) btn.disabled = false;
  }
}

function strategySection(title, side, list) {
  const cards = list.map((s) => `
    <details class="strategy-card" data-id="${s.id}">
      <summary>
        <div class="sc-left"><span class="side-dot ${s.side}"></span><span class="sc-name">${esc(s.name)}</span><span class="badge badge-${s.side}">${s.side === 'buy' ? '买' : '卖'}</span></div>
        <div class="sc-right"><span class="sc-enabled ${s.enabled ? 'on' : ''}">${s.enabled ? '启用' : '停用'}</span><span class="chev">›</span></div>
      </summary>
      <div class="sc-body">
        <div class="field"><label>名称</label><input class="input" data-f="name" value="${esc(s.name)}"></div>
        <div class="field"><label>说明</label><input class="input" data-f="description" value="${esc(s.description || '')}"></div>
        <div class="field"><label>启用</label><label class="check"><input type="checkbox" data-f="enabled" ${s.enabled ? 'checked' : ''}> 启用该策略</label></div>
        <div class="field"><label>策略内容</label><textarea class="textarea" data-f="content" rows="10">${esc(s.content || '')}</textarea></div>
        <div class="sc-actions"><button class="btn btn-primary" data-save>保存</button><button class="btn btn-danger" data-del>删除</button></div>
      </div>
    </details>`).join('');
  return `
    <div class="card strategy-section">
      <div class="card-head"><div><div class="card-title">${title}</div><div class="card-sub">隐藏卡片，点击展开编辑</div></div><span class="badge badge-${side}">${list.length} 个</span></div>
      <div class="strategy-list">${cards || '<div class="empty">暂无策略，点上方按钮新增</div>'}</div>
    </div>`;
}

pages['ladder'] = async () => {
  const d = await api('/api/ladder');
  const max = d.sectors.length ? d.sectors[0].count : 1;
  const totalLadder = d.groups.reduce((a, g) => a + g.stocks.length, 0) || 1;
  const groups = d.groups.map((g) => `
    <div class="card ladder-group">
      <div class="ladder-head">
        <span class="board-num">${g.board_count === 1 ? '首板' : g.board_count + ' 板'}</span>
        <span class="badge">${g.stocks.length} 家</span>
        <span class="ladder-share">占 ${(g.stocks.length / totalLadder * 100).toFixed(1)}%</span>
      </div>
      <div class="ladder-cards">
        ${g.stocks.map((s) => `
          <div class="ladder-card ${s.is_leader ? 'is-leader' : ''}">
            <div class="lc-top"><span class="lc-time">${esc(s.seal_time || '--')}</span><span class="lc-pct ${clsPct(s.gain * 100)}">${pct(s.gain * 100)}</span></div>
            <div class="lc-name" title="${esc(s.name)}">${esc(s.name)}</div>
            <div class="lc-bottom"><span class="lc-sector">${esc(s.sector)}</span>${s.is_leader ? '<span class="lc-king">龙头</span>' : `<span class="lc-tag">${ladderTag(s)}</span>`}</div>
          </div>`).join('')}
      </div>
    </div>`).join('');
  const sectors = d.sectors.map((s) => `
    <tr><td>${esc(s.sector)}</td><td class="num">${s.count}</td><td><div class="bar"><span style="width:${Math.round((s.count / max) * 100)}%"></span></div></td></tr>`).join('');
  return `
    <div class="card">
      <div class="card-head">
        <div><div class="card-title">涨停梯队</div><div class="card-sub">${d.date} · 实时涨停池 · 按连板数分组</div></div>
        <button class="btn btn-primary" id="ladder-refresh">更新梯队</button>
      </div>
    </div>
    <div class="ladder-groups" style="margin-top:16px">${groups || '<div class="empty">暂无梯队</div>'}</div>
    <div class="card" style="margin-top:16px">
      <div class="card-head"><div><div class="card-title">板块涨停汇总</div><div class="card-sub">按涨停数降序</div></div></div>
      <div class="table-wrap"><table class="table"><thead><tr><th>板块</th><th class="num">涨停数</th><th>占比</th></tr></thead><tbody>${sectors}</tbody></table></div>
    </div>`;
};

pages['news'] = async () => {
  const data = await api('/api/news?limit=60');
  const list = data.list || [];
  const filterStock = state.newsStockFilter || '';
  const filtered = filterStock ? list.filter((n) => (n.stocks || []).some((s) => s.code === filterStock)) : list;
  const countryCount = list.filter((n) => n.has_country).length;
  const importantCount = list.filter((n) => n.important).length;
  const aggMap = {};
  list.forEach((n) => (n.stocks || []).forEach((s) => {
    if (!aggMap[s.code]) aggMap[s.code] = { code: s.code, name: s.name, sector: s.sector, count: 0 };
    aggMap[s.code].count += 1;
  }));
  const agg = Object.values(aggMap).sort((a, b) => b.count - a.count).slice(0, 24);
  const stockCloud = agg.map((s) => `<button class="news-stock-pill ${filterStock === s.code ? 'active' : ''}" data-stock="${esc(s.code)}">${esc(s.name)}<i>${esc(s.code)}</i><b>${s.count}</b></button>`).join('');
  const cards = filtered.map((n) => `
    <div class="news-card ${n.has_country ? 'is-country' : ''} ${n.important ? 'is-important' : ''}">
      <div class="news-top">
        <span class="news-time">${esc(n.time)}</span>
        ${(n.tags || []).map((t) => `<span class="news-tag">${esc(t)}</span>`).join('')}
        ${n.important ? `<span class="news-important">重要 · ${esc(n.important_reason || '')}</span>` : ''}
        ${n.has_country ? '<span class="news-country">含国家</span>' : ''}
      </div>
      <div class="news-stocks">
        ${n.stocks && n.stocks.length
          ? n.stocks.map((s) => `<span class="news-stock" data-code="${esc(s.code)}" title="${esc(s.sector || '')}">${esc(s.name)}<i>${esc(s.code)}</i></span>`).join('')
          : '<span class="muted">未匹配到个股</span>'}
      </div>
      <div class="news-title">${hlCountry(n.title)}</div>
      <div class="news-digest">${hlCountry(n.digest)}</div>
      ${n.url ? `<a class="news-link" href="${esc(n.url)}" target="_blank" rel="noopener">原文 ↗</a>` : ''}
    </div>`).join('');
  return `
    <div class="review-top">
      <div class="news-heading">财经快讯</div>
      <div class="row-gap">
        <span class="trade-date">${data.updated_at ? '更新 ' + data.updated_at : ''}</span>
        <label class="check"><input type="checkbox" id="news-country-only"> 只看含「国家」</label>
        <button class="btn btn-ghost" id="news-refresh">刷新</button>
      </div>
    </div>
    ${data.error ? `<div class="card empty">${esc(data.error)}</div>` : ''}
    <div class="card news-topcard">
      <div class="card-head">
        <div><div class="card-title">关联个股</div><div class="card-sub">来自最近 ${list.length} 条快讯 · 点击股票筛选相关新闻</div></div>
        ${filterStock ? `<button class="btn btn-sm" id="news-clear-stock">清除筛选</button>` : ''}
      </div>
      <div class="news-stock-cloud">${stockCloud || '<span class="muted" style="padding:12px">暂未匹配到个股</span>'}</div>
    </div>
    <div class="stat-row">
      <div class="stat"><div class="stat-label">快讯条数</div><div class="stat-value">${list.length}</div><div class="stat-sub">${filterStock ? `筛选出 ${filtered.length} 条` : '最近 60 条'}</div></div>
      <div class="stat"><div class="stat-label">含「国家」</div><div class="stat-value">${countryCount}</div><div class="stat-sub">红色高亮</div></div>
      <div class="stat"><div class="stat-label">重要新闻</div><div class="stat-value">${importantCount}</div><div class="stat-sub">右上角弹窗</div></div>
      <div class="stat"><div class="stat-label">关联个股</div><div class="stat-value">${agg.length}</div><div class="stat-sub">自动匹配</div></div>
    </div>
    <div class="news-list">${cards || '<div class="card empty">没有匹配的新闻</div>'}</div>`;
};

const stockItem = (s, cur) => `
  <div class="stock-item ${s.code === cur ? 'active' : ''}" data-code="${s.code}">
    <span class="si-name">${esc(s.name)}${s.tag && s.tag !== '首板' ? `<i class="si-tag">${esc(s.tag)}</i>` : ''}</span>
    <span class="si-pct ${clsPct(s.pct)}">${pct(s.pct)}</span>
    <span class="si-code">${s.code}</span>
  </div>`;

const sideLabel = (s) => (s === 'buy' ? '买入' : '卖出');
const sideCls = (s) => (s === 'buy' ? 'up' : 'down');

pages['mytrades'] = async () => {
  const [d, style, cv] = await Promise.all([api('/api/mytrades?limit=200'), api('/api/mytrades/style'), api('/api/mytrades/curve')]);
  state.mtCurve = cv;
  const st = d.stats || {};
  const rows = (d.items || []).map((r) => `
    <tr data-id="${r.id}" data-code="${esc(r.code)}" data-date="${esc(r.trade_date)}">
      <td>${esc(r.trade_date)}<span class="muted"> ${esc(r.trade_time || '')}</span></td>
      <td><b class="${sideCls(r.side)}">${sideLabel(r.side)}</b></td>
      <td>${esc(r.code)}<br><span class="muted">${esc(r.name || '')}</span></td>
      <td class="num">${num(r.price)}</td>
      <td class="num">${num(r.shares, 0)}</td>
      <td class="num ${r.pnl == null ? '' : clsPct(r.pnl)}">${r.pnl == null ? '—' : money(r.pnl)}</td>
      <td class="num">${r.pnl_pct == null ? '—' : pct(r.pnl_pct)}</td>
      <td>${esc(r.sector || '')}</td>
      <td class="num">${r.auction_hand == null ? '—' : num(r.auction_hand, 0)}</td>
      <td>${esc(r.strength || '')}</td>
      <td>${esc(r.sector_flow || '')}</td>
      <td title="${esc(r.leader_name || '')}">${r.sector_rank ? '#' + r.sector_rank : '—'}</td>
      <td><button class="btn btn-ghost btn-mini" data-del="${r.id}">删</button></td>
    </tr>`).join('');
  return `
    <div class="stat-row">
      <div class="stat"><div class="stat-label">总笔数</div><div class="stat-value">${st.total || 0}</div><div class="stat-sub">买 ${st.buys || 0} / 卖 ${st.sells || 0}</div></div>
      <div class="stat"><div class="stat-label">胜率</div><div class="stat-value">${st.win_rate || 0}%</div><div class="stat-sub">已平仓 ${st.closed || 0} 笔</div></div>
      <div class="stat"><div class="stat-label">累计盈亏</div><div class="stat-value ${clsPct(st.total_pnl || 0)}">${money(st.total_pnl || 0)}</div><div class="stat-sub">平均 ${money(st.avg_pnl || 0)}</div></div>
      <div class="stat"><div class="stat-label">盈亏比</div><div class="stat-value">${st.avg_loss ? (Math.abs(st.avg_win || 0) / Math.abs(st.avg_loss)).toFixed(2) : '—'}</div><div class="stat-sub">均盈 ${money(st.avg_win || 0)} / 均亏 ${money(st.avg_loss || 0)}</div></div>
    </div>

    <div class="card" style="margin-top:16px">
      <div class="card-title">记录一笔</div>
      <div class="row-gap" id="mt-form" style="flex-wrap:wrap">
        <select class="input" id="mt-side" style="width:90px"><option value="buy">买入</option><option value="sell">卖出</option></select>
        <input class="input" id="mt-code" placeholder="代码 000001.SZ" style="width:140px">
        <input class="input" id="mt-date" type="date" style="width:150px">
        <input class="input" id="mt-time" placeholder="时间 09:31" style="width:110px">
        <input class="input" id="mt-price" placeholder="价格" style="width:90px">
        <input class="input" id="mt-shares" placeholder="股数" style="width:100px">
        <input class="input" id="mt-note" placeholder="备注/理由" style="width:220px">
        <button class="btn btn-primary" id="mt-save">保存</button>
      </div>
    </div>

    <div class="card" style="margin-top:16px">
      <div class="card-head"><div class="card-title">收益曲线</div><span class="muted">按已平仓交易累计</span></div>
      <div id="mt-curve" style="height:320px"></div>
      <div id="mt-curve-note" class="stat-sub" style="margin-top:6px;color:#8b94a6"></div>
    </div>

    <div class="card" style="margin-top:16px">
      <div class="card-head"><div class="card-title">操作记录</div><span class="muted">点一行看当日盘面特征</span></div>
      <div class="table-wrap"><table class="table">
        <thead><tr><th>日期/时间</th><th>方向</th><th>股票</th><th class="num">价格</th><th class="num">股数</th>
          <th class="num">盈亏</th><th class="num">收益率</th><th>板块</th><th class="num">9:25量(手)</th>
          <th>强度</th><th>板块资金</th><th>板块排名</th><th></th></tr></thead>
        <tbody>${rows || '<tr><td colspan="13" class="empty">还没有记录</td></tr>'}</tbody>
      </table></div>
    </div>

    <div class="card" id="mt-detail" style="margin-top:16px;display:none">
      <div class="card-head"><div class="card-title" id="mt-detail-title">当日特征</div></div>
      <div id="mt-detail-body"></div>
      <div id="mt-chart" style="height:300px;margin-top:10px"></div>
    </div>

    <div class="card" style="margin-top:16px">
      <div class="card-head"><div class="card-title">我的操作模式（持续沉淀）</div>
        <span class="muted">${esc(style.updated_at || '')}</span></div>
      <textarea class="input" id="mt-style" style="width:100%;min-height:220px;font-family:inherit">${esc(style.content || '')}</textarea>
      <div class="row-gap" style="margin-top:10px"><button class="btn btn-primary" id="mt-style-save">保存模式</button></div>
    </div>`;
};

pages['history'] = async () => {
  let fb, yj;
  if (state.poolCache && Date.now() - state.poolCache.t < 120000) {
    ({ fb, yj } = state.poolCache);
  } else {
    [fb, yj] = await Promise.all([
      api('/api/pool/first-board').catch(() => ({ list: [] })),
      api('/api/pool/yijiner').catch(() => []),
    ]);
    state.poolCache = { t: Date.now(), fb, yj };
  }
  const fList = (fb && fb.list) || [];
  const yList = Array.isArray(yj) ? yj : ((yj && yj.list) || []);
  const map = new Map();
  fList.forEach((s, i) => map.set(s.code, { code: s.code, name: s.name, pct: s.pct, is_st: s.is_st, tag: '首板', order: 1000 + i }));
  yList.forEach((s, i) => {
    const o = map.get(s.code);
    if (o) { o.tag = '首+一'; }
    else map.set(s.code, { code: s.code, name: s.name, pct: s.pct, is_st: s.is_st, tag: '一进二', order: i });
  });
  const stocks = [...map.values()].sort((a, b) => a.order - b.order);
  state.historyStocks = stocks;
  if (!state.historyCode && stocks[0]) state.historyCode = stocks[0].code;
  const cur = state.historyCode;
  let profile = null;
  if (cur) profile = await api('/api/stock/' + cur);
  const items = stocks.map((s) => stockItem(s, cur)).join('');
  const tabs = ['1d', '1w', '1M', '1m', '5m', '15m', '30m', '60m', 'tick'].map((p) => `
    <button class="tab ${state.historyPeriod === p ? 'active' : ''}" data-period="${p}">${periodLabel(p)}</button>`).join('');
  return `
    <div class="history-layout">
      <div class="card history-side">
        <div class="card-title">今日选股池</div>
        <div class="stat-sub" style="margin:-4px 0 8px">首板 ${fList.length} · 一进二 ${yList.length}</div>
        <input class="input" id="hist-search" placeholder="搜索代码 / 名称">
        <div class="stock-list" id="stock-list">${items}</div>
      </div>
      <div class="history-main">
        <div id="profile-slot">${profile ? profileCard(profile) : '<div class="card empty">请选择股票</div>'}</div>
        <div class="card" style="margin-top:16px">
          <div class="card-head">
            <div class="tabs" id="period-tabs">${tabs}</div>
            <div class="row-gap">
              <a class="btn btn-ghost" id="btn-export" href="/api/export/kline?code=${encodeURIComponent(cur || '')}&period=${state.historyPeriod}">导出 CSV</a>
              <label class="btn btn-ghost">导入 CSV<input type="file" id="file-import" accept=".csv" hidden></label>
            </div>
          </div>
          <div id="kline-chart" class="chart"></div>
          <div id="tick-table"></div>
        </div>
      </div>
    </div>`;
};

function profileCard(p) {
  return `
    <div class="card profile-card">
      <div>
        <div class="profile-name">${esc(p.name)} ${p.is_st ? '<span class="badge badge-amber">ST</span>' : ''}</div>
        <div class="profile-code">${p.code} · ${esc(p.sector)}</div>
      </div>
      <div class="profile-metrics">
        <div class="metric"><div class="metric-label">现价</div><div class="metric-value ${clsPct(p.pct)}">${num(p.price)}</div></div>
        <div class="metric"><div class="metric-label">涨跌幅</div><div class="metric-value ${clsPct(p.pct)}">${pct(p.pct)}</div></div>
        <div class="metric"><div class="metric-label">换手率</div><div class="metric-value">${num(p.turnover)}%</div></div>
        <div class="metric"><div class="metric-label">PE</div><div class="metric-value">${num(p.pe)}</div></div>
        <div class="metric"><div class="metric-label">PB</div><div class="metric-value">${num(p.pb)}</div></div>
        <div class="metric"><div class="metric-label">总市值</div><div class="metric-value">${num(p.market_cap)} 亿</div></div>
        <div class="metric"><div class="metric-label">流通市值</div><div class="metric-value">${num(p.float_cap)} 亿</div></div>
      </div>
    </div>`;
}

// ============================== 事件绑定 ==============================
function bindPage(route) {
  clearTimeout(state.rankTimer);

  if (route === 'review') {
    $$('.review-tabs .tab').forEach((t) => t.addEventListener('click', () => {
      $$('.review-tabs .tab').forEach((x) => x.classList.remove('active'));
      t.classList.add('active');
      const el = document.getElementById(t.dataset.anchor);
      if (el) el.scrollIntoView({ behavior: 'smooth', block: 'start' });
    }));
    const tg = $('#rv-toggle-engine');
    if (tg) tg.addEventListener('click', async () => {
      const cur = (await api('/api/engine')).on;
      await api('/api/engine', { method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ on: !cur }) });
      toast(!cur ? '已恢复自动运行' : '已暂停自动运行（网页仍可浏览）');
      delete state.pageCache['review'];
      refreshPage();
    });
    const rf = $('#rv-refresh');
    if (rf) rf.addEventListener('click', () => refreshPage());
    const sv = $('#rv-save-note');
    if (sv) sv.addEventListener('click', async () => {
      await api('/api/review/note', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ date: state.reviewDate || '', content: $('#rv-note-text').value }),
      });
      toast('复盘笔记已保存');
      delete state.pageCache['review'];
    });
    const ex = $('#rv-export');
    if (ex) ex.addEventListener('click', async () => {
      const data = await api('/api/review/overview');
      const blob = new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' });
      const a = document.createElement('a');
      a.href = URL.createObjectURL(blob);
      a.download = `复盘总览_${data.date}.json`;
      a.click();
      URL.revokeObjectURL(a.href);
    });
  }

  if (route === 'news') {
    const filter = $('#news-country-only');
    if (filter) filter.addEventListener('change', () => {
      $$('.news-card').forEach((c) => {
        c.style.display = !filter.checked || c.classList.contains('is-country') ? '' : 'none';
      });
    });
    const rf = $('#news-refresh');
    if (rf) rf.addEventListener('click', async () => {
      await api('/api/news?limit=60&force=1');
      refreshPage();
    });
    $$('.news-stock-pill').forEach((el) => el.addEventListener('click', () => {
      const code = el.dataset.stock;
      state.newsStockFilter = state.newsStockFilter === code ? '' : code;
      refreshPage();
    }));
    const clear = $('#news-clear-stock');
    if (clear) clear.addEventListener('click', () => { state.newsStockFilter = ''; refreshPage(); });
    $$('.news-stock').forEach((el) => el.addEventListener('click', () => {
      state.historyCode = el.dataset.code;
      delete state.pageCache['history'];
      navigate('history');
    }));
  }

  if (route === 'doji') {
    $$('[data-kline]').forEach((b) => b.addEventListener('click', () => {
      const list = b.dataset.kind === 'pending' ? state.dojiPending : state.dojiVerified;
      const item = (list || []).find((x) => x.code === b.dataset.kline);
      if (item) openDojiChart(item);
    }));
    const rf = $('#doji-refresh');
    if (rf) rf.addEventListener('click', () => refreshPage());
  }

  if (route === 'first-board') {
    const s = $('#fb-search');
    if (s) s.addEventListener('input', () => {
      const q = s.value.trim();
      $$('#fb-table tbody tr').forEach((tr) => {
        tr.style.display = !q || tr.dataset.code.includes(q) || tr.dataset.name.includes(q) ? '' : 'none';
      });
    });
    const scan = $('#fb-scan');
    if (scan) scan.addEventListener('click', async () => {
      const r = await api('/api/strategy/scan', { method: 'POST' });
      toast(`扫描完成：池1 ${r.first_board} 只 / 池2 ${r.yijiner} 只`);
      refreshPage();
    });
  }

  if (route === 'yijiner') {
    const btn = $('#yj-refresh');
    if (btn) btn.addEventListener('click', async () => {
      await api('/api/ladder/refresh', { method: 'POST' });
      refreshPage();
    });
  }

  if (route === 'rank') {
    const auto = $('#rank-auto');
    if (auto) {
      auto.checked = state.rankAuto;
      auto.addEventListener('change', () => { state.rankAuto = auto.checked; });
    }
    const btn = $('#rank-refresh');
    if (btn) btn.addEventListener('click', async () => {
      await api('/api/ladder/refresh', { method: 'POST' });
      refreshPage();
    });
    const renderBook = async (code) => {
      const box = $('#rank-book');
      if (!box) return;
      if (!code) { box.innerHTML = ''; return; }
      try {
        const d = await api('/api/orderbook/one?code=' + encodeURIComponent(code));
        const r = d.item;
        if (!r) { box.innerHTML = ''; return; }
        const seal = r.seal_amt > 0 ? (r.seal_amt / 1e4).toFixed(0) + ' 万' : '--';
        const bidSum = r.bids.reduce((a, b) => a + (b.price > 0 ? b.vol : 0), 0);
        const askSum = r.asks.reduce((a, b) => a + (b.price > 0 ? b.vol : 0), 0);
        const ratio = (bidSum + askSum) > 0 ? ((bidSum - askSum) / (bidSum + askSum) * 100).toFixed(1) + '%' : '--';
        box.innerHTML = `<div class="rank-book">
          <div class="rb-title">当前标的盘口 · ${esc(r.name)} ${esc(r.code)}</div>
          <div class="rb-body">
            <div>${[4, 3, 2, 1, 0].map((i) => obRow(r.asks[i], '卖' + (i + 1), 'ask')).join('')}</div>
            <div class="rb-mid">现价 ${r.price.toFixed(2)} · 封单 <b>${seal}</b> · 委比 <b>${ratio}</b></div>
            <div>${[0, 1, 2, 3, 4].map((i) => obRow(r.bids[i], '买' + (i + 1), 'bid')).join('')}</div>
          </div>
        </div>`;
      } catch (e) { box.innerHTML = ''; }
    };
    window.__rankBook = renderBook;
    const _rb = $('#rank-book');
    if (_rb && _rb.dataset.code) renderBook(_rb.dataset.code);
    scheduleRank();
  }

  if (route === 'positions') {
    renderEquityChart(state.equity || []);
    // 盘中每 10 秒自动刷新持仓盈亏（收盘后停止）
    clearInterval(window.__posTimer);
    window.__posTimer = setInterval(() => {
      if (location.hash !== '#positions') { clearInterval(window.__posTimer); return; }
      const hm = new Date().getHours() * 100 + new Date().getMinutes();
      if (hm < 925 || hm > 1505) { clearInterval(window.__posTimer); return; }
      delete state.pageCache['positions'];
      render();
    }, 10000);
  }

  if (route === 'blueprint') {
    api(`/api/index/blueprint?days=${bpState.days}&mode=${bpState.mode}`).then(renderBpChart).catch(() => {});
    const m = $('#bp-mode'), dd = $('#bp-days');
    if (m) m.addEventListener('change', () => { bpState.mode = m.value; refreshPage(); });
    if (dd) dd.addEventListener('change', () => { bpState.days = Number(dd.value); refreshPage(); });
    $$('[data-bp]').forEach((tr) => tr.addEventListener('click', () => {
      bpState.board = tr.dataset.bp;
      api(`/api/index/blueprint?days=${bpState.days}&mode=${bpState.mode}`).then(renderBpChart).catch(() => {});
      $$('[data-bp]').forEach((x) => x.classList.remove('on'));
      tr.classList.add('on');
    }));
  }

  if (route === 'orderbook') {
    const btn = $('#ob-refresh');
    if (btn) btn.addEventListener('click', () => refreshPage());
    clearInterval(window.__obTimer);
    window.__obTimer = setInterval(() => {
      if (location.hash !== '#orderbook') { clearInterval(window.__obTimer); return; }
      refreshPage();
    }, 5000);
  }

  if (route === 'blacklist') {
    const add = $('#bl-add');
    if (add) add.addEventListener('click', async () => {
      const code = (($('#bl-code') || {}).value || '').trim();
      if (!code) return;
      try {
        await api('/api/blacklist', { method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ code, reason: (($('#bl-reason') || {}).value || '').trim() }) });
        toast('已加入黑名单');
        refreshPage();
      } catch (e) { toast('失败：' + e.message); }
    });
    $$('#view [data-del]').forEach((b) => b.addEventListener('click', async () => {
      if (!confirm('从黑名单移除 ' + b.dataset.del + '？')) return;
      try { await api('/api/blacklist/' + b.dataset.del, { method: 'DELETE' }); refreshPage(); }
      catch (e) { toast('失败：' + e.message); }
    }));
  }

  if (route === 'strategies') {
    (async () => {
      const box = $('#my-style-preview');
      if (!box) return;
      try {
        const [st, ms] = await Promise.all([api('/api/mytrades/style'), api('/api/mytrades?limit=500')]);
        const s = ms.stats || {};
        const text = (st.content || '').trim();
        const brief = text.split('\n').filter((x) => x.trim() && !x.trim().startsWith('#')).slice(0, 4).join('　');
        box.innerHTML = `
          <div class="stat-row" style="grid-template-columns:repeat(4,1fr);gap:10px;margin-bottom:10px">
            <div class="stat"><div class="stat-label">已记录</div><div class="stat-value">${s.total || 0}</div></div>
            <div class="stat"><div class="stat-label">胜率</div><div class="stat-value">${s.win_rate || 0}%</div></div>
            <div class="stat"><div class="stat-label">累计盈亏</div><div class="stat-value ${clsPct(s.total_pnl || 0)}">${money(s.total_pnl || 0)}</div></div>
            <div class="stat"><div class="stat-label">盈亏比</div><div class="stat-value">${s.avg_loss ? (Math.abs(s.avg_win || 0) / Math.abs(s.avg_loss)).toFixed(2) : '—'}</div></div>
          </div>
          <div style="font-size:12.5px;color:#5b6472;line-height:1.7">${brief ? esc(brief) : '还没有沉淀内容——去「我的操作」记录买卖、写下你的模式，这里会自动显示。'}</div>`;
      } catch (e) {
        box.innerHTML = '<span class="muted">读取失败：' + esc(e.message) + '</span>';
      }
    })();
    const btRun = $('#bt-run');
    if (btRun) btRun.addEventListener('click', runBacktest);
    if (state.backtest) renderBacktestChart(state.backtest);
    $$('[data-new]').forEach((b) => b.addEventListener('click', () => openStrategyModal(b.dataset.new)));
    $$('.strategy-card').forEach((card) => {
      const id = Number(card.dataset.id);
      const save = $('[data-save]', card);
      const del = $('[data-del]', card);
      if (save) save.addEventListener('click', async () => {
        const item = {
          name: $('[data-f="name"]', card).value.trim(),
          description: $('[data-f="description"]', card).value.trim(),
          content: $('[data-f="content"]', card).value,
          enabled: $('[data-f="enabled"]', card).checked ? 1 : 0,
          side: card.querySelector('.side-dot').classList.contains('buy') ? 'buy' : 'sell',
        };
        if (!item.name) return toast('名称不能为空');
        await api('/api/strategies/' + id, { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(item) });
        toast('已保存');
        refreshPage();
      });
      if (del) del.addEventListener('click', async () => {
        if (!confirm('删除该策略？')) return;
        await api('/api/strategies/' + id, { method: 'DELETE' });
        toast('已删除');
        refreshPage();
      });
    });
  }

  if (route === 'ladder') {
    const btn = $('#ladder-refresh');
    if (btn) btn.addEventListener('click', async () => {
      const r = await api('/api/ladder/refresh', { method: 'POST' });
      toast(r.message || '已更新');
      refreshPage();
    });
  }

  if (route === 'mytrades') {
    renderMyTradeCurve(state.mtCurve);
    const save = $('#mt-save');
    if (save) save.addEventListener('click', async () => {
      const body = {
        side: ($('#mt-side') || {}).value || 'buy',
        code: (($('#mt-code') || {}).value || '').trim().toUpperCase(),
        date: ($('#mt-date') || {}).value || '',
        time: (($('#mt-time') || {}).value || '').trim(),
        price: ($('#mt-price') || {}).value,
        shares: ($('#mt-shares') || {}).value,
        note: (($('#mt-note') || {}).value || '').trim(),
      };
      if (!body.code || !body.price) { toast('代码和价格必填'); return; }
      if (body.date) body.date = body.date.replace(/-/g, '-');
      try {
        await api('/api/mytrades', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
        toast('已记录');
        refreshPage();
      } catch (e) { toast('失败：' + e.message); }
    });
    $$('#view [data-del]').forEach((b) => b.addEventListener('click', async (ev) => {
      ev.stopPropagation();
      if (!confirm('删除这条记录？')) return;
      try { await api('/api/mytrades/' + b.dataset.del, { method: 'DELETE' }); refreshPage(); }
      catch (e) { toast('删除失败：' + e.message); }
    }));
    $$('#view tr[data-id]').forEach((tr) => tr.addEventListener('click', () => {
      showMyTradeDetail(tr.dataset.code, tr.dataset.date);
    }));
    const sv = $('#mt-style-save');
    if (sv) sv.addEventListener('click', async () => {
      try {
        await api('/api/mytrades/style', { method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ content: ($('#mt-style') || {}).value || '' }) });
        toast('已保存');
      } catch (e) { toast('保存失败：' + e.message); }
    });
  }

  if (route === 'history') {
    $('#stock-list').addEventListener('click', (e) => {
      const it = e.target.closest('.stock-item');
      if (!it) return;
      const code = it.dataset.code;
      if (code === state.historyCode) return;
      state.historyCode = code;
      $$('#stock-list .stock-item').forEach((el) => el.classList.toggle('active', el.dataset.code === code));
      const exp = $('#btn-export');
      if (exp) exp.href = `/api/export/kline?code=${encodeURIComponent(code)}&period=${state.historyPeriod}`;
      loadHistoryDetail(code);
    });
    const hs = $('#hist-search');
    if (hs) {
      let histTimer;
      hs.addEventListener('input', () => {
        clearTimeout(histTimer);
        histTimer = setTimeout(async () => {
          const q = hs.value.trim().toLowerCase();
          const list = !q ? state.historyStocks
            : state.historyStocks.filter((s) => (s.code + (s.name || '')).toLowerCase().includes(q));
          $('#stock-list').innerHTML = list.map((s) => stockItem(s, state.historyCode)).join('')
            || '<div class="muted" style="padding:10px">没有匹配的股票</div>';
        }, 250);
      });
    }
    $$('#period-tabs .tab').forEach((t) => t.addEventListener('click', () => {
      state.historyPeriod = t.dataset.period;
      $$('#period-tabs .tab').forEach((x) => x.classList.toggle('active', x.dataset.period === state.historyPeriod));
      if (state.historyCode) loadHistoryData();
    }));
    const imp = $('#file-import');
    if (imp) imp.addEventListener('change', async () => {
      const f = imp.files[0];
      if (!f) return;
      const text = await f.text();
      try {
        const r = await api('/api/import/kline', {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ code: state.historyCode, period: state.historyPeriod, csv: text }),
        });
        toast(`导入完成：${r.inserted} 行`);
        refreshPage();
      } catch (e) { toast('导入失败：' + e.message); }
    });
    loadHistoryData();
  }
}

function scheduleRank() {
  clearTimeout(state.rankTimer);
  state.rankTimer = setTimeout(() => {
    if (state.route !== 'rank' || !state.rankAuto) return;
    delete state.pageCache['rank'];
    render();
  }, 10000);
}

// ============================== 历史数据 ==============================
async function loadHistoryDetail(code) {
  const slot = $('#profile-slot');
  if (slot) {
    let p = state.profileCache[code];
    if (p === undefined) {
      try { p = await api('/api/stock/' + encodeURIComponent(code)); }
      catch (e) { p = null; }
      if (Object.keys(state.profileCache).length > 200) state.profileCache = {};
      state.profileCache[code] = p;
    }
    slot.innerHTML = p ? profileCard(p) : '<div class="card empty">暂无资料</div>';
  }
  loadHistoryData();
}

async function loadHistoryData() {
  const code = state.historyCode;
  if (!code) return;
  const period = state.historyPeriod;
  if (period === 'tick') {
    const chartEl = $('#kline-chart');
    chartEl.style.display = 'none';
    chartEl.innerHTML = '';
    const d = await api(`/api/ticks?code=${encodeURIComponent(code)}`);
    const rows = d.list.map((r) => `<tr><td>${r.time}</td><td class="num">${num(r.price)}</td><td class="num">${num(r.volume, 0)}</td><td class="num">${money(r.amount)}</td></tr>`).join('');
    $('#tick-table').innerHTML = `
      <div class="table-wrap"><table class="table">
        <thead><tr><th>时间</th><th class="num">价格</th><th class="num">成交量（手）</th><th class="num">成交额</th></tr></thead>
        <tbody>${rows || '<tr><td colspan="4" class="empty">暂无 Tick 数据</td></tr>'}</tbody>
      </table></div>`;
    return;
  }
  $('#tick-table').innerHTML = '';
  const chartEl = $('#kline-chart');
  chartEl.style.display = '';
  const key = code + '|' + period;
  let bars = state.klineCache[key];
  if (!bars) {
    const d = await api(`/api/kline?code=${encodeURIComponent(code)}&period=${period}`);
    bars = d.bars || [];
    if (Object.keys(state.klineCache).length > 60) state.klineCache = {};
    state.klineCache[key] = bars;
  }
  try { renderKlineChart(bars); } catch (e) {
    console.error('K线渲染失败', e);
    const el = $('#kline-chart');
    if (el) el.innerHTML = '<div class="empty">图表渲染失败：' + esc(e.message) + '</div>';
  }
  const last = bars.slice(-30).reverse();
  const rows = last.map((b) => `<tr><td>${b.time}</td><td class="num">${num(b.open)}</td><td class="num">${num(b.high)}</td><td class="num">${num(b.low)}</td><td class="num">${num(b.close)}</td><td class="num">${num(b.volume, 0)}</td><td class="num">${money(b.amount)}</td></tr>`).join('');
  $('#tick-table').innerHTML = `
    <div class="table-wrap"><table class="table">
      <thead><tr><th>时间</th><th class="num">开</th><th class="num">高</th><th class="num">低</th><th class="num">收</th><th class="num">成交量</th><th class="num">成交额</th></tr></thead>
      <tbody>${rows}</tbody>
    </table></div>`;
}

function calcMACD(closes) {
  const ema = (arr, n) => {
    const out = []; const k = 2 / (n + 1);
    for (let i = 0; i < arr.length; i++) out.push(i === 0 ? arr[i] : arr[i] * k + out[i - 1] * (1 - k));
    return out;
  };
  const e12 = ema(closes, 12), e26 = ema(closes, 26);
  const dif = e12.map((v, i) => +(v - e26[i]).toFixed(3));
  const dea = ema(dif, 9).map((v) => +v.toFixed(3));
  const macd = dif.map((v, i) => +((v - dea[i]) * 2).toFixed(3));
  return { dif, dea, macd };
}

function limitMarkers(bars, code) {
  if (state.historyPeriod !== '1d') return [];
  const st = (state.historyStocks || []).find((s) => s.code === code);
  const isST = st ? !!st.is_st : false;
  const c = String(code || '');
  const board = c.startsWith('300') || c.startsWith('301') || c.startsWith('688') ? 20
              : (c.startsWith('8') || c.startsWith('4')) ? 30 : 10;
  const th = isST ? 5 : board;
  const up = [], down = [];
  for (let i = 0; i < bars.length; i++) {
    const b = bars[i];
    let pct = b.pct_chg;
    if (pct == null && b.pre_close) pct = (b.close / b.pre_close - 1) * 100;
    if (pct == null) continue;
    pct = Number(pct);
    if (pct >= th - 0.2) up.push([b.time, b.high]);
    else if (pct <= -th + 0.2) down.push([b.time, b.low]);
  }
  return { up, down };
}

// ECharts 兜底：本地文件加载失败时重试一次，并给出可见提示
function ensureEcharts(done) {
  if (window.echarts) { done(true); return; }
  const s = document.createElement('script');
  s.src = '/static/js/vendor/echarts.min.js?retry=' + Date.now();
  s.onload = () => done(!!window.echarts);
  s.onerror = () => done(false);
  document.head.appendChild(s);
}

function renderKlineChart(bars) {
  const el = $('#kline-chart');
  if (!el) return;
  if (!bars || !bars.length) { el.innerHTML = '<div class="empty">暂无 K 线数据</div>'; return; }
  if (!window.echarts) {
    el.innerHTML = '<div class="empty">正在加载图表库…</div>';
    ensureEcharts((ok) => {
      if (ok) { try { renderKlineChart(bars); } catch (e) { el.innerHTML = '<div class="empty">图表渲染失败：' + esc(e.message) + '</div>'; } }
      else el.innerHTML = '<div class="empty">图表库加载失败（/static/js/vendor/echarts.min.js）</div>';
    });
    return;
  }
  const old = echarts.getInstanceByDom(el);
  if (old) old.dispose();
  const chart = echarts.init(el);
  const times = bars.map((b) => b.time);
  const data = bars.map((b) => [b.open, b.close, b.low, b.high]);
  const closes = bars.map((b) => b.close);
  const vols = bars.map((b) => ({ value: b.volume, itemStyle: { color: b.close >= b.open ? '#e23a3a' : '#1a9c6b' } }));
  const ma5 = calcMA(closes, 5), ma10 = calcMA(closes, 10), ma20 = calcMA(closes, 20), ma60 = calcMA(closes, 60);
  const { dif, dea, macd } = calcMACD(closes);
  const marks = limitMarkers(bars, state.historyCode);
  const up = '#e23a3a', down = '#1a9c6b', gridColor = '#eef1f5', textColor = '#8b94a6', axisColor = '#e6e9ee';
  const fmtMA = (v) => (v === '-' || v == null ? '-' : num(v));
  chart.setOption({
    animation: false,
    backgroundColor: '#fff',
    legend: { data: ['MA5', 'MA10', 'MA20', 'MA60'], top: 2, left: 8, itemWidth: 14, itemHeight: 8, textStyle: { fontSize: 10, color: '#666' } },
    tooltip: {
      trigger: 'axis', axisPointer: { type: 'cross' },
      backgroundColor: 'rgba(255,255,255,.97)', borderColor: '#e6e9ee', padding: 8,
      textStyle: { color: '#333', fontSize: 11 },
      formatter: (ps) => {
        if (!ps || !ps.length) return '';
        const i = ps[0].dataIndex, b = bars[i];
        if (!b) return '';
        const chg = b.open ? ((b.close - b.open) / b.open * 100) : 0;
        const c = b.close >= b.open ? up : down;
        return `<div style="line-height:1.75">`
          + `<div style="font-weight:600;margin-bottom:2px">${b.time}</div>`
          + `<div>开 ${num(b.open)}　高 ${num(b.high)}　低 ${num(b.low)}　收 <b style="color:${c}">${num(b.close)}</b></div>`
          + `<div>涨跌 <b style="color:${c}">${num(chg, 2)}%</b>　量 ${num(b.volume, 0)}　额 ${money(b.amount)}</div>`
          + `<div>MA5 ${fmtMA(ma5[i])}　MA10 ${fmtMA(ma10[i])}　MA20 ${fmtMA(ma20[i])}　MA60 ${fmtMA(ma60[i])}</div>`
          + `</div>`;
      },
    },
    axisPointer: { link: [{ xAxisIndex: 'all' }] },
    grid: [
      { left: 56, right: 56, top: 28, height: '46%' },
      { left: 56, right: 56, top: '57%', height: '13%' },
      { left: 56, right: 56, top: '76%', height: '13%' },
    ],
    xAxis: [
      { type: 'category', data: times, gridIndex: 0, boundaryGap: true, axisLine: { lineStyle: { color: axisColor } }, axisTick: { show: false }, axisLabel: { show: false }, splitLine: { show: false } },
      { type: 'category', data: times, gridIndex: 1, boundaryGap: true, axisLine: { lineStyle: { color: axisColor } }, axisTick: { show: false }, axisLabel: { show: false }, splitLine: { show: false } },
      { type: 'category', data: times, gridIndex: 2, boundaryGap: true, axisLine: { lineStyle: { color: axisColor } }, axisTick: { show: false }, axisLabel: { color: textColor, fontSize: 10 }, splitLine: { show: false } },
    ],
    yAxis: [
      { scale: true, gridIndex: 0, position: 'right', splitLine: { lineStyle: { color: gridColor } }, axisLabel: { color: textColor, fontSize: 10 }, axisLine: { show: false }, axisTick: { show: false } },
      { scale: true, gridIndex: 1, position: 'right', splitLine: { show: false }, axisLabel: { show: false }, axisLine: { show: false }, axisTick: { show: false } },
      { scale: true, gridIndex: 2, position: 'right', splitLine: { show: false }, axisLabel: { show: false }, axisLine: { show: false }, axisTick: { show: false } },
    ],
    dataZoom: [
      { type: 'inside', xAxisIndex: [0, 1, 2], start: 55, end: 100 },
      { type: 'slider', xAxisIndex: [0, 1, 2], start: 55, end: 100, bottom: 2, height: 18, borderColor: '#eef1f5', fillerColor: 'rgba(64,128,255,.08)', handleStyle: { color: '#8fa8d8' }, textStyle: { color: textColor, fontSize: 9 } },
    ],
    series: [
      { name: 'K', type: 'candlestick', data, itemStyle: { color: up, color0: down, borderColor: up, borderColor0: down } },
      { name: '涨停', type: 'scatter', data: marks.up, symbol: 'triangle', symbolSize: 11,
        symbolOffset: [0, -13], itemStyle: { color: '#f5222d', borderColor: '#fff', borderWidth: 1 },
        xAxisIndex: 0, yAxisIndex: 0, silent: true, z: 6 },
      { name: '跌停', type: 'scatter', data: marks.down, symbol: 'triangle', symbolRotate: 180,
        symbolSize: 11, symbolOffset: [0, 13], itemStyle: { color: '#00a870', borderColor: '#fff', borderWidth: 1 },
        xAxisIndex: 0, yAxisIndex: 0, silent: true, z: 6 },
      { name: 'MA5', type: 'line', data: ma5, showSymbol: false, smooth: true, lineStyle: { width: 1, color: '#f0a020' } },
      { name: 'MA10', type: 'line', data: ma10, showSymbol: false, smooth: true, lineStyle: { width: 1, color: '#2f80ed' } },
      { name: 'MA20', type: 'line', data: ma20, showSymbol: false, smooth: true, lineStyle: { width: 1, color: '#9b51e0' } },
      { name: 'MA60', type: 'line', data: ma60, showSymbol: false, smooth: true, lineStyle: { width: 1, color: '#27ae60' } },
      { name: 'VOL', type: 'bar', xAxisIndex: 1, yAxisIndex: 1, data: vols, barWidth: '60%' },
      { name: 'DIF', type: 'line', xAxisIndex: 2, yAxisIndex: 2, data: dif, showSymbol: false, lineStyle: { width: 1, color: '#f0a020' } },
      { name: 'DEA', type: 'line', xAxisIndex: 2, yAxisIndex: 2, data: dea, showSymbol: false, lineStyle: { width: 1, color: '#2f80ed' } },
      { name: 'MACD', type: 'bar', xAxisIndex: 2, yAxisIndex: 2, data: macd.map((v) => ({ value: v, itemStyle: { color: v >= 0 ? up : down } })), barWidth: '50%' },
    ],
  });
  window.addEventListener('resize', () => chart.resize(), { once: true });
}

// ============================== 十字星 K 线 ==============================
function calcMA(arr, n) {
  const out = [];
  for (let i = 0; i < arr.length; i++) {
    if (i < n - 1) { out.push('-'); continue; }
    let s = 0;
    for (let j = i - n + 1; j <= i; j++) s += arr[j];
    out.push(+(s / n).toFixed(2));
  }
  return out;
}

function renderDojiKline(el, bars, item) {
  if (!el) return;
  if (!bars || !bars.length) { el.innerHTML = '<div class="empty">暂无 K 线</div>'; return; }
  if (!window.echarts) { el.innerHTML = '<div class="empty">图表库未加载（需要联网加载 ECharts）</div>'; return; }
  const old = echarts.getInstanceByDom(el);
  if (old) old.dispose();
  const chart = echarts.init(el);
  const dates = bars.map((b) => b.time);
  const kdata = bars.map((b) => [b.open, b.close, b.low, b.high]);
  const closes = bars.map((b) => b.close);
  const vols = bars.map((b) => ({
    value: b.volume,
    itemStyle: { color: b.close >= b.open ? '#e23a3a' : '#1a9c6b' },
  }));
  const dojiIdx = dates.indexOf(item.doji_date);
  const boardIdx = item.board_date ? dates.indexOf(item.board_date) : -1;
  const startIdx = Math.max(0, dojiIdx - (item.down_days || 2));
  const endIdx = boardIdx >= 0 ? boardIdx : dojiIdx;
  const markArea = dojiIdx >= 0 ? {
    silent: true,
    itemStyle: { color: 'rgba(37,99,235,0.06)' },
    label: { show: true, position: 'top', color: '#2563eb', fontSize: 10, formatter: boardIdx >= 0 ? '十字星首板' : '待启动' },
    data: [[{ xAxis: dates[startIdx] }, { xAxis: dates[endIdx] }]],
  } : undefined;
  const markPoint = dojiIdx >= 0 ? {
    symbolSize: 44,
    label: { fontSize: 10, color: '#fff' },
    data: [
      { name: '十字星', coord: [dates[dojiIdx], bars[dojiIdx].high * 1.012], value: '十字星', itemStyle: { color: '#e6a23c' } },
      ...(boardIdx >= 0 ? [{ name: '首板', coord: [dates[boardIdx], bars[boardIdx].high * 1.012], value: '首板', itemStyle: { color: '#e23a3a' } }] : []),
    ],
  } : undefined;
  chart.setOption({
    animation: false,
    backgroundColor: '#fff',
    legend: { top: 4, left: 8, itemWidth: 12, itemHeight: 8, textStyle: { fontSize: 10, color: '#6b7280' }, data: ['MA5', 'MA10', 'MA20', 'MA60'] },
    grid: [{ left: 56, right: 18, top: 34, height: '58%' }, { left: 56, right: 18, top: '74%', height: '14%' }],
    xAxis: [
      { type: 'category', data: dates, boundaryGap: true, axisLine: { lineStyle: { color: '#e5e8ec' } }, axisLabel: { color: '#8b94a6', fontSize: 10 }, axisTick: { show: false } },
      { type: 'category', gridIndex: 1, data: dates, axisLabel: { show: false }, axisLine: { lineStyle: { color: '#e5e8ec' } }, axisTick: { show: false } },
    ],
    yAxis: [
      { scale: true, splitLine: { lineStyle: { color: '#f0f2f5' } }, axisLabel: { color: '#8b94a6', fontSize: 10 }, axisLine: { show: false }, axisTick: { show: false } },
      { gridIndex: 1, splitLine: { show: false }, axisLabel: { show: false }, axisLine: { show: false }, axisTick: { show: false } },
    ],
    dataZoom: [
      { type: 'inside', xAxisIndex: [0, 1], start: Math.max(0, 100 - 46), end: 100 },
      { type: 'slider', xAxisIndex: [0, 1], start: Math.max(0, 100 - 46), end: 100, height: 18, bottom: 4, borderColor: '#e5e8ec', fillerColor: 'rgba(37,99,235,0.08)', handleStyle: { color: '#c7d2e0' }, textStyle: { color: '#8b94a6', fontSize: 9 } },
    ],
    tooltip: {
      trigger: 'axis', axisPointer: { type: 'cross', lineStyle: { color: '#c7d2e0', type: 'dashed' } },
      backgroundColor: 'rgba(17,24,39,0.92)', borderWidth: 0, textStyle: { color: '#fff', fontSize: 11 },
      formatter: (ps) => {
        const i = ps[0].dataIndex;
        const b = bars[i];
        const prev = i > 0 ? bars[i - 1].close : b.open;
        const chg = ((b.close / prev - 1) * 100).toFixed(2);
        return `<b>${b.time}</b><br/>开 ${b.open}　高 ${b.high}<br/>低 ${b.low}　收 ${b.close}<br/>涨跌 ${chg}%　量 ${Math.round(b.volume)}`;
      },
    },
    series: [
      { name: 'K线', type: 'candlestick', data: kdata, markArea, markPoint, barMaxWidth: 12,
        itemStyle: { color: '#e23a3a', color0: '#1a9c6b', borderColor: '#e23a3a', borderColor0: '#1a9c6b' } },
      { name: 'MA5', type: 'line', data: calcMA(closes, 5), smooth: true, showSymbol: false, lineStyle: { width: 1, color: '#e6a23c' } },
      { name: 'MA10', type: 'line', data: calcMA(closes, 10), smooth: true, showSymbol: false, lineStyle: { width: 1, color: '#9b59b6' } },
      { name: 'MA20', type: 'line', data: calcMA(closes, 20), smooth: true, showSymbol: false, lineStyle: { width: 1, color: '#3b82f6' } },
      { name: 'MA60', type: 'line', data: calcMA(closes, 60), smooth: true, showSymbol: false, lineStyle: { width: 1, color: '#16a34a' } },
      { name: '成交量', type: 'bar', xAxisIndex: 1, yAxisIndex: 1, data: vols, barMaxWidth: 12 },
    ],
  });
  setTimeout(() => chart.resize(), 60);
  window.addEventListener('resize', () => chart.resize());
}

function openDojiChart(item) {
  const mask = document.createElement('div');
  mask.className = 'modal-mask';
  mask.innerHTML = `<div class="modal chart-modal">
    <div class="modal-head">
      <div><b>${esc(item.name)}</b> <span class="code">${item.code}</span> <span class="badge ${item.board_date ? 'badge-blue' : 'badge-amber'}">${item.board_date ? '十字星首板验证' : '待启动'}</span></div>
      <button class="icon-btn" data-close>×</button>
    </div>
    <div class="modal-body" style="padding:6px 12px 12px">
      <div class="chart-meta">${item.board_date
        ? `连跌 <b>${item.down_days}</b> 天（${esc(item.sector)}）· 十字星 <b>${item.doji_date}</b> · 首板 <b>${item.board_date}</b>（间隔 ${item.gap} 天）· 首板涨幅 <b class="up">${pct(item.board_pct)}</b>`
        : `连跌 <b>${item.down_days}</b> 天（${esc(item.sector)}）· 十字星 <b>${item.doji_date}</b> · 待启动（剩 <b>${item.window_left}</b> 天等首板）`}</div>
      <div id="doji-chart" style="height:560px"></div>
    </div>
  </div>`;
  document.body.appendChild(mask);
  $$('[data-close]', mask).forEach((b) => b.addEventListener('click', () => mask.remove()));
  mask.addEventListener('click', (e) => { if (e.target === mask) mask.remove(); });
  api(`/api/kline?code=${encodeURIComponent(item.code)}&period=1d`).then((d) => {
    renderDojiKline($('#doji-chart', mask), d.bars, item);
  });
}

// ============================== 策略弹窗 ==============================
function openStrategyModal(side) {
  const mask = document.createElement('div');
  mask.className = 'modal-mask';
  mask.innerHTML = `
    <div class="modal">
      <div class="modal-head"><span>新增${side === 'buy' ? '买入' : '卖出'}策略</span><button class="icon-btn" data-close>×</button></div>
      <div class="modal-body">
        <div class="field"><label>名称</label><input class="input" id="m-name" placeholder="如：首板打板买入"></div>
        <div class="field"><label>说明</label><input class="input" id="m-desc" placeholder="一句话说明"></div>
        <div class="field"><label>策略内容</label><textarea class="textarea" id="m-content" rows="10" placeholder="写入你的买卖规则"></textarea></div>
      </div>
      <div class="modal-foot"><button class="btn" data-close>取消</button><button class="btn btn-primary" id="m-save">创建</button></div>
    </div>`;
  document.body.appendChild(mask);
  const close = () => mask.remove();
  $$('[data-close]', mask).forEach((b) => b.addEventListener('click', close));
  mask.addEventListener('click', (e) => { if (e.target === mask) close(); });
  $('#m-save', mask).addEventListener('click', async () => {
    const name = $('#m-name', mask).value.trim();
    if (!name) return toast('名称不能为空');
    await api('/api/strategies', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ name, side, description: $('#m-desc', mask).value.trim(), content: $('#m-content', mask).value, enabled: 1 }),
    });
    close();
    toast('已创建');
    refreshPage();
  });
}

// ============================== 路由 ==============================
function currentRoute() {
  const h = (location.hash || '').replace(/^#\/?/, '');
  return NAV.some((n) => n.key === h) ? h : 'review';
}

let renderSeq = 0;
let progressTimer = null;

function startProgress() {
  const bar = $('#page-progress');
  if (!bar) return;
  bar.classList.remove('active', 'done');
  bar.style.width = '0';
  clearTimeout(progressTimer);
  progressTimer = setTimeout(() => bar.classList.add('active'), 120);
}

function stopProgress() {
  const bar = $('#page-progress');
  if (!bar) return;
  clearTimeout(progressTimer);
  bar.classList.remove('active');
  bar.classList.add('done');
  setTimeout(() => { bar.classList.remove('done'); bar.style.width = '0'; }, 450);
}

async function render() {
  const seq = ++renderSeq;
  const route = currentRoute();
  state.route = route;
  clearTimeout(state.rankTimer);
  renderNav();
  const meta = NAV.find((n) => n.key === route);
  $('#page-title').textContent = meta.label;
  $('#page-sub').textContent = meta.sub;
  window.scrollTo(0, 0);
  startProgress();

  const cached = state.pageCache[route];
  if (cached && Date.now() - cached.t < 15000) {
    $('#view').replaceChildren(cached.tpl.content.cloneNode(true));
    bindPage(route);
    stopProgress();
    return;
  }

  try {
    const html = await pages[route]();
    if (seq !== renderSeq) return;
    const tpl = document.createElement('template');
    tpl.innerHTML = html;
    state.pageCache[route] = { tpl, t: Date.now() };
    $('#view').replaceChildren(tpl.content.cloneNode(true));
    bindPage(route);
    stopProgress();
  } catch (e) {
    if (seq !== renderSeq) return;
    $('#view').innerHTML = `<div class="card empty">加载失败：${esc(e.message)}</div>`;
    stopProgress();
  }
}

function refreshPage() {
  state.pageCache = {};
  render();
}

function showNewsPopup(n) {
  const wrap = $('#news-popups');
  if (!wrap) return;
  const el = document.createElement('div');
  el.className = 'news-popup';
  el.innerHTML = `
    <div class="np-head"><span class="np-badge">重要</span><span class="np-reason">${esc(n.important_reason || '')}</span><span class="np-time">${esc(n.time)}</span><button class="np-close">×</button></div>
    <div class="np-title">${hlCountry(n.title)}</div>
    ${n.stocks && n.stocks.length ? `<div class="np-stocks">${n.stocks.slice(0, 4).map((s) => `<span class="np-stock">${esc(s.name)}</span>`).join('')}</div>` : ''}
    <a class="np-link" href="#/news">查看新闻 →</a>`;
  wrap.appendChild(el);
  el.querySelector('.np-close').addEventListener('click', () => el.remove());
  el.querySelector('.np-link').addEventListener('click', () => el.remove());
  setTimeout(() => el.remove(), 20000);
}

function startNewsAlerts() {
  let seen = new Set();
  try { seen = new Set(JSON.parse(localStorage.getItem('ss_seen_news') || '[]')); } catch (e) {}
  const check = async () => {
    try {
      const d = await api('/api/news?limit=20');
      let changed = false;
      let shown = 0;
      for (const n of (d.list || [])) {
        if (!n.important || seen.has(n.id)) continue;
        seen.add(n.id);
        changed = true;
        if (shown < 3) { showNewsPopup(n); shown++; }
      }
      if (changed) {
        try { localStorage.setItem('ss_seen_news', JSON.stringify([...seen].slice(-300))); } catch (e) {}
      }
    } catch (e) {}
  };
  check();
  setInterval(check, 60000);
}

async function init() {
  renderNav();
  try {
    state.overview = await api('/api/overview');
    const o = state.overview;
    $('#trade-date').textContent = `交易日 ${o.trade_date}`;
    $('#market-text').textContent = o.market_status;
    const dot = $('#market-dot');
    dot.className = 'dot' + (o.market_status === '交易中' ? ' live' : '');
  } catch (e) { console.error(e); }

  $('#btn-sync').addEventListener('click', async () => {
    const r = await api('/api/data/sync', { method: 'POST' });
    toast(r.message || '开始同步');
    if (!r.ok) return;
    const timer = setInterval(async () => {
      try {
        const s = await api('/api/data/sync/status');
        if (s.error) { clearInterval(timer); toast('同步失败：' + s.error); return; }
        if (s.running) { toast(`${s.message} ${s.progress}%`); }
        else { clearInterval(timer); toast(s.message || '同步完成'); refreshPage(); }
      } catch (e) { clearInterval(timer); }
    }, 2000);
  });

  $('#btn-refresh').addEventListener('click', async () => {
    try {
      const r = await api('/api/refresh', { method: 'POST' });
      toast(r.message || '已刷新');
      refreshPage();
    } catch (e) { toast('刷新失败'); }
  });

  startNewsAlerts();
  window.addEventListener('hashchange', () => render());
  render();
}

document.addEventListener('DOMContentLoaded', init);
