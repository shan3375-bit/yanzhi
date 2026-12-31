'use strict';
// 版本 → 冻结的测试计划 → 各自独立的执行轮次。
let selectedProject = sessionStorage.getItem('version-project') || '';
let selectedRelease = sessionStorage.getItem('version-release') || '';
let selectedPlan = sessionStorage.getItem('version-plan') || '';
let selectedRound = '';
let versionBusy = false;
let planSelectionId = '';
let planSelectedCases = new Set();
let planTestFilter = 'all';
let planSystemFilter = 'all';
let planResultFilter = 'all';
let planHistoryOpen = false;
let planArchiveOpen = false;
function savedPlanView(id){try{return JSON.parse(sessionStorage.getItem('plan-view-'+id) || '{}');}catch{return {};}}
function savePlanView(){if(selectedPlan)sessionStorage.setItem('plan-view-'+selectedPlan,JSON.stringify({round:selectedRound,filter:planTestFilter,system:planSystemFilter,result:planResultFilter,history:planHistoryOpen,archive:planArchiveOpen}));}
function releaseSystemTargets(release, project){return Object.fromEntries((project?.system_ids || []).map(sid=>[sid,{name:systemName(sid),url:release.target_urls?.[sid] ?? (project.system_ids.length===1?release.target_url || '':'')}]));}
function planSystemTargets(plan){return plan.system_targets || releaseSystemTargets(plan.release_snapshot,entity('projects',plan.project_id));}
function renderSystemTargets(targets, title, hint){return `<section class="system-targets"><div class="section-title"><h3>${h(title)}</h3><span class="muted small-text">${h(hint)}</span></div>${table(['所属系统','测试地址','配置状态'],Object.entries(targets).map(([sid,target])=>`<tr><td><strong>${h(target.name)}</strong></td><td class="address-cell">${h(target.url || '未配置')}</td><td><span class="badge ${target.url?'purple':'orange'}">${target.url?'已配置':'自动化将阻塞'}</span></td></tr>`))}</section>`;}
function visiblePlanItems(plan){const round=currentPlanRound();return plan.items.filter(i=>(planTestFilter==='all' || i.test_type===planTestFilter) && (planSystemFilter==='all' || i.case_snapshot.system_id===planSystemFilter) && (planResultFilter==='all' || (round?round.items.find(r=>r.case_id===i.case_id)?.status || 'not_selected':'pending')===planResultFilter));}
const testTypeLabels = {new:'新需求测试',regression:'回归测试'};
const testResultLabels = {pending:'待执行',running:'执行中',passed:'通过',failed:'失败',blocked:'阻塞',skipped:'跳过',not_selected:'本轮未选'};
function vButton(label, action, id='', style='secondary', disabled=false) {
  return `<button type="button" class="button ${style}" data-version="${action}" data-id="${h(id)}" ${disabled?'disabled':''}>${h(label)}</button>`;
}
function vResult(status) { return badge(status === 'blocked' ? 'failed' : status, testResultLabels[status] || status); }
function releasePlans(id) { return state.db.test_plans.filter(p=>p.release_id===id); }
function planRounds(id) { return state.db.test_rounds.filter(r=>r.plan_id===id); }
function roundScopeLabel(round) {return `${round.scope==='all'?'新需求 + 回归':testTypeLabels[round.scope]} · ${round.items.length} 条`;}
function planConfigurationAction(item) {
  const current=entity('functional_cases',item.case_id),script=scriptFor(item.case_id);
  return current?.revision===item.case_snapshot.revision?wfButton(!script?'配置页面操作':script.case_revision!==current.revision?'重新核对页面操作':'编辑页面操作','automation-config',item.case_id):'';
}
function vCounts(items) {
  return {total:items.length,passed:items.filter(i=>i.status==='passed').length,
    failed:items.filter(i=>i.status==='failed').length,blocked:items.filter(i=>i.status==='blocked').length,
    skipped:items.filter(i=>i.status==='skipped').length,pending:items.filter(i=>['pending','running'].includes(i.status)).length};
}
function vStats(items) {
  const n=vCounts(items);
  return `<div class="version-stats">${[[n.total,'范围用例',''],[n.passed,'通过','good'],[n.failed,'失败','bad'],[n.blocked,'阻塞','bad'],[n.skipped,'跳过',''],[n.pending,'待执行 / 执行中','']].map(([value,label,color])=>`<div class="panel ${color}"><strong>${value}</strong><span>${label}</span></div>`).join('')}</div>`;
}
function vCheckboxes(items, name, chosen=[], label=item=>item.name) {
  return `<div class="version-checklist">${items.map(item=>`<label><input type="checkbox" name="${name}" value="${h(item.id)}" ${chosen.includes(item.id)?'checked':''}><span>${h(label(item))}</span></label>`).join('') || '<p class="muted">暂无可选记录</p>'}</div>`;
}
function renderVersions() {
  const projects=state.db.projects;
  if(!projects.some(p=>p.id===selectedProject))selectedProject=projects[0]?.id || '';
  const project=entity('projects',selectedProject),releases=state.db.releases.filter(r=>r.project_id===selectedProject);
  return heading('项目与版本','按版本组织新需求测试和回归测试，每轮结果独立留存。',vButton('新建项目','new-project','','primary'))+
    (!project?`<div class="panel version-welcome"><span class="version-kicker">从一个项目开始</span><h2>让每个版本，都有清楚的测试范围</h2><p>选择项目涉及的系统，创建版本并关联本次需求，再从正式用例库选择新需求和回归用例。</p><div class="version-how"><span>01　创建项目与版本</span><span>02　选新需求 / 回归用例</span><span>03　执行并查看本轮结果</span></div>${vButton('创建第一个项目','new-project','','primary')}</div>`:
    `<div class="panel version-project-bar"><label>当前项目<select id="version-project">${options(projects,selectedProject)}</select></label><div><strong>${h(project.name)}</strong><p>${h(project.system_ids.map(systemName).join(' / '))} · ${h(project.owner || '未指定负责人')}</p></div>${vButton('编辑项目','edit-project',project.id)}${deleteButton('projects',project.id,'删除项目')}${vButton('新建版本','new-release',project.id,'primary')}</div><div class="section-title"><h2>项目版本 <span class="muted">${releases.length}</span></h2><span class="muted small-text">需求的 V1、V2 是正文修订；这里的版本代表一次项目交付。</span></div>`+
    table(['交付版本','本次需求','测试计划','最近执行','计划日期','操作'],releases.slice().reverse().map(r=>{
      const plans=releasePlans(r.id),rounds=state.db.test_rounds.filter(t=>t.release_id===r.id),last=rounds.at(-1);
      return `<tr><td><strong>${h(r.name)}</strong><span class="cell-subtitle">${h(r.description || '—')}</span></td><td>${r.requirement_ids.length} 个</td><td>${plans.length} 个</td><td>${last?vResult(last.status):'<span class="muted">尚未执行</span>'}${last?'<span class="cell-subtitle">最近一轮，不代表整个版本结论</span>':''}</td><td>${h(r.target_date || '未设置')}</td><td><div class="row-actions">${vButton('进入版本','open-release',r.id,'primary')}${vButton('编辑','edit-release',r.id)}${deleteButton('releases',r.id)}</div></td></tr>`;
    }),'点击“新建版本”，设置例如 V1.1.0，并关联这次要交付的需求。'));
}
function renderRelease() {
  const release=entity('releases',selectedRelease);if(!release)return renderVersions();
  const project=entity('projects',release.project_id),plans=releasePlans(release.id);
  const requirements=release.requirement_ids.map(id=>entity('requirements',id)).filter(Boolean);
  return heading(release.name,`${project.name} · ${release.description || '管理本次交付的需求与测试范围'}`,vButton('返回项目','back-project',project.id)+vButton('编辑版本','edit-release',release.id)+deleteButton('releases',release.id,'删除版本')+vButton('新建测试计划','new-plan',release.id,'primary'))+
    `<div class="panel version-context"><div><span class="eyebrow">计划日期</span><p>${h(release.target_date || '未设置')}</p></div><div><span class="eyebrow">地址使用规则</span><p>每个系统独立配置；新建测试计划时保存快照，已有计划保持原地址。</p></div></div>`+
    renderSystemTargets(releaseSystemTargets(release,project),'本版本各系统测试地址','编辑版本可调整，缺少地址的系统仍可安排手工测试')+
    `<div class="section-title"><h2>本次需求 <span class="muted">${requirements.length}</span></h2>${vButton('调整关联需求','edit-release',release.id)}</div><div class="panel version-requirements">${requirements.map(r=>{
      const cases=state.db.functional_cases.filter(c=>c.requirement_id===r.id);
      return `<div><span><strong>${h(r.name)}</strong><small>${h(systemName(r.system_id))} · ${h(r.module)} · 需求修订 V${r.version}</small></span><span>${cases.filter(c=>c.review_status==='approved').length} 条已审核 / ${cases.length} 条用例</span>${wfButton('查看需求','requirement-detail',r.id)}${wfButton('生成草稿','generate',r.id)}</div>`;
    }).join('') || '<p class="muted">尚未关联新需求。可先在需求中心录入，再编辑版本关联；纯回归版本也可以直接建计划。</p>'}</div>`+
    `<div class="section-title"><h2>测试计划</h2><span class="muted small-text">创建时保存用例快照；用例修订后请创建新计划。</span></div>`+
    table(['计划名称','新需求测试','回归测试','最近一轮','负责人','操作'],plans.slice().reverse().map(p=>{
      const rounds=planRounds(p.id),last=rounds.at(-1);
      return `<tr><td><strong>${h(p.name)}</strong><span class="cell-subtitle">${rounds.length} 轮执行</span></td><td>${p.items.filter(i=>i.test_type==='new').length} 条</td><td>${p.items.filter(i=>i.test_type==='regression').length} 条</td><td>${last?vResult(last.status):'<span class="muted">尚未执行</span>'}</td><td>${h(p.owner || '—')}</td><td><div class="row-actions">${vButton('进入计划','open-plan',p.id,'primary')}${vButton('编辑','edit-plan',p.id)}${deleteButton('test_plans',p.id)}</div></td></tr>`;
    }),'新建测试计划，分别选择新需求用例和需要回归的历史功能。');
}
function roundFinishedText(round){return round.finished_at?timeText(round.finished_at):round.mode==='manual'?'待记录完成':'执行中';}
function renderPlanHistory(rounds, current) {
  if(!rounds.length)return '';
  return `<details class="plan-history" data-plan-disclosure="history" ${planHistoryOpen?'open':''}><summary>历史轮次 · ${rounds.length} 轮<span>对比测试范围、执行结果和时间</span></summary>${table(['轮次 / 方式','本轮范围','执行结果','发起 / 结束时间','操作'],rounds.map((r,i)=>{
    const n=vCounts(r.items);
    return `<tr><td><strong>第 ${i+1} 轮 · ${r.mode==='manual'?'手工':'自动化'}</strong><span class="cell-subtitle">${h(r.executor)}</span></td><td>${roundScopeLabel(r)}<span class="cell-subtitle">新需求 ${r.items.filter(i=>i.test_type==='new').length} / 回归 ${r.items.filter(i=>i.test_type==='regression').length}</span></td><td>${vResult(r.status)}<span class="cell-subtitle">${n.passed} 通过 · ${n.failed} 失败 · ${n.blocked} 阻塞 · ${n.skipped} 跳过 · ${n.pending} 待完成</span></td><td>${timeText(r.created_at)}<span class="cell-subtitle">${roundFinishedText(r)}</span></td><td>${vButton(current?.id===r.id?'正在查看':'查看本轮','view-round',r.id,current?.id===r.id?'primary':'secondary')}</td></tr>`;
  }).reverse())}</details>`;
}
function renderPlanArchive(plan) {
  const systems=entity('projects',plan.project_id)?.system_ids || [];
  const linked=new Set(state.db.test_rounds.flatMap(r=>r.items.map(i=>i.functional_run_id).filter(Boolean)));
  const archived=state.db.functional_runs.filter(r=>!r.test_context?.plan_id && !linked.has(r.id) && systems.includes(r.system_id));
  if(!archived.length)return '';
  return `<details class="plan-history plan-archive" data-plan-disclosure="archive" ${planArchiveOpen?'open':''}><summary>早期执行归档 · ${archived.length} 条<span>未关联测试计划</span></summary><p class="notice warning">以下为本项目涉及系统的早期独立执行记录，未归属当前项目、版本或计划，不计入任何轮次结果。仅保留原始报告供复核。</p>${table(['历史用例 / 所属系统','用例与配置修订','执行结果','执行时间','操作'],archived.slice().reverse().map(r=>`<tr><td><strong>${h(r.name)}</strong><span class="cell-subtitle">${h(systemName(r.system_id))}</span></td><td>用例 R${r.case_revision} / 配置 V${r.script_version}</td><td>${automationRunBadge(r)}</td><td>${timeText(r.created_at)}</td><td>${wfButton('归档报告','automation-report',r.id)}</td></tr>`))}</details>`;
}
function renderTestPlan() {
  const plan=entity('test_plans',selectedPlan);if(!plan)return renderRelease();
  if(planSelectionId!==plan.id){const view=savedPlanView(plan.id);planSelectionId=plan.id;planSelectedCases=new Set();selectedRound=view.round || '';planTestFilter=['all','new','regression'].includes(view.filter)?view.filter:'all';planSystemFilter=plan.items.some(i=>i.case_snapshot.system_id===view.system)?view.system:'all';planResultFilter=['all',...Object.keys(testResultLabels)].includes(view.result)?view.result:'all';planHistoryOpen=!!view.history;planArchiveOpen=!!view.archive;}
  const rounds=planRounds(plan.id),round=rounds.find(r=>r.id===selectedRound) || rounds.at(-1),active=rounds.find(r=>r.mode==='automated' && r.status==='running');
  selectedRound=round?.id || '';savePlanView();
  const items=round?.items || plan.items.map(i=>({...i,status:'pending'}));
  const visible=visiblePlanItems(plan),targets=planSystemTargets(plan);
  const rows=visible.map(i=>round?(round.items.find(r=>r.case_id===i.case_id) || {...i,status:'not_selected'}):{...i,status:'pending'});
  const allSelected=visible.length>0 && visible.every(i=>planSelectedCases.has(i.case_id));
  const stale=plan.items.some(i=>{const c=entity('functional_cases',i.case_id);return !c || c.revision!==i.case_snapshot.revision || c.review_status!=='approved' || c.source_stale;});
  const release=plan.release_snapshot;
  return heading(plan.name,`${entity('projects',plan.project_id)?.name} / ${release.name} · 选例、执行与历史报告`,vButton('返回版本','open-release',plan.release_id)+vButton('编辑计划','edit-plan',plan.id,'secondary',!!active)+deleteButton('test_plans',plan.id,'删除计划')+vButton('手工执行所选','manual-selected',plan.id,'secondary',!planSelectedCases.size || !!active)+vButton(`自动执行所选（${planSelectedCases.size}）`,'automate-selected',plan.id,'primary',!planSelectedCases.size || !!active))+
    `<div class="notice">按用例所属系统选择本计划保存的测试地址。下方统计覆盖完整轮次，系统、测试类型和结果筛选仅影响用例列表；勾选可跨筛选保留。</div>`+
    renderSystemTargets(targets,'本计划测试地址快照','只读；需要更换地址时，请编辑版本后新建计划')+
    (stale?`<p class="notice warning">部分用例已修订或需要重新审核。历史结果仍可查看；请审核后${vButton('创建新计划','new-plan',plan.release_id)}。</p>`:'')+
    `<div class="panel plan-round-panel"><div class="version-round-bar"><label>执行轮次<select id="version-round"><option value="" ${!round?'selected':''} disabled>尚未开始执行</option>${rounds.map((r,i)=>`<option value="${h(r.id)}" ${r.id===round?.id?'selected':''}>第 ${i+1} 轮 · ${r.mode==='manual'?'手工':'自动化'} · ${roundScopeLabel(r)} · ${timeText(r.created_at)}</option>`).join('')}</select></label>${round?`<div>${vResult(round.status)}<span class="cell-subtitle">${roundScopeLabel(round)}</span></div>`:'<p class="muted">勾选用例开始执行后，轮次和报告会保存在这里。</p>'}${active?`<div class="round-running"><span>第 ${rounds.findIndex(r=>r.id===active.id)+1} 轮正在自动执行</span>${vButton(active.cancel_requested?'已请求停止':'停止自动执行','cancel-round',active.id)}</div>`:''}</div>${round?`<dl class="plan-round-meta"><div><dt>执行方式</dt><dd>${round.mode==='manual'?'手工测试':'浏览器自动化'}</dd></div><div><dt>执行人</dt><dd>${h(round.executor)}</dd></div><div><dt>发起时间</dt><dd>${timeText(round.created_at)}</dd></div><div><dt>结束时间</dt><dd>${roundFinishedText(round)}</dd></div></dl>`:''}</div>`+
    renderPlanHistory(rounds,round)+
    `<div class="section-title"><h2>${round?'本轮结果':'执行前范围'}</h2><span class="muted small-text">${round?`本轮 ${items.length} 条 / 计划 ${plan.items.length} 条；未选用例不计入本轮结果`:'勾选下方用例后开始一轮执行'}</span></div>`+
    vStats(items)+`<div class="version-type-summary">${['new','regression'].map(type=>{const n=vCounts(items.filter(i=>i.test_type===type));return `<div class="panel"><span class="badge ${type==='new'?'purple':'gray'}">${testTypeLabels[type]}</span><strong>${n.total?`${n.passed} / ${n.total} 通过`:round?'本轮未包含':'计划未包含'}</strong>${n.total?`<small>${n.failed} 失败 · ${n.blocked} 阻塞 · ${n.skipped} 跳过 · ${n.pending} 待执行</small>`:''}</div>`;}).join('')}</div>`+
    `<div class="panel plan-selection-bar"><div><strong>勾选用例，开始新一轮</strong><span>准备执行 ${planSelectedCases.size} 条 / 计划 ${plan.items.length} 条；下表结果属于${round?`第 ${rounds.indexOf(round)+1} 轮`:'尚未执行的计划'}</span></div><label>所属系统<select id="plan-system-filter"><option value="all">全部系统</option>${[...new Set(plan.items.map(i=>i.case_snapshot.system_id))].map(sid=>`<option value="${h(sid)}" ${planSystemFilter===sid?'selected':''}>${h(targets[sid]?.name || systemName(sid))}</option>`).join('')}</select></label><label>测试类型<select id="plan-test-filter"><option value="all" ${planTestFilter==='all'?'selected':''}>全部类型</option>${['new','regression'].map(t=>`<option value="${t}" ${planTestFilter===t?'selected':''}>${testTypeLabels[t]}</option>`).join('')}</select></label><label>本轮结果<select id="plan-result-filter"><option value="all">全部结果</option>${Object.entries(testResultLabels).map(([key,label])=>`<option value="${key}" ${planResultFilter===key?'selected':''}>${label}</option>`).join('')}</select></label>${vButton('清空选择','clear-selection',plan.id)}<div class="plan-retest-actions"><span>快捷选例覆盖当前勾选，包含本轮全部系统及测试类型；开始前仍需确认名单。</span>${vButton('勾选本轮失败','select-failed',plan.id,'secondary',!round?.items.some(i=>i.status==='failed'))}${vButton('勾选本轮阻塞','select-blocked',plan.id,'secondary',!round?.items.some(i=>i.status==='blocked'))}${vButton('勾选失败及阻塞','select-unsuccessful',plan.id,'secondary',!round?.items.some(i=>['failed','blocked'].includes(i.status)))}</div></div>`+
    table(['<input type="checkbox" id="plan-execution-all" aria-label="全选当前列表用例" '+(allSelected?'checked':'')+'>','功能用例 / 修订','测试类型','本轮结果','实际结果 / 原因','操作'],rows.map(i=>`<tr><td><input type="checkbox" name="plan-execution-case" value="${h(i.case_id)}" aria-label="选择 ${h(i.case_snapshot.name)}" ${planSelectedCases.has(i.case_id)?'checked':''}></td><td><strong>${h(i.case_snapshot.name)}</strong><span class="cell-subtitle">${h(targets[i.case_snapshot.system_id]?.name || systemName(i.case_snapshot.system_id))} / ${h(i.case_snapshot.module)} · R${i.case_snapshot.revision}</span></td><td>${testTypeLabels[i.test_type]}</td><td>${vResult(i.status)}</td><td class="wf-pre">${h(i.note || '—')}${i.executor?`<span class="cell-subtitle">${h(i.executor)} · ${timeText(i.at)}</span>`:''}</td><td><div class="row-actions">${vButton('用例快照','case-snapshot',i.case_id)}${round?.mode==='manual' && i.status!=='not_selected'?vButton('记录结果','manual-result',i.case_id,'primary'):''}${!active?planConfigurationAction(i):''}${i.functional_run_id?wfButton('用例报告','automation-report',i.functional_run_id):''}</div></td></tr>`),'当前筛选下没有用例，请调整系统、测试类型或结果筛选。')+renderPlanArchive(plan);
}
function editProject(id) {
  if(!requireSystems())return;
  const p=id?entity('projects',id):{};
  workflowDialog(id?'编辑项目':'新建项目',`<div class="form-grid">${formField('name','项目名称',p.name || '')}${formField('owner','负责人',p.owner || 'boss','text',{required:false})}${formField('description','项目说明',p.description || '','textarea',{required:false,full:true})}</div><h3>涉及系统</h3><p class="muted">项目可以覆盖一个或多个 Web 系统。</p>${vCheckboxes(state.db.systems,'system_ids',p.system_ids)}${id?'<p class="muted">已有版本时，系统范围不可更换。</p>':''}`,async form=>{
    const result=await api('/api/projects'+(id?'/'+id:''),{...Object.fromEntries(form),system_ids:form.getAll('system_ids'),revision:p.revision},id?'PUT':'POST');
    selectedProject=result.id;sessionStorage.setItem('version-project',result.id);toast('项目已保存，接下来可以新建版本');
  });
}
function editRelease(id, projectId) {
  const r=id?entity('releases',id):{},p=entity('projects',r.project_id || projectId);
  if(!p)return;
  const reqs=state.db.requirements.filter(req=>p.system_ids.includes(req.system_id));
  const targets=releaseSystemTargets(r,p);
  workflowDialog(id?'编辑项目版本':'新建项目版本',`<div class="form-grid">${formField('name','版本名称',r.name || '','text',{hint:'例如 V1.1.0 或 2027年1月迭代'})}${formField('target_date','计划日期',r.target_date || '','text',{required:false,hint:'YYYY-MM-DD，选填'})}${formField('description','本次交付说明',r.description || '','textarea',{required:false,full:true})}</div><h3>各系统测试地址</h3><p class="muted">新建版本自动带入系统默认地址，请逐项确认。留空允许保存和手工测试，自动化执行该系统用例时会阻塞。</p><div class="release-target-editor">${p.system_ids.map(sid=>formField('target-url-'+sid,systemName(sid)+'测试地址',id?targets[sid].url:entity('systems',sid)?.default_test_url || '','url',{required:false,full:true,hint:'完整 HTTP/HTTPS 地址，可包含页面路径；仅作为本系统的测试地址。'})).join('')}</div><h3>本版本新需求（选填）</h3><p class="muted">勾选本次要交付的需求，其用例可作为新需求测试；未关联需求的版本也可执行回归测试。</p>${vCheckboxes(reqs,'requirement_ids',r.requirement_ids,req=>`${req.name} · ${systemName(req.system_id)}`)}${id?'<p class="notice">修改只影响之后创建的计划。已有计划继续使用创建时的版本信息。</p>':''}`,async form=>{
    const result=await api('/api/releases'+(id?'/'+id:''),{name:form.get('name'),target_date:form.get('target_date'),description:form.get('description'),target_urls:Object.fromEntries(p.system_ids.map(sid=>[sid,form.get('target-url-'+sid)])),project_id:p.id,requirement_ids:form.getAll('requirement_ids'),revision:r.revision},id?'PUT':'POST');
    selectedRelease=result.id;sessionStorage.setItem('version-release',result.id);state.route='release';location.hash='release';toast('版本已保存');
  });
}
function updatePlanPicker() {
  const picker=$('plan-case-picker');if(!picker)return;
  const query=$('plan-picker-search').value.trim().toLowerCase(),system=$('plan-picker-system').value,module=$('plan-picker-module').value;
  const rows=[...picker.querySelectorAll('.version-plan-choice')];
  rows.forEach(row=>row.hidden=!!((system && row.dataset.system!==system) || (module && row.dataset.module!==module) || (query && !row.dataset.search.includes(query))));
  const visible=rows.filter(row=>!row.hidden),selected=rows.filter(row=>row.querySelector('[name="case_ids"]').checked);
  const selectedVisible=visible.filter(row=>row.querySelector('[name="case_ids"]').checked).length,all=$('version-select-all');
  all.checked=visible.length>0 && selectedVisible===visible.length;all.indeterminate=selectedVisible>0 && selectedVisible<visible.length;all.disabled=!visible.length;
  $('plan-picker-count').textContent=`当前显示 ${visible.length} / ${rows.length} 条 · 已选 ${selected.length} 条${selected.length>selectedVisible?`（含筛选外 ${selected.length-selectedVisible} 条）`:''}`;
  $('plan-picker-empty').hidden=visible.length>0;
}
function createPlan(releaseId, planId='') {
  const previous=planId?entity('test_plans',planId):null;
  const r=previous?.release_snapshot || entity('releases',releaseId),p=entity('projects',r.project_id);
  const cases=state.db.functional_cases.filter(c=>p.system_ids.includes(c.system_id) && c.review_status==='approved' && !c.source_stale);
  workflowDialog(previous?'编辑测试计划与选例范围':'选择本版本测试范围',`<div class="form-grid">${formField('name','测试计划名称',previous?.name || r.name+' 功能验证')}${formField('owner','负责人',previous?.owner ?? 'boss','text',{required:false})}</div><p class="notice">勾选要测的用例，并确认类型。未通过审核的用例不会显示；新需求类型必须关联本版本需求。最多选择 200 条，页面操作“已配置”仅表示配置对应当前用例修订。</p><div class="plan-picker-filters"><label>搜索用例<input type="search" id="plan-picker-search" placeholder="搜索标题、编号或模块"></label><label>所属系统<select id="plan-picker-system"><option value="">全部系统</option>${options(p.system_ids.map(sid=>entity('systems',sid)),'')}</select></label><label>模块<select id="plan-picker-module"><option value="">全部模块</option>${[...new Set(cases.map(c=>c.module))].sort().map(module=>`<option value="${h(module)}">${h(module)}</option>`).join('')}</select></label></div><div class="plan-picker-summary"><label class="version-select-all"><input type="checkbox" id="version-select-all"> 全选当前列表</label><span id="plan-picker-count" role="status" aria-live="polite"></span>${vButton('清空已选','picker-clear')}</div><div class="version-plan-picker" id="plan-case-picker">${cases.map(c=>{
    const isNew=r.requirement_ids.includes(c.requirement_id),chosen=previous?.items.find(i=>i.case_id===c.id);
    return `<div class="version-plan-choice" data-system="${h(c.system_id)}" data-module="${h(c.module)}" data-search="${h([c.name,c.code,c.module].join(' ').toLowerCase())}"><label><input type="checkbox" name="case_ids" value="${h(c.id)}" ${chosen?'checked':''}><span><strong>${h(c.name)}</strong><small>${h(systemName(c.system_id))} / ${h(c.module)} · R${c.revision} · 页面操作：${automationConfigState(c).label}</small></span></label><select aria-label="${h(c.name)}的测试类型" data-case-type="${h(c.id)}">${isNew?`<option value="new" ${chosen?.test_type==='new'?'selected':''}>新需求测试</option>`:''}<option value="regression" ${chosen?.test_type==='regression'?'selected':''}>回归测试</option></select></div>`;
  }).join('')}<p id="plan-picker-empty" class="muted">${cases.length?'没有符合筛选条件的用例，可调整搜索、系统或模块。':'暂无已审核用例。请先在需求中心生成用例或导入已有用例，并完成审核。'}</p></div><p class="muted">筛选只改变当前列表，保留已勾选用例与测试类型。计划保存当前修订与内容，后续执行结果按轮次归档。</p>`,async form=>{
    const items=form.getAll('case_ids').map(caseId=>({case_id:caseId,case_revision:entity('functional_cases',caseId).revision,test_type:document.querySelector(`[data-case-type="${CSS.escape(caseId)}"]`).value}));
    const plan=await api('/api/test_plans'+(previous?'/'+previous.id:''),{name:form.get('name'),owner:form.get('owner'),items,...(previous?{revision:previous.revision || 1}:{release_id:releaseId})},previous?'PUT':'POST');
    selectedPlan=plan.id;selectedRound='';planSelectionId='';sessionStorage.setItem('version-plan',plan.id);state.route='plan';location.hash='plan';toast(previous?'测试计划已更新，地址快照保持原值':'测试计划已创建，范围与用例快照已保存');
  },'保存测试计划');
  updatePlanPicker();
}
function editPlan(id){
  const plan=entity('test_plans',id);if(!plan)return;
  if(!planRounds(id).length){createPlan(plan.release_id,id);return;}
  workflowDialog('编辑测试计划',`<div class="form-grid">${formField('name','测试计划名称',plan.name)}${formField('owner','负责人',plan.owner || '','text',{required:false})}</div><p class="notice">此计划已有执行轮次，可修改名称与负责人。用例范围、版本和地址快照继续保留；调整范围请创建新计划。</p>`,async form=>{
    await api('/api/test_plans/'+id,{name:form.get('name'),owner:form.get('owner'),revision:plan.revision || 1},'PUT');toast('计划信息已保存，历史结果继续保留');
  });
}
async function createRound(planId, mode='automated') {
  const plan=entity('test_plans',planId);
  const chosen=plan.items.filter(i=>planSelectedCases.has(i.case_id));
  if(!chosen.length){toast('请先在计划中勾选本轮要测的用例',true);return;}
  const types=new Set(chosen.map(i=>i.test_type)),scope=types.size===1?chosen[0].test_type:'all';
  const preview=mode==='automated'?(await api('/api/test_plans/'+planId+'/execution-preview',{case_ids:chosen.map(i=>i.case_id)})).items:[];
  workflowDialog(mode==='automated'?'自动执行所选用例':'手工执行所选用例',`<p><strong>${h(plan.name)}</strong></p><p>本轮执行 <strong>${chosen.length}</strong> 条：${chosen.filter(i=>i.test_type==='new').length} 条新需求，${chosen.filter(i=>i.test_type==='regression').length} 条回归。</p><div class="plan-execution-preview">${chosen.map(i=>{const row=preview.find(r=>r.case_id===i.case_id);return `<p><span class="badge gray">${testTypeLabels[i.test_type]}</span> ${h(i.case_snapshot.name)}<span class="cell-subtitle">${h(row?.system_name || planSystemTargets(plan)[i.case_snapshot.system_id]?.name || systemName(i.case_snapshot.system_id))}</span>${row?`<span class="cell-subtitle address-cell">最终起始地址：${h(row.entry_url || '无法开始浏览器操作')}</span>${row.error?`<span class="error-text">将阻塞：${h(row.error)}</span>`:''}`:''}</p>`;}).join('')}</div>${formField('executor','执行记录人','boss')}<p class="notice">${mode==='automated'?'自动化仅执行以上勾选的用例，未配置操作或执行条件不满足时标记为阻塞。':'手工轮次仅包含以上勾选的用例，开始后逐条记录实际结果。'}未选用例不参与本轮，之前的结果会保留。</p>`,async form=>{
    const round=await api('/api/test_plans/'+planId+'/rounds',{mode,scope,executor:form.get('executor'),case_ids:chosen.map(i=>i.case_id),...(mode==='automated'?{script_versions:Object.fromEntries(preview.map(r=>[r.case_id,r.script_version]))}:{})});selectedRound=round.id;planResultFilter='all';planSelectedCases.clear();toast(round.mode==='manual'?'手工轮次已创建，可以逐条记录结果':`已开始自动执行 ${chosen.length} 条所选用例`);
  },mode==='automated'?'开始自动执行':'开始手工测试');
}
function currentPlanRound() {const rounds=planRounds(selectedPlan);return rounds.find(r=>r.id===selectedRound) || rounds.at(-1);}
function manualResult(caseId) {
  const round=currentPlanRound(),item=round?.items.find(i=>i.case_id===caseId);if(!item)return;
  workflowDialog('记录本轮测试结果',`<p><strong>${h(item.case_snapshot.name)}</strong> · ${testTypeLabels[item.test_type]}</p><div class="form-grid">${formField('status','执行结论',['passed','failed','blocked','skipped'].includes(item.status)?item.status:'passed','select',{options:['passed','failed','blocked','skipped'].map(s=>[s,testResultLabels[s]])})}${formField('executor','执行人',item.executor || round.executor)}${formField('note','实际结果 / 问题说明',item.note || '','textarea',{required:false,full:true,hint:'失败、阻塞或跳过时必须说明原因；通过时也可填写实际观察。'})}</div>`,async form=>{
    await api(`/api/test_rounds/${round.id}/results/${caseId}`,{...Object.fromEntries(form),revision:item.revision},'PUT');toast('本轮结果已保存');
  });
}
function showPlanCase(caseId) {
  const plan=entity('test_plans',selectedPlan),item=currentPlanRound()?.items.find(i=>i.case_id===caseId) || plan.items.find(i=>i.case_id===caseId);if(!item)return;
  const c=item.case_snapshot;
  openDetail(c.name,`<div class="detail-meta"><span class="badge purple">${testTypeLabels[item.test_type]}</span><span>计划快照 · R${c.revision}</span></div><h3>前置条件</h3><p class="wf-pre">${h(c.preconditions)}</p><h3>测试数据</h3><p class="wf-pre">${h(c.test_data)}</p>${table(['步骤','操作','预期结果'],c.steps.map((s,i)=>`<tr><td>${i+1}</td><td class="wf-pre">${h(s.action)}</td><td class="wf-pre">${h(s.expected)}</td></tr>`))}${item.history?.length?`<h3>本轮结果修改记录</h3>${item.history.map(v=>`<p>${vResult(v.status)} ${h(v.executor)} · ${timeText(v.at)}<br>${h(v.note)}</p>`).join('')}` : ''}`,'计划用例快照');
}
document.addEventListener('change',event=>{
  if(event.target.id==='version-project'){selectedProject=event.target.value;sessionStorage.setItem('version-project',selectedProject);render();}
  if(event.target.id==='version-round'){selectedRound=event.target.value;savePlanView();render();}
  if(event.target.name==='plan-execution-case'){if(event.target.checked)planSelectedCases.add(event.target.value);else planSelectedCases.delete(event.target.value);render();}
  if(event.target.id==='plan-execution-all'){visiblePlanItems(entity('test_plans',selectedPlan)).forEach(i=>{if(event.target.checked)planSelectedCases.add(i.case_id);else planSelectedCases.delete(i.case_id);});render();}
  if(event.target.id==='plan-test-filter'){planTestFilter=event.target.value;savePlanView();render();}
  if(event.target.id==='plan-system-filter'){planSystemFilter=event.target.value;savePlanView();render();}
  if(event.target.id==='plan-result-filter'){planResultFilter=event.target.value;savePlanView();render();}
  if(event.target.id==='version-select-all')document.querySelectorAll('#plan-case-picker .version-plan-choice:not([hidden]) [name="case_ids"]').forEach(el=>el.checked=event.target.checked);
  if(['plan-picker-system','plan-picker-module','version-select-all'].includes(event.target.id) || event.target.name==='case_ids')updatePlanPicker();
});
document.addEventListener('input',event=>{if(event.target.id==='plan-picker-search')updatePlanPicker();});
document.addEventListener('toggle',event=>{const kind=event.target.dataset?.planDisclosure;if(kind==='history')planHistoryOpen=event.target.open;if(kind==='archive')planArchiveOpen=event.target.open;if(kind)savePlanView();},true);
document.addEventListener('click',async event=>{
  const button=event.target.closest('[data-version]');if(!button || versionBusy)return;
  const {version:action,id}=button.dataset;
  try{
    if(action==='new-project')editProject();
    if(action==='edit-project')editProject(id);
    if(action==='new-release')editRelease(null,id);
    if(action==='edit-release')editRelease(id);
    if(action==='back-project'){selectedProject=id;sessionStorage.setItem('version-project',id);navigate('versions');}
    if(action==='open-release'){selectedRelease=id;sessionStorage.setItem('version-release',id);navigate('release');}
    if(action==='open-plan'){const plan=entity('test_plans',id);if(!plan)throw new Error('测试计划不存在，请刷新后重试');selectedPlan=id;selectedRelease=plan.release_id;selectedProject=plan.project_id;sessionStorage.setItem('version-plan',id);sessionStorage.setItem('version-release',selectedRelease);sessionStorage.setItem('version-project',selectedProject);navigate('plan');}
    if(action==='view-round'){selectedRound=id;savePlanView();render();$('version-round').focus();}
    if(action==='new-plan')createPlan(id);
    if(action==='edit-plan')editPlan(id);
    if(action==='automate-selected' || action==='manual-selected'){versionBusy=true;await createRound(id,action==='automate-selected'?'automated':'manual');}
    if(action==='clear-selection'){planSelectedCases.clear();render();}
    if(action==='picker-clear'){document.querySelectorAll('#plan-case-picker [name="case_ids"]').forEach(el=>el.checked=false);updatePlanPicker();}
    if(['select-failed','select-blocked','select-unsuccessful'].includes(action)){
      const round=currentPlanRound();if(!round)return;
      const statuses=action==='select-failed'?['failed']:action==='select-blocked'?['blocked']:['failed','blocked'];
      planSelectedCases=new Set(round.items.filter(i=>statuses.includes(i.status)).map(i=>i.case_id));
      planSystemFilter=planTestFilter=planResultFilter='all';savePlanView();render();toast(`已勾选当前轮次 ${planSelectedCases.size} 条用例，开始前请核对完整名单`);
    }
    if(action==='manual-result')manualResult(id);
    if(action==='case-snapshot')showPlanCase(id);
    if(action==='cancel-round'){versionBusy=true;await api('/api/test_rounds/'+id+'/cancel',{});await load(true);toast('已请求停止，后续用例将标记为阻塞');}
  }catch(error){toast(error.message,true);}finally{versionBusy=false;}
});
