/* PriceRadar 前端：调用采集 API，渲染对比表 / 趋势图 / 象限图。
   所有图表手写 SVG，无第三方依赖，离线打开也能正常显示示例数据。 */

const API_BASE = location.protocol.startsWith('http') ? '' : 'http://127.0.0.1:8770';
const PLATFORM_COLOR = { jd: '#f87171', tb: '#fbbf24', pdd: '#f472b6' };
const SERIES_COLORS = ['#e879f9', '#38bdf8', '#a3e635', '#fb923c', '#c084fc'];

const state = {
  payload: null,
  online: false,
  sort: { key: 'price', dir: 'asc' },
  platformFilter: new Set(['jd', 'tb', 'pdd']),
  trendVisible: { median: true, min: true, max: true },
  selectedIds: new Set(),
  sampleView: 'raw',
  loading: false,
};

/* ---------------- 工具 ---------------- */
const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));
const esc = (text) => String(text ?? '').replace(/[&<>"']/g, (ch) => (
  { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[ch]
));
const money = (value) => '¥' + Number(value || 0).toLocaleString('zh-CN', {
  minimumFractionDigits: 2, maximumFractionDigits: 2,
});
const compact = (value) => {
  const num = Number(value || 0);
  if (num >= 10000) {
    const wan = num / 10000;
    const text = wan >= 10 || Number.isInteger(wan) ? wan.toFixed(0) : wan.toFixed(1);
    return text + '万';
  }
  return num.toLocaleString('zh-CN');
};
const shortTitle = (title, len = 16) => (title.length > len ? title.slice(0, len) + '…' : title);

function toast(message, duration = 3600) {
  const el = $('#toast');
  el.textContent = message;
  el.classList.add('show');
  clearTimeout(toast._timer);
  toast._timer = setTimeout(() => el.classList.remove('show'), duration);
}

function tooltip(html, x, y) {
  const el = $('#tooltip');
  el.innerHTML = html;
  el.style.left = x + 'px';
  el.style.top = y + 'px';
  el.classList.add('show');
}
function hideTooltip() { $('#tooltip').classList.remove('show'); }

async function fetchJSON(url, options = {}, timeout = 20000) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeout);
  try {
    const resp = await fetch(url, { ...options, signal: controller.signal });
    const data = await resp.json().catch(() => ({}));
    if (!resp.ok) throw new Error(data.error || `HTTP ${resp.status}`);
    return data;
  } finally {
    clearTimeout(timer);
  }
}

/* ---------------- 初始化 ---------------- */
async function init() {
  bindEvents();
  state.online = await probeServer();
  updateModeChip();

  let payload = null;
  if (state.online) {
    try {
      const resp = await fetchJSON(`${API_BASE}/api/sample`);
      payload = resp.data;
    } catch (err) { /* 忽略，回退到本地示例 */ }
  }
  if (!payload) payload = window.__SAMPLE__ || null;
  if (payload) {
    applyPayload(payload);
  } else {
    renderEmpty();
    toast('未找到初始化示例：请先执行 python cli.py build-web 生成 web/sample-data.js');
  }
}

async function probeServer() {
  try {
    const resp = await fetchJSON(`${API_BASE}/api/health`, {}, 1500);
    return Boolean(resp.ok);
  } catch (err) {
    return false;
  }
}

function updateModeChip(extra = '') {
  const chip = $('#modeChip');
  if (state.online) {
    chip.className = 'chip ok';
    chip.innerHTML = `<i class="dot"></i>采集服务已连接${extra ? ' · ' + extra : ''}`;
  } else {
    chip.className = 'chip warn';
    chip.innerHTML = '<i class="dot"></i>静态示例模式 · 未连接采集服务';
  }
}

/* ---------------- 事件 ---------------- */
function bindEvents() {
  $('#searchForm').addEventListener('submit', onRun);
  $('#quickKeywords').addEventListener('click', (e) => {
    const btn = e.target.closest('button[data-kw]');
    if (!btn) return;
    $('#keyword').value = btn.dataset.kw;
    onRun(new Event('submit'));
  });
  $('#platformToggles').addEventListener('click', (e) => {
    const btn = e.target.closest('button[data-platform]');
    if (!btn) return;
    btn.classList.toggle('active');
    if (!$$('#platformToggles .chip.active').length) btn.classList.add('active');
  });
  $('#toggleSample').addEventListener('click', () => {
    state.sampleView = state.sampleView === 'raw' ? 'cleaned' : 'raw';
    $('#toggleSample').textContent = state.sampleView === 'raw' ? '查看清洗后' : '查看原始数据';
    if (state.payload) renderSample(state.payload);
  });
  $('#copyCmd').addEventListener('click', async () => {
    try {
      await navigator.clipboard.writeText($('#usageCode').textContent);
      toast('命令已复制到剪贴板');
    } catch (err) {
      toast('复制失败，请手动选择命令');
    }
  });
  $('#tableLegend').addEventListener('click', (e) => {
    const chip = e.target.closest('[data-platform-filter]');
    if (!chip) return;
    const key = chip.dataset.platformFilter;
    if (state.platformFilter.has(key)) state.platformFilter.delete(key);
    else state.platformFilter.add(key);
    if (!state.platformFilter.size) state.platformFilter.add(key);
    renderTable(state.payload);
    renderTableLegend(state.payload);
  });
  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') hideTooltip();
  });
}

function activePlatforms() {
  return $$('#platformToggles .chip.active').map((el) => el.dataset.platform);
}

async function onRun(event) {
  if (event && event.preventDefault) event.preventDefault();
  if (state.loading) return;
  const keyword = $('#keyword').value.trim();
  if (!keyword) { toast('请输入搜索关键词'); return; }
  if (!state.online) {
    toast('静态示例模式：请先运行 python cli.py serve --port 8770，再刷新页面即可现场采集。', 5200);
    return;
  }
  const platforms = activePlatforms();
  const body = {
    keyword,
    platforms,
    source: $('#source').value,
    limit: Number($('#limit').value),
  };
  setLoading(true);
  try {
    const resp = await fetchJSON(`${API_BASE}/api/collect`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    }, 60000);
    applyPayload(resp.data);
    const errors = resp.data.meta.errors || [];
    if (errors.length) {
      toast(`${errors[0].platform_name} 采集失败：${errors[0].message}`, 6000);
    } else {
      toast(`采集完成：${resp.data.meta.keyword} · ${resp.data.clean.unique_count} 条有效商品`);
    }
  } catch (err) {
    toast(`采集失败：${err.message}`);
  } finally {
    setLoading(false);
  }
}

function setLoading(loading) {
  state.loading = loading;
  const btn = $('#runBtn');
  btn.disabled = loading;
  btn.classList.toggle('loading', loading);
  $('.run-label', btn).textContent = loading ? '采集运行中' : '现场运行脚本';
  const badge = $('#engineBadge');
  badge.textContent = loading ? '引擎运行中' : '引擎空闲';
  badge.classList.toggle('running', loading);
}

/* ---------------- 主渲染 ---------------- */
function applyPayload(payload) {
  state.payload = payload;
  state.selectedIds = new Set();
  state.sort = { key: 'price', dir: 'asc' };
  state.platformFilter = new Set(payload.meta.platforms);

  $('#elapsedChip').textContent = `耗时 ${payload.meta.elapsed_ms}ms · ${payload.clean.raw_count}→${payload.clean.unique_count} 条`;
  $('#cmdLine').textContent = payload.meta.command;
  $('#engineBadge').textContent = '引擎空闲';
  updateModeChip(payload.meta.source === 'live' ? 'live 源' : 'demo 源');

  renderKpis(payload);
  renderSample(payload);
  renderFunnel(payload);
  renderInsights(payload);
  renderPlatformStrip(payload);
  renderTableLegend(payload);
  renderTable(payload);
  renderTrend(payload);
  renderScatter(payload);
  renderGroups(payload);
}

function renderEmpty() {
  $('#kpis').innerHTML = '';
  $('#productTable').innerHTML = `<tbody><tr><td style="color:var(--muted);padding:26px 10px">
    暂无数据。请运行 <code>python cli.py build-web</code> 生成示例，或启动 <code>python cli.py serve</code> 后刷新。
  </td></tr></tbody>`;
}

function renderKpis(payload) {
  const stats = payload.stats;
  const groups = payload.groups;
  const best = payload.recommendations.best_value || {};
  const lowest = payload.recommendations.lowest || {};
  const maxSpread = groups.length ? Math.max(...groups.map((g) => g.spread)) : 0;
  const cards = [
    { label: '有效商品', value: stats.count, unit: '条', sub: `原始 ${payload.clean.raw_count} 条 · 去重 ${payload.clean.duplicate_count} · 无效 ${payload.clean.invalid_count}` },
    { label: '最低到手价', value: money(stats.min_price), sub: `${lowest.platform_name || ''} · ${shortTitle(lowest.shop || '', 12)}`, cls: 'accent' },
    { label: '中位价 / 价差', value: money(stats.median_price), sub: `最高 ${money(stats.max_price)} · 价差 ${money(stats.savings)}` },
    { label: '跨平台同款', value: groups.length, unit: '组', sub: groups.length ? `最大价差 ${money(maxSpread)}` : '暂无同款', cls: 'violet' },
    { label: '最高价值分', value: (best.value_score || 0).toFixed(0), unit: '/100', sub: shortTitle(best.title || '', 18), cls: 'amber' },
  ];
  $('#kpis').innerHTML = cards.map((card) => `
    <div class="kpi ${card.cls || ''}">
      <div class="k-label">${card.label}</div>
      <div class="k-value">${esc(card.value)}${card.unit ? `<small>${card.unit}</small>` : ''}</div>
      <div class="k-sub" title="${esc(card.sub)}">${esc(card.sub)}</div>
    </div>`).join('');
}

function renderSample(payload) {
  const rows = state.sampleView === 'raw' ? payload.samples.raw : payload.samples.cleaned;
  const badge = state.sampleView === 'raw'
    ? '<span class="raw-badge">RAW</span>'
    : '<span class="ok-badge">CLEAN</span>';
  $('#sampleTable').innerHTML = `
    <table class="compact-table">
      <thead><tr>
        <th style="width:74px">平台</th><th>名称</th><th style="width:96px;text-align:right">到手价</th>
        <th style="width:78px;text-align:right">销量</th><th style="width:72px;text-align:right">评分</th>
        <th style="width:58px;text-align:center">状态</th>
      </tr></thead>
      <tbody>${rows.map((row) => `
        <tr>
          <td><span class="plat-tag ${row.platform}"><i></i>${esc(row.platform_name)}</span></td>
          <td title="${esc(row.title)}" style="max-width:300px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${esc(row.title) || '<span style="color:var(--muted-dim)">（空标题）</span>'}</td>
          <td style="text-align:right" class="price-cell ${row.price === payload.stats.min_price ? 'low' : ''}">${money(row.price)}</td>
          <td style="text-align:right" class="num-cell">${compact(row.sales)}</td>
          <td style="text-align:right" class="num-cell">${row.shop_rating ? row.shop_rating.toFixed(2) : '—'}</td>
          <td style="text-align:center">${badge}</td>
        </tr>`).join('')}</tbody>
    </table>`;
}

function renderFunnel(payload) {
  const clean = payload.clean;
  const raw = clean.raw_count || 1;
  const valid = raw - clean.invalid_count;
  const steps = [
    { label: '原始抓取', value: clean.raw_count, width: 100 },
    { label: '有效性校验后', value: valid, width: Math.round((valid / raw) * 100) },
    { label: '去重 · 同款归组后', value: clean.unique_count, width: Math.round((clean.unique_count / raw) * 100) },
  ];
  $('#funnel').innerHTML = steps.map((step) => `
    <div class="funnel-row">
      <div class="f-top"><span>${step.label}</span><b>${step.value} 条</b></div>
      <div class="funnel-track"><div class="funnel-fill" style="width:${step.width}%"></div></div>
    </div>`).join('');
  requestAnimationFrame(() => $$('#funnel .funnel-fill').forEach((el, i) => {
    el.style.width = steps[i].width + '%';
  }));

  $('#cleanRate').textContent = `保留 ${Math.round((clean.unique_count / raw) * 100)}%`;
  const notes = [];
  clean.duplicates.slice(0, 2).forEach((dup) => {
    notes.push(`<div class="note-line"><span class="n-icon">DUP</span><span>去掉重复投放：<b>${esc(shortTitle(dup.title, 22))}</b>（${esc(dup.platform)} · ${money(dup.price)}）</span></div>`);
  });
  clean.invalid.slice(0, 2).forEach((bad) => {
    notes.push(`<div class="note-line"><span class="n-icon">DROP</span><span>剔除无效记录：<b>${esc(bad.reason)}</b>（${esc(bad.platform)} · ${bad.price ? money(bad.price) : '价格 0'}）</span></div>`);
  });
  notes.push(`<div class="note-line ok"><span class="n-icon">GROUP</span><span>识别出 <b>${clean.group_count}</b> 组品牌+型号一致的同款，价格保留全部平台报价用于比价。</span></div>`);
  $('#cleanNotes').innerHTML = notes.join('');
}

function renderInsights(payload) {
  $('#insights').innerHTML = payload.insights.map((text, idx) => `
    <div class="insight"><span class="i-no">${String(idx + 1).padStart(2, '0')}</span><span>${esc(text)}</span></div>
  `).join('');
}

function renderPlatformStrip(payload) {
  const rows = payload.platforms || [];
  if (!rows.length) { $('#platformStrip').innerHTML = ''; return; }
  const cheapest = rows.reduce((best, row) => (row.avg_price < best.avg_price ? row : best), rows[0]);
  $('#platformStrip').innerHTML = rows.map((row) => `
    <div class="platform-card">
      <div class="pc-top">
        <span class="plat-tag ${row.platform}"><i></i>${esc(row.platform_name)}</span>
        <span class="tag neutral">${row.count} 条</span>
      </div>
      <div class="pc-metrics"><span>最低 <b>${money(row.min_price)}</b></span><span>均价 <b>${money(row.avg_price)}</b></span></div>
      <div class="pc-metrics">
        <span>店铺均分 <b>${row.avg_rating ? row.avg_rating.toFixed(2) : '—'}</b></span>
        <span class="${row.platform === cheapest.platform ? 'pc-best' : ''}">${row.platform === cheapest.platform ? '平台均价最低' : `较最低 +${Math.round((row.avg_price / cheapest.avg_price - 1) * 100)}%`}</span>
      </div>
    </div>`).join('');
}

function renderTableLegend(payload) {
  const counts = {};
  payload.products.forEach((item) => { counts[item.platform] = (counts[item.platform] || 0) + 1; });
  $('#tableLegend').innerHTML = payload.meta.platforms.map((key) => {
    const name = { jd: '京东', tb: '淘宝', pdd: '拼多多' }[key] || key;
    const on = state.platformFilter.has(key);
    return `<span data-platform-filter="${key}" class="${on ? '' : 'off'}" style="color:${PLATFORM_COLOR[key]}">
      <i class="dot"></i>${name} ${counts[key] || 0}</span>`;
  }).join('') + `<span style="color:var(--muted-dim);cursor:default"><i style="background:var(--muted-dim)"></i>点击行叠加趋势</span>`;
}

function currentRows() {
  const payload = state.payload;
  if (!payload) return [];
  let rows = payload.products.filter((item) => state.platformFilter.has(item.platform));
  const getters = {
    price: (item) => item.price,
    sales: (item) => item.sales,
    rating: (item) => item.shop_rating,
    score: (item) => item.value_score,
  };
  const getter = getters[state.sort.key] || getters.price;
  rows.sort((a, b) => (state.sort.dir === 'asc' ? getter(a) - getter(b) : getter(b) - getter(a)));
  return rows;
}

function sparkline(history) {
  if (!history || history.length < 2) return '';
  const values = history.map((point) => point.price);
  const low = Math.min(...values);
  const high = Math.max(...values);
  const w = 92;
  const h = 26;
  const step = w / (values.length - 1);
  const points = values.map((value, idx) => {
    const y = high === low ? h / 2 : h - 3 - ((value - low) / (high - low)) * (h - 6);
    return `${(idx * step).toFixed(1)},${y.toFixed(1)}`;
  }).join(' ');
  const change = ((values[values.length - 1] / values[0] - 1) * 100);
  const color = change <= 0 ? '#5eead4' : '#fb7185';
  const sign = change <= 0 ? 'down' : 'up';
  return `<div class="spark-cell">
      <svg width="${w}" height="${h}" viewBox="0 0 ${w} ${h}">
        <polyline points="${points}" fill="none" stroke="${color}" stroke-width="1.4" stroke-linejoin="round" stroke-linecap="round" opacity="0.9"/>
      </svg>
      <div class="spark-sub ${sign}">30 天 ${change > 0 ? '+' : ''}${change.toFixed(1)}%</div>
    </div>`;
}

function tagClass(text) {
  if (text.includes('溢价') || text.includes('缺失')) return 'warn';
  if (text.includes('最低') || text.includes('价低')) return 'value';
  if (text.includes('性价比')) return 'rec';
  return 'neutral';
}

function renderTable(payload) {
  const rows = currentRows();
  const stats = payload.stats;
  const headers = [
    { key: 'rank', label: '#', cls: 'rank-cell' },
    { key: 'title', label: '商品' },
    { key: 'platform', label: '平台' },
    { key: 'price', label: '到手价', sortable: true },
    { key: 'sales', label: '销量', sortable: true },
    { key: 'rating', label: '店铺评分', sortable: true },
    { key: 'score', label: '价值分', sortable: true },
    { key: 'spark', label: '30 天走势' },
    { key: 'tags', label: '推荐标注' },
  ];
  const head = headers.map((col) => {
    const sorted = state.sort.key === col.key;
    const arrow = col.sortable ? `<span class="arrow">${sorted ? (state.sort.dir === 'asc' ? '▲' : '▼') : '↕'}</span>` : '';
    return `<th class="${col.sortable ? 'sortable' : ''} ${sorted ? 'sorted' : ''}" data-sort="${col.sortable ? col.key : ''}">${col.label}${arrow}</th>`;
  }).join('');

  const body = rows.map((item, index) => {
    const priceClass = item.price === stats.min_price ? 'low' : (item.price > stats.median_price * 1.25 ? 'high' : '');
    const barWidth = 100 - Math.round(((item.price - stats.min_price) / Math.max(stats.max_price - stats.min_price, 1)) * 88);
    const scoreClass = item.value_score >= 75 ? 'hi' : (item.value_score >= 55 ? 'mid' : 'lo');
    const tags = [];
    if (item.recommend) item.recommend.split(' / ').forEach((tag) => tags.push({ text: tag, cls: 'rec' }));
    item.badges.forEach((badge) => {
      if (tags.length < 3 && !item.recommend.includes(badge)) tags.push({ text: badge, cls: tagClass(badge) });
    });
    const active = state.selectedIds.has(item.item_id);
    return `<tr data-id="${esc(item.item_id)}" class="${active ? 'active' : ''}">
      <td class="rank-cell ${index < 3 && state.sort.key === 'price' ? 'top' : ''}">${index + 1}</td>
      <td class="title-cell">
        <span class="t-main"><a href="${esc(item.url)}" target="_blank" rel="noopener" title="${esc(item.title)}">${esc(item.title)}</a></span>
        <span class="t-shop">${esc(item.shop)}${item.group_id ? ` · 同款 ${esc(item.group_id)}` : ''}</span>
      </td>
      <td><span class="plat-tag ${item.platform}"><i></i>${esc(item.platform_name)}</span></td>
      <td>
        <div class="price-wrap">
          <span class="price-cell ${priceClass}">${money(item.price)}</span>
          <span class="price-bar"><span style="width:${barWidth}%"></span></span>
        </div>
      </td>
      <td class="num-cell">${compact(item.sales)}</td>
      <td class="num-cell">${item.shop_rating ? item.shop_rating.toFixed(2) : '—'}</td>
      <td><span class="score-cell ${scoreClass}">${item.value_score.toFixed(0)}</span></td>
      <td>${sparkline(item.history)}</td>
      <td>${tags.map((tag) => `<span class="tag ${tag.cls}">${esc(tag.text)}</span>`).join('')}</td>
    </tr>`;
  }).join('');

  $('#productTable').innerHTML = `<thead><tr>${head}</tr></thead><tbody>${body}</tbody>`;

  $$('#productTable thead th[data-sort]').forEach((th) => {
    if (!th.dataset.sort) return;
    th.addEventListener('click', () => {
      const key = th.dataset.sort;
      if (state.sort.key === key) state.sort.dir = state.sort.dir === 'asc' ? 'desc' : 'asc';
      else state.sort = { key, dir: key === 'price' ? 'asc' : 'desc' };
      renderTable(state.payload);
    });
  });
  $$('#productTable tbody tr').forEach((tr) => {
    tr.addEventListener('click', (e) => {
      if (e.target.closest('a')) return;
      const id = tr.dataset.id;
      if (state.selectedIds.has(id)) state.selectedIds.delete(id);
      else {
        if (state.selectedIds.size >= 5) { toast('最多同时对比 5 条商品曲线'); return; }
        state.selectedIds.add(id);
      }
      renderTable(state.payload);
      renderTrend(state.payload);
    });
  });
}

/* ---------------- 趋势图 ---------------- */
function seriesFor(payload) {
  const items = payload.products;
  const selected = [...state.selectedIds]
    .map((id) => items.find((item) => item.item_id === id))
    .filter(Boolean);
  const defs = [
    { key: 'median', label: '市场中位价', color: '#5eead4', width: 2.3, dash: '', values: payload.trend.median },
    { key: 'min', label: '市场最低价', color: '#a78bfa', width: 1.6, dash: '5 4', values: payload.trend.min },
    { key: 'max', label: '市场最高价', color: '#64748b', width: 1.2, dash: '3 4', values: payload.trend.max },
  ];
  const market = defs.filter((def) => state.trendVisible[def.key] !== false);
  const extra = selected.map((item, idx) => ({
    key: item.item_id,
    label: shortTitle(item.title.replace(/【[^】]*】/g, ''), 9),
    color: SERIES_COLORS[idx % SERIES_COLORS.length],
    width: 1.5,
    dash: '',
    values: item.history.map((point) => point.price),
    productId: item.item_id,
  }));
  return { market, extra, dates: payload.trend.dates };
}

function renderTrend(payload) {
  const { market, extra, dates } = seriesFor(payload);
  const all = [...market, ...extra];
  const container = $('#trendChart');
  const width = 760, height = 300;
  const pad = { l: 64, r: 18, t: 16, b: 32 };
  const plotW = width - pad.l - pad.r;
  const plotH = height - pad.t - pad.b;

  if (!dates.length) { container.innerHTML = '<div class="group-empty">暂无趋势数据</div>'; return; }

  const values = all.flatMap((serie) => serie.values).filter((v) => Number.isFinite(v));
  let low = Math.min(...values), high = Math.max(...values);
  const span = high - low || high * 0.1 || 1;
  low -= span * 0.08;
  high += span * 0.08;

  const x = (idx) => pad.l + (dates.length === 1 ? plotW / 2 : (idx / (dates.length - 1)) * plotW);
  const y = (value) => pad.t + (1 - (value - low) / (high - low)) * plotH;
  const path = (series) => series.map((value, idx) => `${idx === 0 ? 'M' : 'L'}${x(idx).toFixed(1)},${y(value).toFixed(1)}`).join(' ');

  // 让刻度落在整齐的数值上（200 / 400 / 600 …），避免出现 837 这类刻度
  const rawStep = (high - low) / 4;
  const magnitude = Math.pow(10, Math.floor(Math.log10(rawStep)));
  const normalized = rawStep / magnitude;
  const step = (normalized <= 1 ? 1 : normalized <= 2 ? 2 : normalized <= 2.5 ? 2.5 : normalized <= 5 ? 5 : 10) * magnitude;
  const gridLines = [];
  for (let value = Math.ceil(low / step) * step; value <= high; value += step) {
    const yPos = y(value);
    gridLines.push(`<line class="grid-line" x1="${pad.l}" y1="${yPos.toFixed(1)}" x2="${width - pad.r}" y2="${yPos.toFixed(1)}"/>
      <text class="axis-text" x="${pad.l - 9}" y="${(yPos + 3).toFixed(1)}" text-anchor="end">¥${Math.round(value).toLocaleString('zh-CN')}</text>`);
  }

  const xLabels = [0, Math.floor((dates.length - 1) / 2), dates.length - 1].map((idx) => `
    <text class="axis-text" x="${x(idx).toFixed(1)}" y="${height - 8}" text-anchor="${idx === 0 ? 'start' : idx === dates.length - 1 ? 'end' : 'middle'}">${dates[idx].slice(5)}</text>
  `).join('');

  const lines = all.map((serie) => `
    <path d="${path(serie.values)}" fill="none" stroke="${serie.color}" stroke-width="${serie.width}"
      ${serie.dash ? `stroke-dasharray="${serie.dash}"` : ''} stroke-linecap="round" stroke-linejoin="round"/>
  `).join('');

  const hoverDots = all.map((serie) => `<circle class="hover-dot" data-serie="${esc(serie.key)}" r="3.2" fill="${serie.color}" opacity="0"/>`).join('');

  container.innerHTML = `
    <svg viewBox="0 0 ${width} ${height}" id="trendSvg">
      ${gridLines.join('')}
      ${lines}
      <g id="hoverLayer" opacity="0">
        <line class="hover-line" id="hoverLine" x1="0" y1="${pad.t}" x2="0" y2="${pad.t + plotH}"/>
        ${hoverDots}
      </g>
      <line x1="${pad.l}" y1="${pad.t + plotH}" x2="${width - pad.r}" y2="${pad.t + plotH}" stroke="rgba(148,163,184,0.25)"/>
      ${xLabels}
      <rect id="trendHit" x="${pad.l}" y="${pad.t}" width="${plotW}" height="${plotH}" fill="transparent"/>
    </svg>`;

  const svg = $('#trendSvg', container);
  const hit = $('#trendHit', container);
  const layer = $('#hoverLayer', container);
  hit.addEventListener('mousemove', (event) => {
    const rect = svg.getBoundingClientRect();
    const relX = ((event.clientX - rect.left) / rect.width) * width;
    const idx = Math.max(0, Math.min(dates.length - 1, Math.round(((relX - pad.l) / plotW) * (dates.length - 1))));
    layer.setAttribute('opacity', '1');
    const line = $('#hoverLine', container);
    line.setAttribute('x1', x(idx));
    line.setAttribute('x2', x(idx));
    $$('.hover-dot', container).forEach((dot) => {
      const serie = all.find((item) => item.key === dot.dataset.serie);
      if (!serie || !Number.isFinite(serie.values[idx])) { dot.setAttribute('opacity', '0'); return; }
      dot.setAttribute('opacity', '1');
      dot.setAttribute('cx', x(idx));
      dot.setAttribute('cy', y(serie.values[idx]));
    });
    const rows = all.slice(0, 6).map((serie) => `
      <div class="tt-row"><span style="color:${serie.color}">${esc(shortTitle(serie.label, 18))}</span><b>${money(serie.values[idx])}</b></div>
    `).join('');
    tooltip(`<div class="tt-title">${dates[idx]}</div>${rows}`, event.clientX, event.clientY - 12);
  });
  hit.addEventListener('mouseleave', () => {
    layer.setAttribute('opacity', '0');
    hideTooltip();
  });

  // 图例
  const legendItems = [
    ...market.map((serie) => ({ key: serie.key, label: serie.label, color: serie.color })),
    ...extra.map((serie) => ({ key: serie.productId, label: serie.label, color: serie.color, product: true })),
  ];
  $('#trendLegend').innerHTML = legendItems.map((item) => `
    <span data-legend="${item.product ? 'product' : 'market'}" data-key="${esc(item.key)}" style="color:${item.color}">
      <i></i>${esc(item.label)}</span>
  `).join('');
  $$('#trendLegend span').forEach((el) => {
    el.addEventListener('click', () => {
      if (el.dataset.legend === 'market') {
        state.trendVisible[el.dataset.key] = state.trendVisible[el.dataset.key] === false;
      } else {
        state.selectedIds.delete(el.dataset.key);
        renderTable(state.payload);
      }
      renderTrend(state.payload);
    });
  });
}

/* ---------------- 象限散点图 ---------------- */
function renderScatter(payload) {
  const products = payload.products.filter((item) => state.platformFilter.has(item.platform));
  const container = $('#scatterChart');
  if (!products.length) { container.innerHTML = '<div class="group-empty">暂无数据</div>'; return; }

  const width = 560, height = 320;
  const pad = { l: 58, r: 16, t: 16, b: 34 };
  const plotW = width - pad.l - pad.r;
  const plotH = height - pad.t - pad.b;

  const priceLow = Math.min(...products.map((p) => p.price));
  const priceHigh = Math.max(...products.map((p) => p.price));
  const salesMax = Math.max(...products.map((p) => p.sales));
  const logMax = Math.log10(salesMax + 10);

  const x = (price) => pad.l + ((price - priceLow) / Math.max(priceHigh - priceLow, 1)) * plotW;
  const y = (sales) => pad.t + (1 - Math.log10(sales + 10) / logMax) * plotH;

  const sortedPrices = products.map((p) => p.price).sort((a, b) => a - b);
  const medianPrice = sortedPrices[Math.floor(sortedPrices.length / 2)];
  const medianSales = [...products].sort((a, b) => a.sales - b.sales)[Math.floor(products.length / 2)].sales;

  const tickValues = [10, 100, 1000, 10000, 100000].filter((value) => value <= salesMax * 1.6).slice(-4);
  let gridLines = '';
  tickValues.forEach((sales) => {
    const yPos = y(sales);
    gridLines += `<line class="grid-line" x1="${pad.l}" y1="${yPos.toFixed(1)}" x2="${width - pad.r}" y2="${yPos.toFixed(1)}"/>
      <text class="axis-text" x="${pad.l - 8}" y="${(yPos + 3).toFixed(1)}" text-anchor="end">${compact(Math.max(sales, 0))}</text>`;
  });

  const dots = products.map((item) => {
    const radius = 4.5 + item.value_score / 18;
    const active = state.selectedIds.has(item.item_id);
    return `<circle class="scatter-dot" data-id="${esc(item.item_id)}" cx="${x(item.price).toFixed(1)}" cy="${y(item.sales).toFixed(1)}"
      r="${radius.toFixed(1)}" fill="${PLATFORM_COLOR[item.platform]}" fill-opacity="${active ? 0.95 : 0.55}"
      stroke="${active ? '#e9eef7' : PLATFORM_COLOR[item.platform]}" stroke-width="${active ? 1.6 : 1}" cursor="pointer"/>`;
  }).join('');

  const quadX = x(medianPrice);
  const quadY = y(medianSales);

  container.innerHTML = `
    <svg viewBox="0 0 ${width} ${height}" id="scatterSvg">
      ${gridLines}
      <line class="quad-line" x1="${quadX.toFixed(1)}" y1="${pad.t}" x2="${quadX.toFixed(1)}" y2="${pad.t + plotH}"/>
      <line class="quad-line" x1="${pad.l}" y1="${quadY.toFixed(1)}" x2="${width - pad.r}" y2="${quadY.toFixed(1)}"/>
      ${dots}
      <text class="quad-label" x="${pad.l + 6}" y="${pad.t + 13}">低价 · 高销</text>
      <text class="quad-label" x="${width - pad.r - 6}" y="${pad.t + 13}" text-anchor="end">高价 · 高销</text>
      <text class="quad-label" x="${pad.l + 6}" y="${pad.t + plotH - 7}">低价 · 低销</text>
      <text class="quad-label" x="${width - pad.r - 6}" y="${pad.t + plotH - 7}" text-anchor="end">高价 · 低销</text>
      <line x1="${pad.l}" y1="${pad.t + plotH}" x2="${width - pad.r}" y2="${pad.t + plotH}" stroke="rgba(148,163,184,0.25)"/>
      <text class="axis-text" x="${pad.l}" y="${height - 10}">¥${Math.round(priceLow)}</text>
      <text class="axis-text" x="${width - pad.r}" y="${height - 10}" text-anchor="end">¥${Math.round(priceHigh)}</text>
    </svg>`;

  const svg = $('#scatterSvg', container);
  $$('.scatter-dot', container).forEach((dot) => {
    dot.addEventListener('mousemove', (event) => {
      const item = products.find((p) => p.item_id === dot.dataset.id);
      if (!item) return;
      tooltip(`<div class="tt-title">${esc(shortTitle(item.title, 26))}</div>
        <div class="tt-row"><span>平台 / 店铺</span><b>${esc(item.platform_name)} · ${esc(shortTitle(item.shop, 10))}</b></div>
        <div class="tt-row"><span>到手价</span><b>${money(item.price)}</b></div>
        <div class="tt-row"><span>销量</span><b>${compact(item.sales)}</b></div>
        <div class="tt-row"><span>店铺评分</span><b>${item.shop_rating ? item.shop_rating.toFixed(2) : '—'}</b></div>
        <div class="tt-row"><span>价值分</span><b>${item.value_score.toFixed(0)} / 100</b></div>`,
        event.clientX, event.clientY - 12);
    });
    dot.addEventListener('mouseleave', hideTooltip);
    dot.addEventListener('click', () => {
      const id = dot.dataset.id;
      if (state.selectedIds.has(id)) state.selectedIds.delete(id);
      else if (state.selectedIds.size < 5) state.selectedIds.add(id);
      else { toast('最多同时对比 5 条商品曲线'); return; }
      renderTable(state.payload);
      renderTrend(state.payload);
      renderScatter(state.payload);
    });
  });
  svg.addEventListener('mouseleave', hideTooltip);

  $('#scatterLegend').innerHTML = Object.entries(PLATFORM_COLOR).map(([key, color]) => `
    <span style="color:${color};cursor:default"><i class="dot"></i>${({ jd: '京东', tb: '淘宝', pdd: '拼多多' })[key]}</span>
  `).join('') + '<span style="color:var(--muted-dim);cursor:default">气泡越大价值分越高</span>';
}

/* ---------------- 同款比价 ---------------- */
function renderGroups(payload) {
  const groups = payload.groups;
  $('#groupCount').textContent = `${groups.length} 组`;
  if (!groups.length) {
    $('#groups').innerHTML = '<div class="group-empty">本次采集未识别到跨平台同款（需要同一型号在多个平台出现）。</div>';
    return;
  }
  $('#groups').innerHTML = groups.slice(0, 9).map((group) => `
    <div class="group-card">
      <div class="group-head">
        <h3>${esc(group.label)}</h3>
        <span class="spread">价差 ${money(group.spread)} · ${group.spread_pct}%</span>
      </div>
      ${group.members.map((member) => `
        <div class="group-member ${member.delta === 0 ? 'best' : ''}">
          <span class="plat-tag ${member.platform}"><i></i>${esc(member.platform_name)}</span>
          <span class="g-price">${money(member.price)}</span>
          <span class="g-delta">${member.delta === 0 ? '同款最低' : '+' + money(member.delta)}</span>
        </div>`).join('')}
    </div>`).join('');
}

document.addEventListener('DOMContentLoaded', init);
