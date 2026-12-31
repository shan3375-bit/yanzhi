'use strict';
const $ = id => document.getElementById(id);
const h = value => String(value ?? '').replace(/[&<>"']/g,ch=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[ch]));
const icons={layers:'<path d="m12 3 10 5-10 5L2 8Z"/><path d="m2 12 10 5 10-5M2 16l10 5 10-5"/>',check:'<rect x="4" y="3" width="16" height="18" rx="3"/><path d="m8 12 3 3 5-6M9 3v3h6V3"/>',search:'<circle cx="10" cy="10" r="6"/><path d="m15 15 6 6"/>',refresh:'<path d="M20 7v5h-5M4 17v-5h5"/><path d="M6 7a7 7 0 0 1 12-2l2 3M4 16l2 3a7 7 0 0 0 12-2"/>'};
const icon=(name,size=18)=>`<svg width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.65" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${icons[name] || icons.layers}</svg>`;
const pages={workspace:['工作台首页','layers'],versions:['项目与版本','layers'],requirements:['需求中心','layers'],reviews:['用例审核','check'],functional:['功能用例库','check'],systems:['系统管理','layers'],imports:['导入用例','layers'],release:['版本详情','layers'],plan:['测试计划','check']};
const API_VERSION='plan-workflow-5';
const SERVICE_UPDATE_MESSAGE='服务版本与当前页面不一致，暂时只可查询。请关闭旧服务后重新运行 start-demo.cmd，再刷新页面；已有数据会保留。';
const state={db:null,route:'workspace',q:'',system:'',serviceCompatible:null};
const badge=(status,label)=>`<span class="badge ${status==='passed'?'green':status==='failed'?'red':status==='running'?'purple':'gray'}">${h(label || status)}</span>`;
const priority=value=>`<span class="badge ${value==='P0'?'red':value==='P1'?'orange':'gray'}">${h(value || 'P1')}</span>`;
const entity=(collection,id)=>state.db[collection]?.find(item=>item.id===id);
const systemName=id=>entity('systems',id)?.name || '未选择系统';
const timeText=value=>value?new Date(value).toLocaleString('zh-CN',{hour12:false}):'—';
const heading=(title,subtitle,actions='')=>`<div class="page-heading"><div><h1>${h(title)}</h1><p>${h(subtitle)}</p></div><div class="heading-actions">${actions}</div></div>`;
const options=(items,selected)=>items.map(item=>`<option value="${h(item.id)}" ${item.id===selected?'selected':''}>${h(item.name)}</option>`).join('');
const filtered=items=>items.filter(item=>(!state.system || item.system_id===state.system || item.id===state.system) && (!state.q || [item.name,item.description,item.content,item.module,item.feature_point,item.code].some(v=>String(v || '').toLowerCase().includes(state.q.toLowerCase()))));
const filters=()=>`<div class="filters"><div class="search-field">${icon('search',16)}<input id="search" aria-label="搜索当前列表" placeholder="搜索需求、用例或模块…" value="${h(state.q)}"></div><select id="system-filter" aria-label="按系统筛选"><option value="">全部系统</option>${options(state.db.systems,state.system)}</select></div>`;
const table=(heads,rows,empty='暂无数据，点击右上角按钮开始创建。')=>`<div class="panel"><div class="table-scroll"><table><thead><tr>${heads.map(v=>`<th>${v}</th>`).join('')}</tr></thead><tbody>${rows.length?rows.join(''):`<tr><td colspan="${heads.length}"><div class="empty-state"><h3>这里还没有记录</h3><p>${h(empty)}</p></div></td></tr>`}</tbody></table></div><div class="table-footer">共 ${rows.length} 条记录<span>本地保存</span></div></div>`;

async function api(path,body,method){
  const requestMethod=method || (body?'POST':'GET');
  if(requestMethod!=='GET' && state.serviceCompatible!==true)throw new Error(SERVICE_UPDATE_MESSAGE);
  const response=await fetch(path,{method:requestMethod,headers:{'Content-Type':'application/json'},...(body?{body:JSON.stringify(body)}:{})});
  if(path==='/api/bootstrap')state.serviceCompatible=response.headers.get('X-Yanzhi-API-Version')===API_VERSION;
  const result=await response.json();if(!response.ok)throw new Error(result.error || '请求未完成');return result;
}
function toast(message,error=false){const node=document.createElement('div');node.className='toast'+(error?' error':'');node.textContent=message;$('toast-region').append(node);setTimeout(()=>node.remove(),5000);}
async function load(silent=false){
  try{state.db=await api('/api/bootstrap');$('connection-label').textContent=state.serviceCompatible?'本地服务已连接':'服务需要更新';$('connection-dot').classList.toggle('offline',!state.serviceCompatible);$('service-banner').hidden=state.serviceCompatible;$('service-banner').className='notice warning';$('service-banner').textContent=state.serviceCompatible?'':SERVICE_UPDATE_MESSAGE;render();if(activeRunDetail && $('detail-dialog').open)showFunctionalRun(activeRunDetail);}
  catch(error){state.serviceCompatible=false;$('connection-label').textContent='服务连接中断';$('connection-dot').classList.add('offline');$('service-banner').hidden=false;$('service-banner').className='notice warning';$('service-banner').textContent='无法连接本地服务，请启动工作台后刷新。';if(!silent)toast(error.message,true);throw error;}
}
function resolveRoute(route){return route==='executions'?'versions':pages[route]?route:'workspace';}
function navigate(route){state.route=resolveRoute(route);state.q='';state.system='';if(location.hash!=='#'+state.route)location.hash=state.route;render();$('sidebar').classList.remove('open');$('sidebar-scrim').hidden=true;}
function render(){
  if(!state.db)return;
  if(state.system && !entity('systems',state.system))state.system='';
  if(state.route==='plan' && !entity('test_plans',selectedPlan))state.route=entity('releases',selectedRelease)?'release':'versions';
  if(state.route==='release' && !entity('releases',selectedRelease))state.route='versions';
  if(location.hash!=='#'+state.route)history.replaceState(null,'','#'+state.route);
  $('navigation').innerHTML=Object.entries(pages).filter(([key])=>!['workspace','imports','release','plan'].includes(key)).map(([key,[label,symbol]])=>`<a href="#${key}" class="nav-item ${state.route===key || (key==='versions' && ['release','plan'].includes(state.route))?'active':''}" ${state.route===key?'aria-current="page"':''}>${icon(symbol)}<span>${label}</span>${key==='reviews'?`<span class="nav-count">${state.db.functional_cases.filter(c=>c.review_status==='pending').length}</span>`:''}</a>`).join('');
  $('breadcrumb-current').textContent=pages[state.route][0];$('page-content').setAttribute('aria-busy','false');
  $('page-content').innerHTML=({workspace:renderWorkspace,versions:renderVersions,release:renderRelease,plan:renderTestPlan,requirements:renderRequirements,reviews:renderReviews,functional:renderFunctional,systems:renderSystems,imports:renderImportPage}[state.route])();if(state.route==='imports')showImportValidation();
}
function openDetail(title,content,eyebrow='功能详情'){if(eyebrow!=='功能自动化执行报告')activeRunDetail=null;$('detail-title').textContent=title;$('detail-eyebrow').textContent=eyebrow;$('detail-body').innerHTML=content;if(!$('detail-dialog').open)$('detail-dialog').showModal();}
const recordLabels={systems:'系统',requirements:'需求',functional_cases:'功能用例',projects:'项目',releases:'版本',test_plans:'测试计划',test_rounds:'执行轮次',functional_runs:'执行报告',ui_scripts:'页面操作配置'};
function deleteButton(collection,id,label='删除'){return `<button type="button" class="button danger" data-delete="${collection}" data-id="${h(id)}">${h(label)}</button>`;}
function requireSystems(){
  if(state.db.systems.length)return true;
  openDetail('请先新增系统','<p class="notice">需求、用例和项目需要指定所属系统。请先在系统管理新增系统，再继续录入。</p><button type="button" class="button primary" data-action="guide-go" data-route="systems">进入系统管理</button>','开始使用');return false;
}
async function confirmDeletion(collection,id){
  const preview=await api(`/api/${collection}/${encodeURIComponent(id)}/deletion-preview`);
  if(!preview.can_delete){
    openDetail('暂不能删除'+preview.label,`<p class="notice warning">“${h(preview.name)}”存在关联或正在执行，请先处理以下记录。</p>${table(['关联记录','处理方式'],preview.blockers.map(b=>`<tr><td>${h(recordLabels[b.collection] || '记录')}：${h(b.name)}</td><td>${h(b.reason)}</td></tr>`))}`,'删除检查');return;
  }
  const scope=Object.entries(preview.counts).map(([key,count])=>`${count} 条${recordLabels[key] || key}`).join('、');
  workflowDialog('删除'+preview.label,`<p>确认删除“<strong>${h(preview.name)}</strong>”？</p><p class="notice warning">将删除：${h(scope)}。${collection==='test_plans'?'关联轮次、报告及截图也将一并删除。':collection==='functional_cases'?'此用例的页面操作及独立执行报告也将删除。':preview.preserves_history?'已有报告和执行快照继续保留。':''}此操作无法在页面撤销。</p>`,async()=>{
    const result=await api(`/api/${collection}/${encodeURIComponent(id)}`,{confirmation_token:preview.confirmation_token},'DELETE');
    if(collection==='functional_cases' && reviewSelectionId===id){reviewSelectionId=null;reviewDraft=null;pendingReviewSelection=null;}
    if(collection==='test_plans'){sessionStorage.removeItem('plan-view-'+id);if(selectedPlan===id){selectedPlan='';sessionStorage.removeItem('version-plan');planSelectionId='';planSelectedCases.clear();if(state.route==='plan')state.route='release';}}
    if(collection==='releases' && selectedRelease===id){selectedRelease='';sessionStorage.removeItem('version-release');if(['release','plan'].includes(state.route))state.route='versions';}
    if(collection==='projects' && selectedProject===id){selectedProject='';sessionStorage.removeItem('version-project');state.route='versions';}
    if(collection==='ui_scripts' && state.route==='plan')savePlanView();
    history.replaceState(null,'','#'+state.route);toast(result.warnings.length?result.warnings.join('；'):preview.label+'已删除',result.warnings.length>0);
  },'确认删除','danger');
}
function formField(name,label,value='',type='text',config={}){
  const id='field-'+name,required=config.required!==false;
  let input=type==='select'?`<select id="${id}" name="${name}" ${required?'required':''}>${config.options.map(([key,t])=>`<option value="${h(key)}" ${key===value?'selected':''}>${h(t)}</option>`).join('')}</select>`:type==='textarea'?`<textarea id="${id}" name="${name}" ${required?'required':''} rows="${name==='content'?7:3}">${h(value)}</textarea>`:`<input type="${h(type)}" id="${id}" name="${name}" value="${h(value)}" ${required?'required':''}>`;
  return `<div class="form-field ${config.full?'full':''}"><label for="${id}">${h(label)}${required?'<span class="required"> *</span>':''}</label>${input}${config.hint?`<small class="muted">${h(config.hint)}</small>`:''}</div>`;
}
function renderWorkspace(){
  const db=state.db,pending=db.functional_cases.filter(c=>c.review_status==='pending').length,approved=db.functional_cases.filter(c=>c.review_status==='approved').length;
  const cards=[
    ['versions','项目与版本',`${db.projects.length} 个项目 · ${db.test_plans.length} 个计划`,'选择交付范围、按系统确认地址，进入计划选例、执行和查询报告。'],
    ['requirements','需求中心',`${db.requirements.length} 条需求`,'录入和维护需求，生成功能用例草稿，再交由人工审核。'],
    ['reviews','用例审核',`${pending} 条待审核`,'核对步骤与预期，保存并通过下一条，或填写原因驳回。'],
    ['functional','功能用例库',`${approved} 条已通过用例`,'导入已有用例，维护用例内容和页面操作配置。'],
    ['systems','系统管理',`${db.systems.length} 个系统`,'维护所属系统和默认测试地址，新建版本时带入确认。']
  ];
  const plans=db.test_plans.slice().reverse().slice(0,5);
  return heading('测试工作台','按当前流程录入、审核、执行和复核，保存的数据在刷新后继续保留。',`<button type="button" class="button secondary" data-action="usage-guide">操作指引</button>`)+
    `<section class="workspace-start panel"><div><span class="eyebrow">开始本次测试</span><h2>选好范围，再开始一轮测试</h2><p>${db.systems.length?'已有用例可以直接导入并审核；从需求开始时，先生成草稿再审核。执行与历史报告统一在测试计划内。':'当前还没有数据，请先新增系统，维护系统名称和默认测试地址，再录入需求或导入用例。'}</p></div><div class="row-actions"><a class="button primary" href="#${db.systems.length?'versions':'systems'}">${db.systems.length?'进入项目与版本':'先新增系统'}</a>${wfButton('导入已有用例','import-cases')}${wfButton('录入新需求','new-requirement')}</div></section>`+
    `<div class="workspace-modules">${cards.map(([route,title,count,description])=>`<a class="panel workspace-module" href="#${route}" data-workspace-page="${route}"><span>${h(count)}</span><h2>${h(title)}</h2><p>${h(description)}</p><strong>进入页面 →</strong></a>`).join('')}</div>`+
    `<div class="section-title"><h2>继续处理测试计划</h2><a href="#versions">查看项目与版本 →</a></div>`+
    table(['测试计划','项目 / 版本','计划用例','最近一轮','操作'],plans.map(plan=>{
      const rounds=planRounds(plan.id),last=rounds.at(-1);
      return `<tr><td><strong>${h(plan.name)}</strong><span class="cell-subtitle">${timeText(plan.created_at)}</span></td><td>${h(entity('projects',plan.project_id)?.name || '历史项目')}<span class="cell-subtitle">${h(plan.release_snapshot.name)}</span></td><td>${plan.items.length} 条</td><td>${last?vResult(last.status):'<span class="muted">尚未执行</span>'}<span class="cell-subtitle">${rounds.length} 轮记录${last?' · 最近一轮不代表整个版本结论':''}</span></td><td>${vButton('进入计划','open-plan',plan.id,'primary')}</td></tr>`;
    }),'先进入“项目与版本”创建项目和版本，再从已审核用例中建立测试计划。');
}
function showUsageGuide(){
  const steps=[
    ['维护系统与测试地址','在系统管理填写默认地址；新建版本时按系统确认，计划保留地址快照。','systems','进入系统管理'],
    ['准备要测的用例','录入需求生成草稿，或在用例库导入已有表格。','requirements','进入需求中心'],
    ['人工审核用例','检查操作步骤与预期，通过后进入正式用例库。','reviews','进入用例审核'],
    ['配置页面操作','自动化用例需配置定位与断言；手工测试可直接记录结果。','functional','进入功能用例库'],
    ['选择计划范围并执行','在项目版本内建计划，勾选本轮用例，核对名单和地址后开始。','versions','进入项目与版本'],
    ['查询历史与报告','在原计划中切换执行轮次，查看失败原因和截图；重测建立新轮次。','versions','查询测试计划']
  ];
  openDetail('页面操作指引',`<p class="notice">所有操作沿用当前工作台数据。执行历史和报告在测试计划内查看。</p><ol class="workspace-guide">${steps.map(([title,description,route,label])=>`<li><h3>${h(title)}</h3><p>${h(description)}</p><button type="button" class="button secondary" data-action="guide-go" data-route="${route}">${h(label)}</button></li>`).join('')}</ol>`,'开始使用');
}
function renderSystems(){
  return heading('系统管理','维护系统归属和默认测试地址；创建版本时带入地址，再按本次交付确认。',wfButton('新增系统','new-system','','primary'))+filters()+table(['系统名称','默认测试地址','说明','需求 / 正式用例','操作'],filtered(state.db.systems).map(s=>`<tr><td><strong>${h(s.name)}</strong><span class="cell-subtitle">${h(s.code)}</span></td><td class="address-cell">${h(s.default_test_url || '未设置')}</td><td>${h(s.description || '—')}</td><td>${state.db.requirements.filter(r=>r.system_id===s.id).length} / ${state.db.functional_cases.filter(c=>c.system_id===s.id && c.review_status==='approved').length}</td><td><div class="row-actions">${wfButton('编辑','edit-system',s.id)}${deleteButton('systems',s.id)}</div></td></tr>`));
}
function editSystem(id){
  const s=id?entity('systems',id):{};
  workflowDialog(id?'编辑系统':'新增系统',`<div class="form-grid">${formField('name','系统名称',s.name || '')}${formField('code','系统编码',s.code || '','text',{required:false})}${formField('owner','负责人',s.owner || '','text',{required:false})}${formField('default_test_url','默认测试地址',s.default_test_url || '','url',{required:false,full:true,hint:'选填，填写完整 HTTP/HTTPS 地址。仅用于新建版本时带入；修改不会影响已有版本和测试计划。'})}${formField('description','说明',s.description || '','textarea',{required:false,full:true})}</div>`,async form=>{await api('/api/systems'+(id?'/'+id:''),Object.fromEntries(form),id?'PUT':'POST');toast('系统已保存');});
}
document.addEventListener('click',event=>{
  const deletion=event.target.closest('[data-delete]');if(deletion){confirmDeletion(deletion.dataset.delete,deletion.dataset.id).catch(error=>toast(error.message,true));return;}
  const close=event.target.closest('[data-close]');if(close){$(close.dataset.close).close();return;}
  const button=event.target.closest('[data-action]');if(button?.dataset.action==='go')navigate(button.dataset.route);
  if(button?.dataset.action==='usage-guide')showUsageGuide();
  if(button?.dataset.action==='guide-go'){$('detail-dialog').close();navigate(button.dataset.route);}
  const workflow=event.target.closest('[data-wf]');if(workflow?.dataset.wf==='new-system')editSystem();if(workflow?.dataset.wf==='edit-system')editSystem(workflow.dataset.id);
});
document.addEventListener('change',event=>{if(event.target.id==='system-filter'){state.system=event.target.value;render();}});
document.addEventListener('input',event=>{if(event.target.id==='search'){const value=event.target.value,pos=event.target.selectionStart;state.q=value;render();$('search').focus();$('search').setSelectionRange(pos,pos);}});
$('refresh-button').innerHTML=icon('refresh',17);$('refresh-button').addEventListener('click',()=>load().catch(()=>{}));
$('menu-toggle').addEventListener('click',()=>{const open=$('sidebar').classList.toggle('open');$('sidebar-scrim').hidden=!open;$('menu-toggle').setAttribute('aria-expanded',String(open));});
$('sidebar-scrim').addEventListener('click',()=>{$('sidebar').classList.remove('open');$('sidebar-scrim').hidden=true;});
window.addEventListener('hashchange',()=>{const route=location.hash.slice(1);if(route!==state.route)navigate(route);});
state.route=resolveRoute(location.hash.slice(1));
if(location.hash!=='#'+state.route)history.replaceState(null,'','#'+state.route);
load().catch(()=>{});
$('detail-dialog').addEventListener('close',()=>activeRunDetail=null);
setInterval(()=>{if(!['imports','reviews'].includes(state.route) && !$('workflow-dialog')?.open && (state.db?.functional_runs.some(r=>['queued','running'].includes(r.status)) || state.db?.test_rounds?.some(r=>r.mode==='automated' && r.status==='running')))load(true).catch(()=>{});},1500);
