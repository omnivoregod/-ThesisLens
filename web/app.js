const $ = (id) => document.getElementById(id);
const main = $('main');
const escape = (value) => String(value ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const xs = escape;
const statusNames = { support: '支持', oppose: '反对', unknown: '无法验证' };
const resultClass = { '支持': 'support', '反对': 'oppose', '证据不足': 'insufficient', '部分支持': 'partial' };
const stages = [['finance', '获取金融数据'], ['material', '解析原始材料'], ['analysis', '分析子问题'], ['evidence', '组织多源证据'], ['conclusion', '形成研究结论']];
const examples = [
  ['盈利质量', '贵州茅台2025年的盈利质量是否出现明显下降？这种变化是否意味着其主营业务经营能力正在恶化？'],
  ['现金流验证', '贵州茅台2025年经营现金流的下降是否与利润变化同向？'],
  ['基本面变化', '贵州茅台2025年的基本面是否明显走弱？'],
];
const state = { view: 'home', thesis: '', plan: null, result: null, file: null, demo: false, busy: false, connection: {}, history: [] };
let toastTimer;

async function request(url, options = {}) {
  const response = await fetch(url, options);
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    throw Error(typeof body.detail === 'string' ? body.detail : `服务返回 HTTP ${response.status}，请检查输入或稍后重试。`);
  }
  return response;
}
function message(value) {
  $('toast').textContent = value;
  $('toast').hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { $('toast').hidden = true; }, 3800);
}
function openView(view, crumb, content) {
  state.view = view;
  $('breadcrumb').textContent = crumb;
  $('nav-new').classList.toggle('nav-active', view !== 'history');
  $('nav-history').classList.toggle('nav-active', view === 'history');
  main.innerHTML = content;
  updateUploadAvailability();
  main.focus({ preventScroll: true });
  window.scrollTo(0, 0);
}
function updateUploadAvailability() {
  if (state.connection.uploads_enabled === false) {
    for (const button of main.querySelectorAll('button[data-action=attach],button[data-action=supplement]')) {
      button.disabled = true;
      button.title = 'PDF 上传仅限本机';
    }
    if ($('file-note')) $('file-note').innerHTML = fileMarkup($('subject') ? { subject: $('subject').value, year: $('year').value } : null);
  }
}
function showError(text) {
  const area = $('error-slot');
  if (!area) return message(text);
  area.innerHTML = `<p class="error" role="alert">${xs(text)}</p>`;
}
function attach() {
  if (state.connection.uploads_enabled === false) return message('公开演示使用官方年报，上传仅限本机。');
  $('file-input').click();
}
function fileMarkup(plan) {
  if (state.file) return `已选 ${xs(state.file.name)} <button type="button" class="table-link" data-action="remove-pdf">移除</button>`;
  const report = plan && (state.connection.materials || []).find((r) => r.period === Number(plan.year) && r.aliases.includes(plan.subject.trim().toUpperCase()));
  if (report) return `将自动关联 <a href="${xs(safeLink(report.url))}" target="_blank" rel="noopener noreferrer">${xs(report.file)}</a> · ${xs(report.provider)} · ${report.period} 财年`;
  if (state.connection.uploads_enabled === false) return '公开演示使用已登记的官方年报。';
  if (plan && ['connected', 'unverified', 'error'].includes(state.connection.ifind?.state)) return '验证时自动检索相关披露；也可补充官方 PDF。';
  return '可选 · 官方年报 PDF，最大 20 MB';
}
function fileChange(event) {
  const file = event.target.files[0];
  if (!file) return;
  if (file.size > 20 * 1024 * 1024 || !file.name.toLowerCase().endsWith('.pdf')) {
    showError('请选择不超过 20 MB 的 PDF 文件。');
    return;
  }
  state.file = file;
  state.demo = false;
  $('file-note').innerHTML = fileMarkup();
}
const fileInput = '<input id="file-input" type="file" accept="application/pdf,.pdf" hidden>';

function home() {
  openView('home', '新建研究', `
    <section class="hero"><div><span class="eyebrow">ThesisLens Research</span><h1>你想验证什么投资判断？</h1><p>把投资观点拆成可检验的问题，用公司数据与原始披露寻找正反证据。</p></div><div class="graphic" aria-hidden="true"></div></section>
    <form class="card compose" id="thesis-form">
      <label for="thesis">投资命题</label><textarea id="thesis" name="thesis" maxlength="600" required placeholder="例如：贵州茅台 2025 年的盈利质量是否走弱？">${xs(state.thesis)}</textarea>
      <div id="error-slot"></div>
      <div class="action-row"><div class="actions"><button class="button" type="button" data-action="attach">＋ 添加年报</button><span id="file-note" class="attachment-note">${fileMarkup()}</span></div><button type="submit" id="draft-button" class="button primary">开始研究</button></div>${fileInput}
    </form>
    <section class="samples"><h2>试试这些命题</h2><div class="sample-grid">${examples.map(([label, text], i) => `<button class="sample" data-action="sample" data-index="${i}"><strong>${xs(label)}</strong><small>${xs(text)}</small></button>`).join('')}</div></section>
    <section class="demo-strip"><div><strong>贵州茅台 · 年度盈利质量</strong><p>同时使用扶摇财务数据和上交所披露的 2025 年报。</p></div><button class="button" data-action="demo">载入案例和年报</button></section>
  `);
  $('thesis-form').addEventListener('submit', (e) => { e.preventDefault(); draft($('thesis').value); });
  $('file-input').addEventListener('change', fileChange);
}

async function draft(thesis) {
  if (state.busy) return;
  state.busy = true;
  const button = $('draft-button');
  if (button) { button.disabled = true; button.textContent = '正在理解命题'; }
  state.thesis = thesis.trim();
  try {
    const res = await request('/api/plan', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ thesis: state.thesis }) });
    state.plan = await res.json();
    state.plannedThesis = state.plan.thesis;
    state.questionSerial = 0;
    confirmPlan();
  } catch (error) { showError(error.message); }
  finally {
    state.busy = false;
    if (button) { button.disabled = false; button.textContent = '开始研究'; }
  }
}

const directions = { up: '较基期上升', down: '较基期下降', stable: '保持稳定', small: '非经常性贡献较小', review: '查看事实或直接证据' };
const choose = (values, selected) => Object.entries(values).map(([key, label]) => `<option value="${xs(key)}" ${selected === key ? 'selected' : ''}>${xs(label)}</option>`).join('');
function confirmPlan() {
  const p = state.plan;
  if (!p.claims?.length) p.claims = [{ id: 'A', title: p.thesis, kind: 'fact', criterion: '' }];
  for (const [i, q] of p.questions.entries()) { q.id ||= `Q${i + 1}`; q.claim_id ||= p.claims[0].id; }
  state.questionSerial = Math.max(state.questionSerial || 0, ...p.questions.map((q) => Number(q.id.slice(1))));
  const metrics = Object.fromEntries(Object.entries(state.connection.metrics || {}).map(([key, value]) => [key, value.label]));
  const claimOptions = Object.fromEntries(p.claims.map((c) => [c.id, `判断 ${c.id} · ${c.kind === 'cause' ? '原因归因' : '事实验证'}`]));
  openView('plan', '确认命题', `
    <div class="page-head"><span class="eyebrow">研究范围</span><h1>确认投资命题</h1><p class="muted">明确你的判断、比较基准和可改变结论的证据。</p></div>
    <form id="plan-form" class="stack">
      <section class="card stack">
        <div class="heading"><h2>命题与比较基准</h2><span class="small muted">${xs(p.model)}</span></div>
        <label>原始投资命题<textarea id="review-thesis" rows="2" maxlength="600" required>${xs(p.thesis)}</textarea></label>
        <div class="grid"><label>研究标的<input id="subject" maxlength="50" required value="${xs(p.subject)}" placeholder="公司简称或 A 股代码"></label><label>研究财年<input id="year" type="number" min="2006" max="2099" required value="${xs(p.year)}"></label><label>同公司基准财年<input id="base" type="number" min="2005" max="2099" required value="${xs(p.base)}"></label></div>
        ${p.notes?.length ? `<div class="callout">${p.notes.map(xs).join('<br>')}</div>` : ''}
        <div><button type="button" class="button" data-action="redraft">按修订命题重拟计划</button></div>
      </section>
      <section class="card stack"><h2>核心判断</h2>${p.claims.map((c) => `<article class="question" data-claim="${xs(c.id)}"><span class="tag priority">${xs(c.id)} · ${c.kind === 'cause' ? '原因归因' : '事实验证'}</span><label>要回答的问题<textarea name="claim-title" rows="2" required maxlength="600">${xs(c.title)}</textarea></label><label>判断依据<input name="claim-criterion" maxlength="250" value="${xs(c.criterion)}"></label></article>`).join('')}</section>
      <section class="card stack"><div class="heading"><h2>研究计划</h2><button type="button" class="button" data-action="add-question" ${p.questions.length >= 8 ? 'disabled' : ''}>＋ 添加子问题</button></div>
        ${p.questions.map((q, i) => `<article class="question" data-question="${i}"><div class="heading"><span class="tag priority">${xs(q.id)} · 判断 ${xs(q.claim_id)} · ${xs(q.importance)}</span><button type="button" class="button danger" data-action="remove-question" data-index="${i}" ${p.questions.filter((item) => item.claim_id === q.claim_id).length === 1 ? 'disabled' : ''}>删除</button></div>
          <label>研究问题<input name="title" required maxlength="250" value="${xs(q.title)}"></label>
          <details><summary>高级选项</summary><div class="grid"><label>所属判断<select name="claim_id">${choose(claimOptions, q.claim_id)}</select></label><label>证据指标<select name="metric">${choose(metrics, q.metric)}</select></label><label>验证方向<select name="direction">${choose(directions, q.direction)}</select></label><label>重要程度<select name="importance">${choose({ '关键': '关键', '重要': '重要', '辅助': '辅助' }, q.importance)}</select></label><label>判断幅度（可选）<input name="threshold" type="number" min="0" max="10000" step="any" value="${xs(q.threshold)}" placeholder="金额填 %，毛利率等填百分点"></label></div>
          <p class="muted">本次规划 ${xs(q.rule || '按所选指标和方向确定')} · ${xs(q.source || '查看所选指标')}</p><label>与命题的关系<input name="relation" maxlength="250" value="${xs(q.relation)}"></label><label>研究口径与待核实项<input name="criterion" maxlength="250" value="${xs(q.criterion)}"></label><label>所需材料<input name="evidence_needed" maxlength="250" value="${xs(q.evidence_needed)}"></label><label>可能的反向证据<input name="reverse" maxlength="250" value="${xs(q.reverse)}"></label></details></article>`).join('')}
      </section>
      <div class="card"><div class="actions"><button type="button" class="button" data-action="attach">添加或替换年报</button><span id="file-note" class="attachment-note">${fileMarkup(p)}</span></div>${fileInput}
        ${state.connection.model ? '<p class="small muted">已配置模型。验证时会向该服务发送命题、必要的财务比较数据和原文片段。</p>' : ''}
        <div id="error-slot"></div><div class="action-row"><button type="button" class="button" data-action="back-home">返回输入</button><button type="submit" class="button primary">开始验证</button></div>
      </div>
    </form>`);
  $('file-input').addEventListener('change', fileChange);
  for (const id of ['subject', 'year']) $(id).addEventListener('input', () => {
    $('file-note').innerHTML = fileMarkup({ subject: $('subject').value, year: $('year').value });
  });
  $('plan-form').addEventListener('submit', (e) => {
    e.preventDefault(); syncPlan();
    if (p.thesis !== state.plannedThesis) return showError('原始命题已修改，请先按修订命题重拟计划。');
    verify();
  });
}

function syncPlan() {
  if (!$('plan-form')) return;
  const p = state.plan;
  p.thesis = $('review-thesis').value.trim();
  for (const card of document.querySelectorAll('[data-claim]')) {
    const claim = p.claims.find((c) => c.id === card.dataset.claim);
    claim.title = card.querySelector('[name=claim-title]').value.trim();
    claim.criterion = card.querySelector('[name=claim-criterion]').value.trim();
  }
  p.structured = p.claims.map((c) => c.title).join('；').slice(0, 300);
  p.subject = $('subject').value.trim();
  p.year = Number($('year').value);
  p.base = Number($('base').value);
  p.questions = Array.from(document.querySelectorAll('[data-question]')).map((card, i) => {
    const choices = Object.fromEntries([...card.querySelectorAll('[name]')].map((el) => [el.name, el.value]));
    const old = p.questions[i];
    return { ...old, ...choices, threshold: choices.threshold === '' ? null : Number(choices.threshold) };
  });
  state.thesis = p.thesis;
}

function running() {
  openView('running', '正在验证', `<div class="page-head"><span class="eyebrow">执行记录</span><h1>验证投资命题</h1><p class="muted">${xs(state.plan.thesis)}</p></div>
    <section class="card"><h2>研究进度</h2><div id="stage-list" aria-live="polite">${stages.map(([id, title]) => `<div class="stage" id="stage-${id}"><i></i><span>${title}</span><small>等待</small></div>`).join('')}</div><p id="stage-message" class="small muted"></p><div id="stage-issues"></div><div id="error-slot"></div><div class="actions" id="run-actions"></div></section>`);
}
function stageEvent(event) {
  const pos = stages.findIndex(([id]) => id === event.stage);
  if (pos === -1) return;
  stages.forEach(([id], i) => {
    const row = $(`stage-${id}`);
    row.classList.toggle('done', i < pos);
    row.classList.toggle('running', i === pos);
    row.querySelector('i').textContent = i < pos ? '✓' : '';
    row.querySelector('small').textContent = i < pos ? '完成' : i === pos ? '进行中' : '等待';
  });
  $('stage-message').textContent = event.message;
  if (event.sources?.length) $('stage-issues').insertAdjacentHTML('beforeend', `<p class="small muted">数据来源 ${event.sources.map(xs).join(' · ')}</p>`);
  if (event.ifind_calls?.length) $('stage-issues').insertAdjacentHTML('beforeend', `<p class="small muted">iFinD MCP ${event.ifind_calls.map((c) => `${xs(c.tool)} · ${xs(c.status)}`).join('；')}</p>`);
  if (event.material) $('stage-issues').insertAdjacentHTML('beforeend', `<p class="callout">${event.material.automatic ? '已自动关联' : '已核对'} ${xs(event.material.file)} · ${xs(event.material.provider)} · ${xs(event.material.period)} 财年</p>`);
  for (const issue of event.issues || []) {
    $('stage-issues').insertAdjacentHTML('beforeend', `<p class="callout">${xs(issue)}</p>`);
  }
}

async function verify() {
  if (state.busy) return;
  state.busy = true;
  running();
  try {
    const body = new FormData();
    body.set('plan', JSON.stringify(state.plan));
    body.set('demo', String(state.demo));
    if (state.file) body.set('pdf', state.file, state.file.name);
    const res = await request('/api/research', { method: 'POST', body });
    const reader = res.body.getReader();
    const decoder = new TextDecoder();
    let remaining = '';
    let finalResult;
    function handle(line) {
      if (!line.trim()) return;
      const event = JSON.parse(line);
      if (event.error) throw Error(event.error);
      if (event.result) finalResult = event.result;
      else stageEvent(event);
    }
    while (true) {
      const { done, value } = await reader.read();
      remaining += decoder.decode(value, { stream: !done });
      const lines = remaining.split('\n');
      remaining = lines.pop();
      lines.forEach(handle);
      if (done) { handle(remaining); break; }
    }
    if (!finalResult) throw Error('连接已结束，未收到完整研究结果。');
    state.result = finalResult;
    resultView();
    refreshConnections();
  } catch (error) {
    showError(error.message);
    document.querySelectorAll('.stage.running').forEach((row) => { row.classList.remove('running'); row.querySelector('small').textContent = '中断'; });
    $('run-actions').innerHTML = '<button class="button" data-action="edit-result">返回修订</button><button class="button primary" data-action="rerun">重试</button>';
  } finally { state.busy = false; }
}

const tag = (status, label) => `<span class="tag ${xs(status)}">${xs(label || statusNames[status] || status)}</span>`;
const refs = (ids) => `<span class="refs">${ids.map((id) => `<button class="ref" data-action="evidence" data-id="${xs(id)}">${xs(id)}</button>`).join('')}</span>`;
function fmt(value, unit) {
  if (value === undefined || value === null) return '—';
  const number = Number(value);
  if (!Number.isFinite(number)) return '—';
  if (unit === 'CNY 元' && Math.abs(number) >= 1e8) return `${(number / 1e8).toLocaleString('zh-CN', { maximumFractionDigits: 2 })} 亿元`;
  if (unit === 'CNY 元' && Math.abs(number) >= 1e4) return `${(number / 1e4).toLocaleString('zh-CN', { maximumFractionDigits: 2 })} 万元`;
  return `${number.toLocaleString('zh-CN', { maximumFractionDigits: 3 })} ${unit === 'CNY 元' ? '元' : unit}`;
}
function safeLink(url) {
  try { const value = new URL(url); return value.protocol === 'https:' ? value.href : ''; } catch { return ''; }
}
function metricCard(e, p) {
  const current = Number(e.values[0]), previous = Number(e.values[1]);
  const low = Math.min(0, current, previous), high = Math.max(0, current, previous);
  const range = high - low || 1;
  function row(year, n, shade) {
    const offset = Math.round((Math.min(n, 0) - low) / range * 1000) / 10;
    const width = Math.round(Math.abs(n) / range * 1000) / 10;
    return `<div class="annual-row"><span>${year}</span><div class="annual-track" aria-hidden="true"><i class="${shade}" style="left:${offset}%;width:${width}%"></i></div><span class="num">${xs(fmt(n, e.unit))}</span></div>`;
  }
  const change = e.change != null && e.field !== '非经常性损益合计' ? `${Number(e.change) > 0 ? '+' : ''}${xs(e.change)} ${xs(e.change_unit)}` : '';
  return `<div class="fact metric-card"><div class="status-line"><strong>${xs(e.label)}</strong>${change ? `<span class="tag priority">${change}</span>` : ''}</div>${row(p.base, previous, 'earlier')}${row(p.year, current, 'later')}${refs([e.id])}</div>`;
}
const conditionTypes = ['补齐当前证据', '未来触发复核'];
const effects = { strengthen: '支持该判断', weaken: '削弱该判断', recheck: '触发复核' };
function conditionGroup(r, type, take) {
  const items = r.conditions.filter((c) => c.type === type);
  const card = (c) => {
    const branches = c.branches || [c];
    return `<div class="condition"><strong>${xs(c.metric)}</strong><p class="small muted">${c.claim_id ? `判断 ${xs(c.claim_id)} · ` : ''}${xs((c.question_ids || [c.question_id]).join('、'))}</p>
      ${c.watch ? `<p class="muted">关注 ${xs(c.watch)}</p>` : ''}${branches.map((point) => `<p>${point.effect ? `<b>${xs(effects[point.effect])}：</b>` : ''}${xs(point.condition)}</p><p class="muted">${xs(point.impact)}</p>`).join('')}${refs(c.ids)}</div>`;
  };
  const more = items.slice(take);
  return `<div class="section"><h3>${type === '补齐当前证据' ? '当前待补充的关键证据' : '未来需要跟踪的新信息'}</h3><div class="conditions">${items.slice(0, take).map(card).join('') || '<p class="small muted">暂无。</p>'}</div>${more.length ? `<details class="more"><summary>查看其余 ${more.length} 项</summary><div class="conditions">${more.map(card).join('')}</div></details>` : ''}</div>`;
}
function resultView() {
  const r = state.result;
  const p = r.plan;
  const unresolved = new Set(r.conflicts.filter((c) => !c.resolved && c.blocks_fact !== false).flatMap((c) => c.ids));
  const modelFacts = new Set(r.analysis?.facts || []);
  const questions = Object.fromEntries(r.questions.map((q) => [q.id, q]));
  const rank = (e) => (questions[e.question_id]?.importance !== '关键' ? 4 : 0) + (modelFacts.has(e.id) ? 0 : 2) + (e.kind === 'report' ? 0 : 1);
  const factual = r.evidence.filter((e) => e.values?.every((v) => Number.isFinite(Number(v))) && ['data', 'report'].includes(e.kind) && !unresolved.has(e.id))
    .sort((a, b) => rank(a) - rank(b))
    .filter((e, i, rows) => rows.findIndex((other) => other.label === e.label) === i);
  const points = (items) => (items || []).map((item) => `<div class="fact"><p>${xs(item.text)}</p>${refs(item.ids)}</div>`).join('');
  const highlights = (status) => points(r.analysis?.[status === 'unknown' ? 'uncertainties' : status]) || r.questions.filter((q) => q.status === status).slice(0, 3).map((q) => `<div class="fact"><strong>${xs(q.title)}</strong>${refs(q.evidence_ids)}</div>`).join('') || '<p class="small muted">当前未取得此类证据。</p>';
  const modeLabels = { model: '真实模型', hybrid: '模型与本地规则', rules: '本地规则' };
  const claims = r.claims || [];
  const attached = r.material || r.evidence.find((e) => e.kind === 'report' || e.kind === 'upload')?.source;
  const materialLink = safeLink(attached?.url);
  const gaps = r.conditions.filter((c) => c.type === conditionTypes[0]).length;
  const future = r.conditions.length - gaps;
  const gapLimit = Math.min(gaps, future ? 2 : 4);
  const futureLimit = Math.min(future, 4 - gapLimit);
  openView('result', '研究结论', `
    <section class="card result-head"><div class="status-line"><span class="eyebrow">综合研究判断</span>${tag(resultClass[r.summary.status], r.summary.status)}${r.model_mode ? tag('priority', modeLabels[r.model_mode]) : ''}</div>
      <h1>${xs(p.thesis)}</h1><p class="small muted">${xs(r.security.name)} · ${xs(r.security.thscode)} · ${p.year} 财年对比 ${p.base} 财年 · 执行于 ${xs(r.at.slice(0, 16).replace('T', ' '))}（UTC+8）</p>
      <p class="judgment">${xs(r.summary.text)}</p>
      ${r.model_mode ? `<p class="small muted">计划 ${xs(modeLabels[p.model_mode] || p.model)} · 综合结论 ${r.summary.origin === 'model' ? '模型生成，已校验证据引用' : '本地规则判定'}</p>` : ''}
      ${r.interpretation ? `<div class="callout">AI 研判 · ${xs(r.interpretation.text)}${refs(r.interpretation.ids)}</div>` : ''}
      <div class="toolbar"><div class="actions"><button class="button primary" data-action="save">保存研究</button><button class="button" data-action="edit-result">修订命题</button><button class="button" data-action="supplement">补充材料</button><button class="button" data-action="rerun">重新验证</button></div><span class="small muted">${xs(r.model)}</span></div>
      ${r.issues.length ? `<details class="more"><summary>数据与材料提示（${r.issues.length}）</summary>${r.issues.map((i) => `<p class="callout">${xs(i)}</p>`).join('')}</details>` : ''}
      ${r.ifind_calls?.length ? `<details class="more"><summary>iFinD MCP 查询记录</summary>${r.ifind_calls.map((c) => `<p class="small">${xs(c.tool)} · ${xs(c.status)}${c.count != null ? ` · ${xs(c.count)} 条匹配` : ''} · ${xs(c.at)}</p>`).join('')}</details>` : ''}
    </section>
    ${claims.length ? `<section class="card section"><h2>分命题判断</h2><div class="facts">${claims.map((c) => {
      const explanation = r.analysis?.claim_explanations?.[c.id];
      return `<article class="fact claim-result" data-claim-result="${xs(c.id)}"><div class="status-line">${tag('priority', `${c.id} · ${c.kind === 'cause' ? '原因归因' : '事实验证'}`)}${tag(resultClass[c.status], c.status)}</div><strong>${xs(c.title)}</strong><p>${xs(c.text)}</p>${explanation ? `<details class="more"><summary>模型研判</summary><p>${xs(explanation.text)}</p>${refs(explanation.ids)}</details>` : ''}${refs(c.ids.slice(0, 4))}</article>`;
    }).join('')}</div></section>` : ''}
    <section class="card section"><h2>关键指标 · 已确认事实</h2><div class="facts">${factual.slice(0, 4).map((e) => metricCard(e, p)).join('') || '<p class="muted">没有取得可确认的两期数值。</p>'}</div></section>
    <section class="card section"><h2>对投资逻辑的影响</h2><p>${xs(r.summary.impact)}</p>${refs(r.summary.ids.slice(0, 5))}<h3 class="section">关键反向证据</h3><div class="facts">${highlights('oppose')}</div></section>
    <section class="card section"><h2>关键不确定性</h2><div class="facts">${claims.length ? claims.filter((c) => c.status === '证据不足' || c.materiality_pending).map((c) => `<div class="fact"><strong>${xs(c.id)} · ${c.kind === 'cause' ? '归因证据' : '变化程度'}</strong><p>${xs(c.text)}</p>${refs(c.ids.slice(0, 3))}</div>`).join('') : highlights('unknown')}</div>
      ${r.conflicts.length ? `<details class="more"><summary>查看证据冲突与口径差异（${r.conflicts.length}）</summary><div class="facts">${r.conflicts.map((c) => `<div class="conflict"><h3>${xs(c.kind)}</h3><p>${xs(c.reason)}</p><p>${xs(c.model?.impact || c.impact)}</p>${refs(c.ids)}</div>`).join('')}</div></details>` : ''}</section>
    <section class="card section"><h2>什么会改变当前结论？</h2>${conditionGroup(r, conditionTypes[0], gapLimit)}${conditionGroup(r, conditionTypes[1], futureLimit)}</section>
    <section class="card section"><div class="card-head"><h2>完整证据矩阵</h2><select class="filter" id="evidence-filter" aria-label="按证据类型筛选"><option value="">全部证据类型</option><option value="data">客观金融数据</option><option value="report">官方披露事实</option><option value="upload">用户提供的原文</option>${r.evidence.some((e) => e.kind === 'ifind') ? '<option value="ifind">iFinD 补充证据</option>' : ''}<option value="analysis">分析与推断</option></select></div>
      <p class="small muted">每行方向对应计划中该子问题的核查标准。</p>
      <div id="matrix-content"></div>
      <h3 class="section">原始材料</h3>${attached ? `<p>${attached.automatic ? '自动关联 · ' : ''}${xs(attached.provider)} · ${xs(attached.period || p.year)} 财年 · ${materialLink ? `<a href="${xs(materialLink)}" target="_blank" rel="noopener noreferrer">${xs(attached.file)}</a>` : xs(attached.file)}</p>` : '<p class="muted">当前未取得匹配的原始材料。</p>'}
      ${r.analysis?.next?.length ? `<details class="more"><summary>补充研究建议</summary><div class="facts">${points(r.analysis.next)}</div></details>` : ''}
    </section>
  `);
  $('evidence-filter').addEventListener('change', (e) => matrix(e.target.value));
  matrix();
}

function matrix(filter = '') {
  const r = state.result;
  const groups = r.questions.map((q) => {
    const rows = r.evidence.filter((e) => e.question_id === q.id && (!filter || filter === e.kind));
    if (!rows.length) return '';
    return `<details class="result-sub" ${filter || q.importance === '关键' ? 'open' : ''} data-question-result="${xs(q.id)}"><summary><span class="tag priority">${xs(q.id)}${q.claim_id ? ` · 判断 ${xs(q.claim_id)}` : ''} · ${xs(q.importance)}</span> <strong>${xs(q.title)}</strong> ${tag(q.status)}</summary><p>${xs(q.rule)}</p>${q.model_finding ? `<div class="callout">模型研判 · ${xs(q.model_finding.text)}${refs(q.model_finding.ids)}</div>` : ''}<div class="matrix"><table><thead><tr><th>证据</th><th>类型</th><th>方向</th><th>${r.plan.base} 年</th><th>${r.plan.year} 年</th></tr></thead><tbody>${rows.map((e) => `<tr><td><button class="table-link" data-action="evidence" data-id="${xs(e.id)}">${xs(e.id)} · ${xs(e.label)}</button></td><td>${xs(e.type)}</td><td>${tag(e.status)}</td><td class="num">${xs(fmt(e.values?.[1], e.unit))}</td><td class="num">${xs(fmt(e.values?.[0], e.unit))}</td></tr>`).join('')}</tbody></table></div></details>`;
  }).join('');
  $('matrix-content').innerHTML = groups || '<p class="muted">此类型暂无证据。</p>';
}

function evidenceDetails(id) {
  const e = state.result.evidence.find((item) => item.id === id);
  if (!e) return;
  const attach = e.source;
  const link = safeLink(attach?.url);
  $('detail-title').textContent = `${e.id} · ${e.label}`;
  $('drawer-content').innerHTML = `<div class="status-line">${tag(e.status)} <span class="small muted">${xs(e.type)} · ${xs(e.question_id)}</span></div>
    <h3>证据如何影响命题</h3><p>${xs(e.explanation)}</p>${e.model_explanation ? `<p class="callout">AI 研判 · ${xs(e.model_explanation)}</p>` : ''}
    ${e.limitation ? `<h3>局限</h3><p>${xs(e.limitation)}</p>` : ''}
    ${e.field ? `<h3>字段与口径</h3><p><code>${xs(e.field)}</code> · ${xs(e.scope)} · ${xs(e.unit)}</p>` : ''}
    ${e.values ? `<h3>原始值与计算</h3><p class="num">${e.years.map((year, i) => `${xs(year)} 年 <code>${xs(e.values[i])}</code> ${xs(e.unit)}`).join('<br>')}</p><p>${xs(e.formula)}${e.change === null ? ' · 基数不足以计算比例' : ` · ${xs(e.change)} ${xs(e.change_unit)}`}</p>` : ''}
    ${e.inputs ? `<p class="small num">${Object.entries(e.inputs).map(([label, v]) => `${xs(label)} · ${v.map(xs).join(' / ')}`).join('<br>')}</p>` : ''}
    ${e.sources ? `<h3>数据来源</h3><p><a href="https://fuyao.aicubes.cn/docs/api-reference/${e.sources[0]?.endpoint.includes('/indicators') ? 'financial-indicators' : 'financials'}/" target="_blank" rel="noopener noreferrer">查看扶摇官方字段与接口说明</a></p>${e.sources.map((source, i) => `<p>${xs(e.years[i])} 财年 · ${xs(source.provider)}<br><code>${xs(source.endpoint)}</code><br><span class="small">request_id <code>${xs(source.request_id || '未返回')}</code><br>拉取时点 ${xs(source.at)}<br>披露日字段 ${xs(e.disclosures?.[i] || '未返回')}</span></p>`).join('')}` : ''}
    ${attach && e.kind === 'ifind' ? `<h3>检索证据来源</h3><p>${xs(attach.provider)} · <code>${xs(attach.tool)}</code> · ${xs(attach.coverage)}</p><p>${xs(attach.title)}${attach.period ? ` · ${xs(attach.period)} 财年` : ''}${attach.periods ? ` · ${xs(attach.periods.join(' / '))} 财年` : ''}${attach.publication_date ? ` · 发布 ${xs(attach.publication_date)}` : ''}</p><p class="small muted">查询时点 ${xs(attach.at)}。单位、口径和页码以已确认的披露为准。</p>${link ? `<a href="${xs(link)}" target="_blank" rel="noopener noreferrer">查看关联官方披露</a>` : ''}` : ''}
    ${attach && e.kind !== 'ifind' ? `<h3>原文来源</h3><p>${xs(attach.provider)} · ${xs(attach.file)} · PDF 第 ${xs(attach.page)} 页${attach.publication_date ? ` · 披露 ${xs(attach.publication_date)}` : ''}${link ? `<br><a href="${xs(link)}#page=${xs(attach.page)}" target="_blank" rel="noopener noreferrer">打开官方原文</a>` : ''}</p>` : ''}
    ${e.quote ? `<blockquote>${xs(e.quote)}</blockquote>` : ''}${e.calculation_quote ? `<p class="small muted">计算分母原文 · PDF 第 ${xs(e.calculation_page)} 页</p><blockquote>${xs(e.calculation_quote)}</blockquote>` : ''}`;
  if (!$('drawer').open) $('drawer').showModal();
}

async function refreshHistory() {
  try { state.history = await (await request('/api/history')).json(); } catch { return; }
  $('history-mini').innerHTML = state.history.slice(0, 5).map((i) => `<button class="history-button" data-action="load" data-id="${xs(i.id)}" title="${xs(i.title)}">${xs(i.title)}</button>`).join('') || '暂无已保存研究';
}
async function historyView() {
  if (state.busy) return;
  await refreshHistory();
  openView('history', '我的研究', `<div class="page-head"><span class="eyebrow">历史记录</span><h1>我的研究</h1><p class="muted">打开过去的命题、证据链与变化条件。</p></div><section class="card stack">${state.history.map((i) => `<button class="history-entry" data-action="load" data-id="${xs(i.id)}"><span><strong>${xs(i.title)}</strong><small>${xs(i.at.slice(0, 16).replace('T', ' '))}</small></span>${tag(resultClass[i.status], i.status)}</button>`).join('') || '<p class="muted">还没有保存的研究任务。</p><div><button class="button primary" data-action="new">新建研究</button></div>'}</section>`);
}

function editResult() {
  if (state.view === 'result') { state.plan = structuredClone(state.result.plan); state.plannedThesis = state.plan.thesis; }
  confirmPlan();
}

async function action(button) {
  if (state.busy) return;
  switch (button.dataset.action) {
    case 'sample': state.thesis = examples[Number(button.dataset.index)][1]; $('thesis').value = state.thesis; $('thesis').focus(); break;
    case 'demo': state.demo = true; state.file = null; $('file-note').innerHTML = fileMarkup(); await draft(state.connection.demo || examples[0][1]); break;
    case 'attach': attach(); break;
    case 'remove-pdf': state.file = null; state.demo = false; $('file-input').value = ''; $('file-note').innerHTML = fileMarkup($('subject') ? { subject: $('subject').value, year: $('year').value } : null); break;
    case 'redraft': syncPlan(); await draft(state.thesis); break;
    case 'add-question':
      syncPlan(); state.plan.questions.push({ id: `Q${++state.questionSerial}`, claim_id: state.plan.claims[0].id, title: '还有哪些证据可能改变判断？', metric: 'other', direction: 'review', importance: '重要' }); confirmPlan(); break;
    case 'remove-question': syncPlan(); state.plan.questions.splice(Number(button.dataset.index), 1); confirmPlan(); break;
    case 'back-home': syncPlan(); home(); break;
    case 'new': Object.assign(state, { thesis: '', plan: null, result: null, file: null, demo: false }); home(); break;
    case 'edit-result': editResult(); break;
    case 'supplement': editResult(); attach(); break;
    case 'evidence': evidenceDetails(button.dataset.id); break;
    case 'rerun': if (state.view === 'result') state.plan = structuredClone(state.result.plan); await verify(); break;
    case 'save':
      button.disabled = true;
      try { await request(`/api/history/${state.result.id}`, { method: 'POST' }); message('研究已保存'); button.textContent = '已保存'; await refreshHistory(); }
      catch (error) { message(error.message); } finally { button.disabled = false; }
      break;
    case 'load':
      try {
        state.result = await (await request(`/api/history/${button.dataset.id}`)).json();
        state.plan = structuredClone(state.result.plan);
        state.thesis = state.plan.thesis;
        state.file = null;
        state.demo = state.result.demo;
        resultView();
      } catch (error) { message(error.message); }
      break;
  }
}

document.addEventListener('click', (event) => {
  const button = event.target.closest('[data-action]');
  if (button) action(button);
});
$('nav-new').addEventListener('click', () => action({ dataset: { action: 'new' } }));
$('nav-history').addEventListener('click', historyView);
async function refreshConnections() {
  try {
    state.connection = await (await request('/api/status')).json();
    updateUploadAvailability();
    const lines = [['扶摇 REST', state.connection.fuyao ? '密钥已配置' : '缺少密钥', state.connection.fuyao], ['语言模型', state.connection.model ? '配置已就绪' : '本地规则', state.connection.model], ['iFinD MCP', state.connection.ifind?.label || '未配置', state.connection.ifind?.state === 'connected'], ['公告材料', '年报 PDF', true]];
    $('connections').innerHTML = lines.map(([label, value, configured]) => `<div class="connection"><span>${xs(label)}</span><span class="${configured ? 'configured' : ''}">${xs(value)}</span></div>`).join('');
  } catch { $('connections').textContent = '连接状态暂不可用'; }
}
home();
await refreshConnections();
refreshHistory();
