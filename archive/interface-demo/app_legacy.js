'use strict';
const $ = id => document.getElementById(id);
const escapeHTML = value => String(value ?? '').replace(/[&<>"']/g, ch => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[ch]));
const h = escapeHTML;
const json = value => h(JSON.stringify(value, null, 2));
const icons = {
  grid:'<rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/><rect x="3" y="14" width="7" height="7" rx="1.5"/><rect x="14" y="14" width="7" height="7" rx="1.5"/>',
  layers:'<path d="m12 3 10 5-10 5L2 8Z"/><path d="m2 12 10 5 10-5M2 16l10 5 10-5"/>',
  code:'<path d="m8 6-6 6 6 6m8-12 6 6-6 6m-3-15-2 18"/>',
  check:'<rect x="4" y="3" width="16" height="18" rx="3"/><path d="m8 12 3 3 5-6M9 3v3h6V3"/>',
  plan:'<rect x="3" y="5" width="18" height="16" rx="3"/><path d="M7 2v6m10-6v6M3 11h18m-13 5h3m3 0h3"/>',
  flow:'<rect x="8" y="2" width="8" height="5" rx="1"/><rect x="2" y="17" width="7" height="5" rx="1"/><rect x="15" y="17" width="7" height="5" rx="1"/><path d="M12 7v5m-7 5v-5h14v5"/>',
  report:'<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8Zm0 0v6h6M8 17v-3m4 3v-6m4 6v-4"/>',
  globe:'<circle cx="12" cy="12" r="9"/><ellipse cx="12" cy="12" rx="4" ry="9"/><path d="M3 12h18"/>',
  plus:'<path d="M12 5v14M5 12h14"/>', play:'<path d="m8 4 13 8-13 8Z"/>',
  refresh:'<path d="M20 7v5h-5M4 17v-5h5"/><path d="M6 7a7 7 0 0 1 12-2l2 3M4 16l2 3a7 7 0 0 0 12-2"/>',
  arrow:'<path d="M4 12h16m-6-6 6 6-6 6"/>',search:'<circle cx="10" cy="10" r="6"/><path d="m15 15 6 6"/>',
};
const icon = (name, size=18) => `<svg width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.65" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${icons[name] || icons.grid}</svg>`;
const pages = {overview:['总览','grid'],requirements:['需求中心','layers'],reviews:['用例审核','check'],functional:['功能用例','check'],cases:['接口用例','code'],'ui-cases':['页面自动化','globe'],systems:['系统与功能','layers'],endpoints:['接口资产','code'],plans:['测试计划','plan'],workflows:['业务自动化','flow'],reports:['执行报告','report'],environments:['环境配置','globe']};
const state = {db:null, route:'overview', q:'', system:'', type:'', environment:'env-demo', edit:null, openRun:null, busy:false, ui:null, uiStarting:false, watchlist:null, watchLoading:false};
const statusText = {passed:'通过',failed:'失败',error:'执行异常',running:'执行中',skipped:'已跳过',active:'已接入'};
const badge = (status, text) => `<span class="badge ${status === 'passed' || status === 'active' ? 'green' : status === 'failed' || status === 'error' ? 'red' : status === 'running' ? 'purple' : 'gray'}">${h(text || statusText[status] || status)}</span>`;
const priority = value => `<span class="badge ${value === 'P0' ? 'red' : value === 'P1' ? 'orange' : 'gray'}">${h(value || 'P1')}</span>`;
const entity = (collection, id) => state.db[collection].find(item => item.id === id);
const systemName = id => entity('systems',id)?.name || '未关联系统';
const envName = id => entity('environments',id)?.name || '未选择环境';
const timeText = value => value ? new Date(value).toLocaleString('zh-CN',{hour12:false}) : '—';
const duration = value => value >= 1000 ? (value/1000).toFixed(2)+' s' : Math.round(value || 0)+' ms';
const btn = (text, action, attrs='', style='primary', symbol='') => `<button type="button" class="button ${style}" data-action="${action}" ${attrs}>${symbol ? icon(symbol,15) : ''}${h(text)}</button>`;
const newButton = (type,text) => btn(text || '新增','new',`data-entity="${type}"`,'primary','plus');
const table = (heads,rows,empty='暂无数据，点击右上角按钮开始创建。') => `<div class="panel"><div class="table-scroll"><table><thead><tr>${heads.map(item=>`<th>${item}</th>`).join('')}</tr></thead><tbody>${rows.length ? rows.join('') : `<tr><td colspan="${heads.length}"><div class="empty-state"><span class="empty-icon">${icon('layers',28)}</span><h3>这里还没有记录</h3><p>${h(empty)}</p></div></td></tr>`}</tbody></table></div><div class="table-footer">共 ${rows.length} 条记录<span>本地数据 · 自动保存</span></div></div>`;
const heading = (title, subtitle,actions='') => `<div class="page-heading"><div><h1>${h(title)}</h1><p>${h(subtitle)}</p></div><div class="heading-actions">${actions}</div></div>`;
const options = (items, selected, label='name') => items.map(item=>`<option value="${h(item.id)}" ${item.id === selected ? 'selected' : ''}>${h(item[label])}</option>`).join('');
const filtered = items => items.filter(item=>(!state.system || item.system_id === state.system || item.id === state.system) && (!state.q || [item.name,item.description,item.path,item.module,item.code].some(v=>String(v || '').toLowerCase().includes(state.q.toLowerCase()))));
const filters = (extra='') => `<div class="filters"><div class="search-field">${icon('search',16)}<input id="search" aria-label="搜索当前列表" placeholder="搜索名称、模块或描述…" value="${h(state.q)}"></div><select id="system-filter" aria-label="按系统筛选"><option value="">全部系统</option>${options(state.db.systems,state.system)}</select>${extra}<span class="filter-count">按系统组织，按业务关联</span></div>`;
const environmentControl = () => `<label class="environment-control"><span class="environment-label">执行环境</span><select id="execution-environment" aria-label="执行环境">${options(state.db.environments,state.environment)}</select></label>`;

async function api(path,body,method){
  const response = await fetch(path,{method:method || (body ? 'POST':'GET'),headers:{'Content-Type':'application/json'},...(body ? {body:JSON.stringify(body)}:{})});
  const result = await response.json();
  if(!response.ok) throw new Error(result.error || result.message || '请求未完成');
  return result;
}
function toast(message,error=false){
  const node=document.createElement('div');node.className='toast'+(error?' error':'');node.textContent=message;$('toast-region').append(node);setTimeout(()=>node.remove(),5000);
}
async function load(silent=false){
  try{
    const previous=state.db;
    state.db=await api('/api/bootstrap');
    if(state.db.runs.some(run=>run.kind==='business' && run.status==='passed' && previous?.runs.find(old=>old.id===run.id)?.status!=='passed'))state.watchlist=null;
    $('connection-label').textContent='本地服务已连接';$('connection-dot').classList.remove('offline');$('service-banner').hidden=true;
    render();
    if(state.openRun && $('detail-dialog').open) showRun(entity('runs',state.openRun),true);
  }catch(error){
    $('connection-label').textContent='服务连接中断';$('connection-dot').classList.add('offline');
    $('service-banner').hidden=false;$('service-banner').className='notice warning';$('service-banner').textContent='无法连接本地服务。请启动 python server.py，然后点击右上角刷新。';
    if(!silent)toast(error.message,true);
  }
}
function navigate(route){
  if(!pages[route]) route='overview';
  state.route=route;state.q='';state.system='';state.type='';
  if(route==='workflows')state.watchlist=null;
  if(location.hash !== '#'+route) location.hash=route;
  render();$('sidebar').classList.remove('open');$('sidebar-scrim').hidden=true;
}
function render(){
  if(!state.db)return;
  $('navigation').innerHTML=Object.entries(pages).map(([key,[label,symbol]])=>`<a href="#${key}" class="nav-item ${state.route===key?'active':''}" ${state.route===key?'aria-current="page"':''}>${icon(symbol)}<span>${label}</span>${key==='reviews'?`<span class="nav-count">${state.db.functional_cases.filter(c=>c.review_status==='pending').length}</span>`:''}</a>`).join('');
  $('breadcrumb-current').textContent=pages[state.route][0];
  $('page-content').setAttribute('aria-busy','false');
  $('page-content').innerHTML=({overview:renderRequirementOverview,requirements:renderRequirements,reviews:renderReviews,functional:renderFunctional,'ui-cases':renderCases,systems:renderSystems,endpoints:renderEndpoints,cases:renderCases,plans:renderPlans,workflows:renderWorkflows,reports:renderReports,environments:renderEnvironments}[state.route])();
}
function stat(label,value,note,symbol,color='purple'){
  return `<div class="stat-card"><div class="stat-top"><span>${h(label)}</span><span class="stat-icon ${color}">${icon(symbol,19)}</span></div><div class="stat-value">${h(value)}</div><p class="stat-note">${h(note)}</p></div>`;
}
function renderOverview(){
  const d=state.db,runs=d.runs.filter(run=>run.status!=='running'),passed=runs.filter(run=>run.status==='passed').length;
  const covered=d.features.filter(feature=>d.cases.some(c=>c.feature_id===feature.id)).length;
  return heading('工作台总览','连接系统、功能与自动化，让每一次执行都有迹可循。',btn('体验业务流程','go','data-route="workflows"','secondary','flow')+btn('运行冒烟测试','run-plan','data-id="plan-smoke"','primary','play'))+
    `<section class="hero"><div><span class="eyebrow">多系统 · 自动化协作</span><h2>把系统功能，变成可执行的流程</h2><p>统一管理多系统资产，完成接口验证、页面测试与业务自动化。<br>从一条流程开始，让操作有记录，让结果可追溯。</p><div class="hero-tags"><span>◇ 多系统管理</span><span>◇ 真实执行</span><span>◇ 结果追溯</span></div></div><div class="hero-art" aria-hidden="true"><div class="art-window"><div class="art-dot"></div><div class="art-lines"><i></i><i></i><i></i></div><div class="art-success">✓</div></div></div></section>`+
    `<div class="stats-grid">${stat('接入系统',d.systems.length,'集中维护功能与接口','layers')}${stat('功能覆盖',covered+' / '+d.features.length,'已关联测试用例的功能点','check','blue')}${stat('测试用例',d.cases.length,`接口 ${d.cases.filter(c=>c.type==='api').length} · 页面 ${d.cases.filter(c=>c.type==='ui').length}`,'code','green')}${stat('业务流程',d.workflows.length,'按步骤完成真实业务操作','flow','orange')}</div>`+
    `<div class="dashboard-columns"><div class="stack"><section class="panel"><div class="panel-header"><h2>已接入系统</h2><button class="text-button" data-action="go" data-route="systems">管理系统 →</button></div><div class="panel-body">${d.systems.map((sys,i)=>`<div class="system-row"><span class="system-avatar ${i?'blue':'purple'}">${h(sys.name.slice(0,1))}</span><div class="system-row-main"><div class="system-row-title"><strong>${h(sys.name)}</strong>${badge('active')}</div><p>${h(sys.description)}</p><div class="asset-counts"><span>${d.features.filter(f=>f.system_id===sys.id).length} 功能点</span><span>${d.endpoints.filter(e=>e.system_id===sys.id).length} 接口</span><span>${d.cases.filter(c=>c.system_id===sys.id).length} 用例</span></div></div><button class="text-button" data-action="focus-system" data-id="${h(sys.id)}">查看 ${icon('arrow',14)}</button></div>`).join('')}</div></section>
    <section class="panel"><div class="panel-header"><h2>最近执行</h2><button class="text-button" data-action="go" data-route="reports">全部报告 →</button></div>${recentRuns(d.runs.slice().reverse().slice(0,4))}</section></div>
    <div class="stack"><section class="panel guide-panel"><div class="panel-header"><h2>三分钟体验</h2><span class="badge purple">演示指南</span></div><div class="panel-body">${[['01','整理系统功能','按系统维护功能点，关联验证用例。','systems'],['02','发起自动化执行','运行接口测试或真实页面交互。','cases'],['03','体验业务自动化','登录、查询设备并写入关注清单。','workflows'],['04','查看执行证据','检查请求响应、断言与历史快照。','reports']].map(([n,title,desc,route])=>`<button class="guide-step" data-action="go" data-route="${route}"><span class="step-number">${n}</span><span><strong>${title}</strong><small>${desc}</small></span>${icon('arrow',14)}</button>`).join('')}</div></section>
    <section class="panel"><div class="panel-header"><h2>执行概况</h2>${badge('active','实时统计')}</div><div class="panel-body"><div class="detail-stats"><div class="detail-stat"><strong>${runs.length}</strong><span>已完成执行</span></div><div class="detail-stat"><strong>${runs.length?Math.round(passed/runs.length*100)+'%':'—'}</strong><span>执行通过率</span></div></div><p class="muted small-text">数据来自实际执行记录。测试与业务执行可在报告中心分别筛选。</p></div></section></div></div>`;
}
function recentRuns(runs){
  if(!runs.length)return `<div class="empty-state"><span class="empty-icon">${icon('report',26)}</span><h3>等待第一次执行</h3><p>运行一个用例，开始积累真实的验证记录。</p>${btn('查看测试用例','go','data-route="cases"','ghost')}</div>`;
  return `<div class="panel-body">${runs.map(run=>`<div class="system-row"><span class="stat-icon ${run.status==='passed'?'green':'purple'}">${icon(run.kind==='business'?'flow':'report',18)}</span><div class="system-row-main"><strong>${h(run.name)}</strong><p>${timeText(run.created_at)} · ${duration(run.duration_ms)}</p></div>${badge(run.status)}<button class="text-button" data-action="run-detail" data-id="${h(run.id)}">查看</button></div>`).join('')}</div>`;
}
function renderSystems(){
  const systems=filtered(state.db.systems),features=filtered(state.db.features);
  return heading('系统与功能','以系统组织资产，以功能点关联测试范围。',newButton('features','新增功能点')+newButton('systems','接入系统'))+filters()+
    `<div class="cards-grid">${systems.map((sys,i)=>`<article class="asset-card"><div class="asset-card-top"><span class="system-avatar ${i?'blue':'purple'}">${h(sys.name.slice(0,1))}</span>${badge('active')}</div><h2>${h(sys.name)}</h2><p>${h(sys.description || '等待补充系统说明')}</p><div class="asset-card-meta"><span>负责人 ${h(sys.owner || '未设置')}</span><span class="mono">${h(sys.code || '—')}</span></div><div class="asset-card-footer"><span>${state.db.features.filter(f=>f.system_id===sys.id).length} 个功能点</span><button class="text-button" data-action="asset-detail" data-entity="systems" data-id="${h(sys.id)}">查看详情 →</button></div></article>`).join('')}</div>`+
    `<div class="section-title"><h2>功能目录</h2><span class="muted small-text">关联用例表示覆盖范围，执行报告反映验证结果。</span></div>`+
    table(['功能名称','所属系统','业务模块','优先级','关联用例','操作'],features.map(f=>`<tr><td><span class="cell-title">${h(f.name)}</span><span class="cell-subtitle">${h(f.description)}</span></td><td>${h(systemName(f.system_id))}</td><td>${h(f.module || '默认模块')}</td><td>${priority(f.priority)}</td><td>${state.db.cases.filter(c=>c.feature_id===f.id).length} 条</td><td><button class="text-button" data-action="asset-detail" data-entity="features" data-id="${h(f.id)}">查看详情</button></td></tr>`));
}
function renderEndpoints(){
  const rows=filtered(state.db.endpoints);
  return heading('接口资产','维护系统接口定义，将请求配置复用到测试步骤。',newButton('endpoints','新增接口'))+filters()+table(['接口名称','请求方法与路径','所属系统','操作'],rows.map(e=>`<tr><td><span class="cell-title">${h(e.name)}</span></td><td><span class="method ${h(e.method.toLowerCase())}">${h(e.method)}</span> <span class="mono">${h(e.path)}</span></td><td>${h(systemName(e.system_id))}</td><td><div class="row-actions"><button class="text-button" data-action="asset-detail" data-entity="endpoints" data-id="${h(e.id)}">详情</button><button class="text-button" data-action="case-from-endpoint" data-id="${h(e.id)}">创建用例</button></div></td></tr>`))+
    `<p class="notice">用例保存请求配置副本。接口资产更新后，既有用例不会自动变化。</p>`;
}
function renderCases(){
  const ui=state.route==='ui-cases';
  const rows=filtered(state.db.cases).filter(c=>c.type===(ui?'ui':'api'));
  return heading(ui?'页面自动化':'接口用例',ui?'维护页面执行脚本；业务功能用例在独立的功能库中管理。':'独立管理请求、断言和执行结果，可与已审核的功能用例建立多对多关联。',environmentControl()+newButton('cases',ui?'新增页面脚本':'新增接口用例'))+
    filters()+
    table(['用例名称','类型','所属系统 / 功能','优先级','步骤','操作'],rows.map(c=>`<tr><td><span class="cell-title">${h(c.name)}</span><span class="cell-subtitle">${h(c.description)}</span></td><td><span class="badge ${c.type==='api'?'blue':'purple'}">${c.type==='api'?'接口测试':'页面测试'}</span></td><td>${h(systemName(c.system_id))}<span class="cell-subtitle">${h(entity('features',c.feature_id)?.name || '未关联功能点')}</span></td><td>${priority(c.priority)}</td><td>${c.steps.length} 步</td><td><div class="row-actions"><button class="text-button" data-action="asset-detail" data-entity="cases" data-id="${h(c.id)}">详情</button>${btn('运行','run-case',`data-id="${h(c.id)}"`,'ghost small','play')}</div></td></tr>`))+
    `<p class="notice">${ui?'预置页面用例会真实操作内置演示网页。其他 Web 系统的页面执行需后续接入浏览器执行器。':'关联功能用例可在接口详情中反向查看；接口执行结果独立于功能用例的审核结论。'}</p>`;
}
function renderPlans(){
  return heading('测试计划','组合接口用例，按执行环境完成一轮回归验证。',newButton('plans','新增计划'))+filters()+
    `<div class="cards-grid">${state.db.plans.filter(p=>(!state.q || p.name.includes(state.q)) && (!state.system || entity('environments',p.environment_id)?.system_id===state.system)).map(plan=>{const run=entity('runs',plan.last_run_id);return `<article class="asset-card"><div class="asset-card-top"><span class="stat-icon purple">${icon('plan',22)}</span>${run?badge(run.status):badge('skipped','尚未执行')}</div><h2>${h(plan.name)}</h2><p>${h(plan.description || '按计划组织接口回归用例')}</p><div class="asset-card-meta"><span>${plan.case_ids.length} 条用例</span><span>${h(envName(plan.environment_id))}</span></div><div class="asset-card-footer"><button class="text-button" data-action="asset-detail" data-entity="plans" data-id="${h(plan.id)}">查看用例</button>${btn('执行计划','run-plan',`data-id="${h(plan.id)}"`,'ghost small','play')}</div></article>`;}).join('')}</div><p class="notice">Demo 的批量计划支持同一系统的接口用例，页面用例请在测试用例中单独运行。</p>`;
}
function renderWorkflows(){
  if(state.watchlist===null)loadWatchlist();
  return heading('业务自动化','将重复操作串成流程，执行后核对实际业务结果。',newButton('workflows','新建业务流程'))+
    `<section class="hero business-hero"><div><span class="eyebrow">业务流程 · 自动执行</span><h2>让重复的业务操作，自动完成</h2><p>按步骤登录、查询与提交，变量连接上下文。<br>本地演示流程会实际写入设备关注清单。</p><div class="hero-tags"><span>◇ 顺序编排</span><span>◇ 步骤传参</span><span>◇ 操作追溯</span></div></div><span class="stat-icon purple" style="width:74px;height:74px">${icon('flow',40)}</span></section>`+
    filters()+`<div class="cards-grid">${filtered(state.db.workflows).map(flow=>`<article class="asset-card workflow-card"><div class="asset-card-top"><span class="badge purple">业务流程</span><span class="muted small-text">${flow.steps.length} 个步骤</span></div><h2>${h(flow.name)}</h2><p>${h(flow.description)}</p><div class="flow-steps">${flow.steps.map((step,i)=>`${i?'<span class="flow-arrow">→</span>':''}<span class="flow-node"><small>${String(i+1).padStart(2,'0')}</small>${h(step.name || '请求步骤')}</span>`).join('')}</div><div class="asset-card-meta"><span>${h(systemName(flow.system_id))}</span><span>${h(envName(flow.environment_id))}</span></div><div class="asset-card-footer"><button class="text-button" data-action="asset-detail" data-entity="workflows" data-id="${h(flow.id)}">流程详情</button>${btn('执行业务流程','run-workflow',`data-id="${h(flow.id)}"`,'primary small','play')}</div></article>`).join('')}</div>`+
    `<section class="panel" style="margin-top:22px"><div class="panel-header"><div><h2>演示业务结果 · 设备关注清单</h2><p class="muted small-text">来自本地业务数据，执行流程后更新。重复关注同一设备不会增加记录。</p></div>${btn('刷新清单','refresh-watch','','secondary small','refresh')}</div><div class="panel-body">${state.watchlist ? state.watchlist.length ? state.watchlist.map(item=>`<div class="system-row"><span class="stat-icon green">${icon('check',18)}</span><div class="system-row-main"><strong>${h(item.name)}</strong><p>${h(item.id)} · ${timeText(item.created_at)}</p></div>${badge('passed','已关注')}</div>`).join('') : '<div class="empty-state"><h3>关注清单为空</h3><p>执行上方业务流程，将查询到的第一台设备加入关注。</p></div>' : '<p class="muted">正在读取关注清单…</p>'}</div></section>`;
}
async function loadWatchlist(){
  if(state.watchLoading)return;state.watchLoading=true;
  try{const response=await fetch('/mock/watchlist',{headers:{Authorization:'Bearer demo-token'}});if(!response.ok)throw new Error('关注清单读取失败');const result=await response.json();state.watchlist=result.data.items;if(state.route==='workflows')render();}catch(error){state.watchlist=[];toast(error.message,true);}finally{state.watchLoading=false;}
}
function renderReports(){
  const rows=state.db.runs.slice().reverse().filter(run=>(!state.q || run.name.includes(state.q)) && (!state.system || entity('environments',run.environment_id)?.system_id===state.system) && (!state.type || run.kind===state.type));
  return heading('执行报告','查看测试验证与业务执行的结果，追溯当时的请求、断言与配置。',btn('刷新报告','refresh','','secondary','refresh'))+
    filters(`<select id="type-filter" aria-label="执行类型"><option value="">全部执行</option><option value="test" ${state.type==='test'?'selected':''}>测试执行</option><option value="business" ${state.type==='business'?'selected':''}>业务执行</option></select>`)+
    table(['执行名称','执行类型','执行状态','通过 / 总数','耗时','执行时间','操作'],rows.map(run=>`<tr><td><span class="cell-title">${h(run.name)}</span><span class="cell-subtitle">${h(run.environment_name || envName(run.environment_id))}</span></td><td><span class="badge ${run.kind==='business'?'purple':'blue'}">${run.kind==='business'?'业务执行':'测试执行'}</span></td><td>${badge(run.status)}</td><td><strong>${run.passed}</strong> / ${run.total}</td><td class="duration">${duration(run.duration_ms)}</td><td class="muted small-text">${timeText(run.created_at)}</td><td><button class="text-button" data-action="run-detail" data-id="${h(run.id)}">查看报告 →</button></td></tr>`),'执行一条测试用例或业务流程，报告会自动保存在这里。');
}
function renderEnvironments(){
  return heading('环境配置','为不同系统维护服务地址与执行变量。',newButton('environments','新增环境'))+filters()+
    `<div class="cards-grid">${filtered(state.db.environments).map(env=>`<article class="asset-card"><div class="asset-card-top"><span class="stat-icon green">${icon('globe',21)}</span><span class="badge gray">${h(systemName(env.system_id))}</span></div><h2>${h(env.name)}</h2><p class="environment-url mono">${h(env.base_url)}</p><div class="asset-card-meta"><span>${Object.keys(env.variables || {}).length} 个变量</span><span>请求超时 8 秒</span></div><div class="asset-card-footer"><span class="muted small-text">本地配置</span><button class="text-button" data-action="asset-detail" data-entity="environments" data-id="${h(env.id)}">查看配置 →</button></div></article>`).join('')}</div><p class="notice">Demo 仅使用演示凭据。真实系统的密钥存储、权限控制与网络接入将在后续阶段建设。</p>`;
}
function openDetail(title,content,eyebrow='资产详情'){
  $('detail-title').textContent=title;$('detail-eyebrow').textContent=eyebrow;$('detail-body').innerHTML=content;
  if(!$('detail-dialog').open)$('detail-dialog').showModal();
}
function showAsset(collection,id){
  const item=entity(collection,id);if(!item)return;
  state.openRun=null;
  const extra=collection==='features'?`<h3>关联测试用例</h3>${state.db.cases.filter(c=>c.feature_id===id).map(c=>`<p>${h(c.name)} · ${c.type==='api'?'接口':'页面'}</p>`).join('') || '<p class="muted">尚未关联用例</p>'}`:collection==='plans'?`<h3>计划用例</h3>${item.case_ids.map(caseId=>`<p>${h(entity('cases',caseId)?.name || caseId)}</p>`).join('')}`:'';
  const display=structuredClone(item);
  if(collection==='environments')display.variables=Object.fromEntries(Object.entries(display.variables || {}).map(([key,value])=>[key,/password|secret|token|key/i.test(key)?'••••••':value]));
  openDetail(item.name,`<p class="detail-description">${h(item.description || '')}</p>${extra}${collection==='cases' && item.type==='api'?interfaceFunctionalLinks(id):''}<details open class="step-detail"><summary>资产配置</summary><div class="step-detail-body"><pre class="code-block">${json(display)}</pre></div></details>${collection==='endpoints'?btn('用此接口创建用例','case-from-endpoint',`data-id="${h(id)}"`,'primary','plus'):''}`);
}
function showRun(run,refresh=false){
  if(!run)return;state.openRun=run.id;
  const summary=`<div class="detail-meta">${badge(run.status)}<span>${run.kind==='business'?'业务执行':'测试执行'}</span><span>${h(run.environment_name)}</span><span>${timeText(run.created_at)}</span></div><div class="detail-stats">${[['总数',run.total],['通过',run.passed],['未通过',run.failed],['耗时',duration(run.duration_ms)]].map(([label,value])=>`<div class="detail-stat"><strong>${h(value)}</strong><span>${label}</span></div>`).join('')}</div>`;
  const results=run.results.map(result=>`<section class="result-case"><div class="result-case-heading"><h3>${h(result.name)}</h3>${badge(result.status)}<span class="muted small-text">${duration(result.duration_ms)}</span></div>${result.error?`<p class="error-text">${h(result.error)}</p>`:''}<div class="result-steps">${result.steps.map((step,i)=>`<details class="step-detail" ${step.status!=='passed'?'open':''}><summary><span class="step-number">${i+1}</span><strong>${h(step.name)}</strong>${badge(step.status)}<span class="duration">${duration(step.duration_ms)}</span></summary><div class="step-detail-body">${step.error?`<p class="error-text">${h(step.error)}</p>`:''}${step.request?`<div class="request-response"><div><h3>实际请求</h3><pre class="code-block">${json(step.request)}</pre></div><div><h3>实际响应</h3><pre class="code-block">${json(step.response)}</pre></div></div>`:''}${step.actual!==undefined?`<p><strong>预期：</strong>${h(step.expected)}</p><p><strong>实际：</strong>${h(step.actual)}</p>`:''}${step.assertions?.length?`<h3 class="assertions-title">断言检查</h3><div class="table-scroll"><table class="assertion-table"><thead><tr><th>类型 / 字段</th><th>预期</th><th>实际</th><th>结果</th></tr></thead><tbody>${step.assertions.map(a=>`<tr><td>${h(a.type)} ${h(a.path || '')}</td><td class="mono">${json(a.expected)}</td><td class="mono">${json(a.actual)}</td><td>${badge(a.status)}${a.error?`<p class="error-text">${h(a.error)}</p>`:''}</td></tr>`).join('')}</tbody></table></div>`:''}${step.extracted&&Object.keys(step.extracted).length?`<div class="extracted">已提取变量：${Object.keys(step.extracted).map(h).join('、')}</div>`:''}</div></details>`).join('')}</div></section>`).join('');
  const content=summary+(run.error?`<p class="notice warning">${h(run.error)}</p>`:'')+(run.status==='running'?'<p class="notice"><span class="spinner"></span> 正在执行，结果将自动更新…</p>':'')+results+`<details class="step-detail"><summary>执行时的配置快照</summary><div class="step-detail-body"><pre class="code-block">${json({cases:run.case_snapshots,environment:run.environment_snapshot})}</pre></div></details>`;
  if(refresh){$('detail-body').innerHTML=content;return;}
  openDetail(run.name,content,'执行报告 · '+run.id);
}
function environmentFor(systemId){
  const selected=entity('environments',state.environment);
  const env=selected?.system_id===systemId?selected:state.db.environments.find(item=>item.system_id===systemId);
  if(!env)throw new Error('该系统还没有执行环境，请先新增环境');return env.id;
}
async function execute(action,id){
  if(action==='run-case' && entity('cases',id)?.type==='ui'){await runUI(id);return;}
  if(state.busy)return;
  state.busy=true;
  try{
    const body=action==='run-plan'?{plan_id:id}:action==='run-workflow'?{workflow_id:id}:{case_ids:[id],environment_id:environmentFor(entity('cases',id).system_id)};
    const run=await api('/api/runs',body);state.db.runs.push(run);navigate('reports');showRun(run);toast(action==='run-workflow'?'业务流程已开始执行':'测试任务已开始执行');await load(true);
  }catch(error){toast(error.message,true);}finally{state.busy=false;}
}

const sampleSteps = () => structuredClone(state.db.cases.find(c=>c.id==='case-login-query').steps);
function formField(name,label,value='',type='text',config={}){
  const id='field-'+name,required=config.required!==false;
  const start=`<div class="form-field ${config.full?'full':''}"><label for="${id}">${h(label)}${required?'<span class="required"> *</span>':''}</label>`;
  let input;
  if(type==='select')input=`<select id="${id}" name="${name}" ${required?'required':''}>${config.options.map(([key,text])=>`<option value="${h(key)}" ${key===value?'selected':''}>${h(text)}</option>`).join('')}</select>`;
  else if(type==='textarea' || type==='json')input=`<textarea id="${id}" name="${name}" ${required?'required':''} rows="${type==='json'?'9':'3'}" class="${type==='json'?'json-input':''}">${h(type==='json'?JSON.stringify(value,null,2):value)}</textarea>`;
  else input=`<input id="${id}" name="${name}" type="${type}" value="${h(value)}" ${required?'required':''} ${config.placeholder?`placeholder="${h(config.placeholder)}"`:''}>`;
  return start+input+(config.hint?`<small class="muted">${h(config.hint)}</small>`:'')+'</div>';
}
function openEditor(collection,defaults={}){
  $('detail-dialog').close();state.openRun=null;
  state.edit={collection,defaults};$('editor-error').hidden=true;
  $('editor-title').textContent={systems:'接入新系统',features:'新增功能点',endpoints:'新增接口',cases:'新增测试用例',plans:'新增测试计划',environments:'新增环境',workflows:'新建业务流程'}[collection];
  if(collection==='cases')$('editor-title').textContent=state.route==='ui-cases'?'新增页面脚本':'新增接口用例';
  const sys=defaults.system_id || state.system || state.db.systems[0]?.id;
  const systemField=()=>formField('system_id','所属系统',sys,'select',{options:state.db.systems.map(s=>[s.id,s.name])});
  const envs=state.db.environments.filter(e=>e.system_id===sys);
  const envField=()=>formField('environment_id','执行环境',defaults.environment_id || envs[0]?.id,'select',{options:envs.map(e=>[e.id,e.name])});
  const nameField=formField('name','名称',defaults.name || '');
  const descriptionField=formField('description','说明',defaults.description || '','textarea',{required:false,full:true});
  const priorityField=()=>formField('priority','优先级','P1','select',{options:['P0','P1','P2'].map(p=>[p,p])});
  let fields=nameField;
  if(collection==='systems')fields+=formField('code','系统编码','','text',{required:false,placeholder:'例如 LOCATION'})+formField('owner','负责人','','text',{required:false})+descriptionField;
  if(collection==='features')fields+=systemField()+formField('module','业务模块','','text',{placeholder:'例如 设备管理'})+priorityField()+descriptionField;
  if(collection==='endpoints')fields+=systemField()+formField('method','请求方法','GET','select',{options:['GET','POST','PUT','PATCH','DELETE'].map(m=>[m,m])})+formField('path','接口路径','/mock/health','text',{hint:'以 / 开头，拼接环境的服务地址。'})+formField('headers','请求头',{},'json',{full:true})+formField('body','请求体',{},'json',{full:true});
  if(collection==='environments')fields+=systemField()+formField('base_url','服务地址','http://127.0.0.1:8765','url',{full:true})+formField('variables','环境变量',{},'json',{full:true,hint:'步骤中使用 ${变量名} 引用。Demo 配置保存在本地数据库。'});
  if(collection==='cases')fields+=systemField()+formField('feature_id','关联功能点',defaults.feature_id || '','select',{required:false,options:[['','暂不关联'],...state.db.features.filter(f=>f.system_id===sys).map(f=>[f.id,f.name])]})+formField('type','用例类型',state.route==='ui-cases'?'ui':'api','select',{options:state.route==='ui-cases'?[['ui','页面脚本（预留配置）']]:[['api','接口测试']],hint:'页面执行目前支持预置流程。'})+priorityField()+descriptionField+formField('steps','步骤与断言（JSON 数组）',defaults.steps || sampleSteps(),'json',{full:true,hint:'支持 status、json、contains 断言；extract 将响应字段提取为后续变量。'});
  if(collection==='plans')fields+=formField('environment_id','执行环境',state.db.environments[0]?.id,'select',{options:state.db.environments.map(e=>[e.id,`${systemName(e.system_id)} · ${e.name}`])})+descriptionField+'<div class="form-field full"><span class="field-label">选择接口用例 *</span><div id="plan-case-list" class="checklist"></div><small class="muted">仅列出当前环境所属系统的接口用例。</small></div>';
  if(collection==='workflows')fields+=systemField()+envField()+descriptionField+formField('steps','业务步骤（JSON 数组）',structuredClone(state.db.workflows[0].steps),'json',{full:true,hint:'顺序执行真实请求；可使用变量提取连接前后步骤。'});
  $('editor-body').innerHTML=`<div class="form-grid">${fields}</div>`;
  if(collection==='plans')updatePlanCases();
  $('editor-dialog').showModal();
}
function updatePlanCases(){
  const env=entity('environments',$('field-environment_id').value);
  const cases=state.db.cases.filter(c=>c.system_id===env?.system_id && c.type==='api');
  $('plan-case-list').innerHTML=cases.length?cases.map(c=>`<label class="checkbox"><input type="checkbox" name="case_ids" value="${h(c.id)}"><span>${h(c.name)} ${priority(c.priority)}</span></label>`).join(''):'<p class="checklist-empty">该环境所属系统暂无接口用例，请先创建用例。</p>';
}
async function saveForm(event){
  event.preventDefault();$('save-button').disabled=true;$('editor-error').hidden=true;
  try{
    const form=new FormData(event.target),data=Object.fromEntries(form.entries()),collection=state.edit.collection;
    for(const key of ['headers','body','variables','steps'])if(form.has(key)){try{data[key]=JSON.parse(form.get(key));}catch(error){throw new Error(`${{headers:'请求头',body:'请求体',variables:'环境变量',steps:'步骤'}[key]}不是合法的 JSON，请检查括号与逗号。`);}}
    if(collection==='plans')data.case_ids=form.getAll('case_ids');
    if(collection==='systems')data.status='active';
    const saved=await api('/api/'+collection,data);$('editor-dialog').close();await load(true);toast('已保存：'+saved.name);
  }catch(error){$('editor-error').textContent=error.message;$('editor-error').hidden=false;}finally{$('save-button').disabled=false;}
}

const pause=ms=>new Promise(resolve=>setTimeout(resolve,ms));
async function waitUntil(predicate,message){
  const deadline=Date.now()+8000;
  while(Date.now()<deadline){if(predicate())return;await pause(80);}throw new Error(message);
}
function renderUISteps(){
  const run=state.ui;if(!run)return;
  $('ui-step-list').innerHTML=run.steps.map((step,i)=>`<li class="${h(step.status)}"><span class="step-number">${i+1}</span><div><strong>${h(step.name)}</strong><small>${h(step.actual || ({running:'正在操作页面…',pending:'等待执行',passed:'校验通过',failed:'执行失败',skipped:'前置步骤失败'}[step.status] || ''))}</small></div>${step.status==='running'?'<span class="spinner"></span>':step.status==='passed'?'<span class="green">✓</span>':''}</li>`).join('');
}
async function saveUIReport(){
  try{
    const run=await api(`/api/ui-runs/${state.ui.id}/complete`,state.ui.payload);state.ui.saved=run;
    $('ui-execution-status').innerHTML=badge(run.status,run.status==='passed'?'页面流程执行通过':'页面流程执行失败');
    $('ui-report-button').hidden=false;$('ui-retry-button').hidden=true;await load(true);toast('页面执行报告已保存');
  }catch(error){$('ui-execution-status').textContent='报告未保存：'+error.message;$('ui-retry-button').hidden=false;}
}
async function runUI(caseId){
  if(state.ui?.running){if(!$('ui-dialog').open)$('ui-dialog').showModal();return;}
  if(state.uiStarting)return;state.uiStarting=true;
  try{
    const caseItem=entity('cases',caseId),environment_id=environmentFor(caseItem.system_id);
    const run=await api('/api/ui-runs',{case_id:caseId,environment_id});
    state.db.runs.push(run);state.ui={id:run.id,running:true,steps:['打开内置演示页面','输入账号并登录','搜索定位设备','加入关注并校验数量'].map(name=>({name,status:'pending'}))};
    $('ui-report-button').hidden=true;$('ui-retry-button').hidden=true;$('ui-execution-status').textContent='正在实际操作演示页面，请保持当前页面运行。';
    $('ui-title').textContent='页面自动化执行';renderUISteps();if(!$('ui-dialog').open)$('ui-dialog').showModal();
    const frame=$('demo-frame'),start=performance.now();let failed=false;
    const actions=[
      async()=>{await new Promise((resolve,reject)=>{const timeout=setTimeout(()=>reject(new Error('演示页面加载超时')),8000);frame.onload=()=>{clearTimeout(timeout);resolve();};frame.src='/demo?run='+encodeURIComponent(run.id);});if(!frame.contentDocument.querySelector('#login-form'))throw new Error('未找到登录表单');return ['登录页面可访问','已加载真实演示页面'];},
      async()=>{const doc=frame.contentDocument;doc.querySelector('#username').value='demo';doc.querySelector('#password').value='demo123';doc.querySelector('#login-button').click();await waitUntil(()=>doc.body.dataset.loggedIn==='true','登录未成功：'+(doc.querySelector('#login-error')?.textContent || '未收到页面状态'));return ['登录后显示设备管理','演示用户登录成功，设备管理页面可见'];},
      async()=>{const doc=frame.contentDocument;doc.querySelector('#search-input').value='定位';doc.querySelector('#search-button').click();await waitUntil(()=>doc.querySelector('#device-list').dataset.loaded==='true','查询设备超时');const count=doc.querySelectorAll('#device-list button[data-device-id]').length;if(count!==2)throw new Error('预期查询到2台设备，实际 '+count+' 台');return ['查询到2台定位设备',`实际查询到 ${count} 台定位设备`];},
      async()=>{const doc=frame.contentDocument;doc.querySelector('#device-list button[data-device-id]').click();const count=doc.querySelector('#watch-count').textContent;if(count!=='1')throw new Error('关注数量预期1，实际 '+count);return ['关注清单数量为1','实际关注清单数量为1，首台设备显示已关注'];}
    ];
    for(let i=0;i<actions.length;i++){
      const step=state.ui.steps[i];if(failed){step.status='skipped';continue;}
      step.status='running';renderUISteps();await pause(360);const stepStart=performance.now();
      try{[step.expected,step.actual]=await actions[i]();step.status='passed';}catch(error){step.status='failed';step.error=error.message;step.actual=error.message;failed=true;}
      step.duration_ms=Math.round(performance.now()-stepStart);renderUISteps();
    }
    state.ui.running=false;state.ui.payload={status:failed?'failed':'passed',steps:state.ui.steps,duration_ms:Math.round(performance.now()-start)};renderUISteps();await saveUIReport();
  }catch(error){if(state.ui)state.ui.running=false;toast(error.message,true);$('ui-execution-status').textContent=error.message;}finally{state.uiStarting=false;}
}

document.addEventListener('click',async event=>{
  const close=event.target.closest('[data-close]');if(close){$(close.dataset.close).close();if(close.dataset.close==='detail-dialog')state.openRun=null;return;}
  const button=event.target.closest('[data-action]');if(!button)return;
  const {action,id,entity:collection,route}=button.dataset;
  if(action==='go')navigate(route);
  if(action==='new')openEditor(collection);
  if(action==='focus-system'){navigate('systems');state.system=id;render();}
  if(action==='asset-detail')showAsset(collection,id);
  if(action==='run-detail')showRun(entity('runs',id));
  if(action.startsWith('run-') && action!=='run-detail')await execute(action,id);
  if(action==='refresh')await load();
  if(action==='refresh-watch')await loadWatchlist();
  if(action==='case-from-endpoint'){const e=entity('endpoints',id);openEditor('cases',{name:e.name+'验证',system_id:e.system_id,steps:[{name:e.name,method:e.method,path:e.path,headers:e.headers || {},body:e.body || {},assertions:[{type:'status',expected:200}]}]});}
});
document.addEventListener('change',event=>{
  const {id,value}=event.target;
  if(id==='system-filter'){state.system=value;render();}
  if(id==='type-filter'){state.type=value;render();}
  if(id==='execution-environment')state.environment=value;
  if(id==='field-environment_id' && state.edit?.collection==='plans')updatePlanCases();
  if(id==='field-system_id'){
    if($('field-feature_id'))$('field-feature_id').innerHTML='<option value="">暂不关联</option>'+options(state.db.features.filter(f=>f.system_id===value),'');
    if($('field-environment_id'))$('field-environment_id').innerHTML=options(state.db.environments.filter(e=>e.system_id===value),'');
  }
});
document.addEventListener('input',event=>{if(event.target.id==='search'){const value=event.target.value,pos=event.target.selectionStart;state.q=value;render();$('search').focus();$('search').setSelectionRange(pos,pos);}});
$('entity-form').addEventListener('submit',saveForm);
$('detail-dialog').addEventListener('close',()=>state.openRun=null);
$('refresh-button').innerHTML=icon('refresh',17);$('refresh-button').addEventListener('click',()=>load());
$('ui-report-button').addEventListener('click',()=>{$('ui-dialog').close();showRun(state.ui.saved);});
$('ui-retry-button').addEventListener('click',saveUIReport);
$('menu-toggle').addEventListener('click',()=>{const open=$('sidebar').classList.toggle('open');$('sidebar-scrim').hidden=!open;$('menu-toggle').setAttribute('aria-expanded',String(open));});
$('sidebar-scrim').addEventListener('click',()=>{$('sidebar').classList.remove('open');$('sidebar-scrim').hidden=true;});
window.addEventListener('hashchange',()=>{const route=location.hash.slice(1);if(pages[route] && route!==state.route)navigate(route);});
state.route=pages[location.hash.slice(1)]?location.hash.slice(1):'overview';
load();
setInterval(()=>{if(state.db?.runs.some(run=>run.status==='running'))load(true);},1200);
