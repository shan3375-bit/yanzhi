'use strict';
// 独立需求与人工审核工作流；用户文本均经 h() 转义。
let reviewFilter='pending';
let workflowBusy=false;
const reviewLabels={pending:'待审核',approved:'审核通过',rejected:'已驳回'};
function wfButton(label,action,id='',style='secondary'){
  return `<button type="button" class="button ${style}" data-wf="${action}" data-id="${h(id)}">${h(label)}</button>`;
}
function reviewBadge(c){return badge(c.review_status==='approved'?'passed':c.review_status==='rejected'?'failed':'running',reviewLabels[c.review_status])+(c.source_stale?' <span class="badge orange">需求已变更</span>':'');}
function importSourceBadge(c){return c.source_type==='file_import'?'<span class="badge purple">文件导入</span> ':'';}
function requirementFlow(){return `<div class="requirement-flow">${[['01','录入需求','requirements'],['02','生成草稿','requirements'],['03','人工审核','reviews'],['04','功能用例库','functional']].map(([n,t,r])=>`<button type="button" data-action="go" data-route="${r}"><span>${n}</span>${t}</button>`).join('<i>→</i>')}</div>`;}
function renderRequirements(){return heading('需求中心','录入需求，生成草稿，再由你审核。',wfButton('录入需求','new-requirement','','primary'))+requirementFlow()+'<p class="muted small-text">先自动提取功能点并预览标题，勾选确认后生成待审核草稿；本地规则提取结果需要人工核对。</p>'+filters()+table(['需求 / 模块','所属系统','版本','草稿 / 已通过','操作'],filtered(state.db.requirements).map(r=>{
  const cases=state.db.functional_cases.filter(c=>c.requirement_id===r.id);
  return `<tr><td><strong>${h(r.name)}</strong><span class="cell-subtitle">${h(r.module)}</span></td><td>${h(systemName(r.system_id))}</td><td>V${r.version}</td><td>${cases.filter(c=>c.review_status!=='approved').length} / ${cases.filter(c=>c.review_status==='approved').length}</td><td><div class="row-actions">${wfButton('详情','requirement-detail',r.id)}${wfButton('编辑','edit-requirement',r.id)}${deleteButton('requirements',r.id)}${wfButton('生成草稿','generate',r.id,'primary')}</div></td></tr>`;
}));}
function renderReviews(){return renderReviewWorkspace();}
function renderFunctional(){
  const rows=filtered(state.db.functional_cases).filter(c=>c.review_status==='approved');
  return heading('功能用例库','维护已审核用例和页面操作配置；选例、执行及历史报告统一在测试计划中查看。',wfButton('导入用例','import-cases')+wfButton('去审核','go-reviews','','primary'))+filters()+table(['功能用例 / 编号','所属系统 / 模块','优先级','页面操作配置','操作'],rows.map(c=>`<tr><td>${importSourceBadge(c)}<strong>${h(c.name)}</strong><span class="cell-subtitle">${h(c.feature_point || '功能点未填写')}</span><span class="cell-subtitle mono">${h(c.code)}</span></td><td>${h(systemName(c.system_id))}<span class="cell-subtitle">${h(c.module)}</span></td><td>${priority(c.priority)}</td><td>${automationConfigStatus(c)}</td><td><div class="row-actions">${wfButton('详情','functional-detail',c.id)}${wfButton('编辑','edit-functional',c.id)}${deleteButton('functional_cases',c.id)}${automationButtons(c)}</div></td></tr>`),'可以导入已有用例或从需求生成草稿，审核通过后进入此库。');
}
function workflowDialog(title,body,onSubmit,submitLabel='保存',submitStyle='primary'){
  if(state.serviceCompatible!==true){toast(SERVICE_UPDATE_MESSAGE,true);return;}
  $('detail-dialog').close();
  document.getElementById('workflow-dialog')?.remove();
  const dialog=document.createElement('dialog');dialog.id='workflow-dialog';dialog.className='editor-dialog';
  dialog.innerHTML=`<form id="workflow-form"><div class="dialog-header"><div><span class="eyebrow">工作台操作</span><h2>${h(title)}</h2></div><button type="button" class="icon-button" data-close="workflow-dialog" aria-label="关闭">×</button></div><div class="dialog-body">${body}<p id="workflow-error" class="form-error" role="alert" hidden></p></div><div class="dialog-footer"><button type="button" class="button secondary" data-close="workflow-dialog">取消</button><button class="button ${h(submitStyle)}" type="submit">${h(submitLabel)}</button></div></form>`;
  document.body.append(dialog);
  dialog.querySelector('form').onsubmit=async event=>{
    event.preventDefault();const button=event.submitter;button.disabled=true;
    try{await onSubmit(new FormData(event.target));await load(true);dialog.close();}catch(error){$('workflow-error').textContent=error.message;$('workflow-error').hidden=false;}finally{button.disabled=false;}
  };dialog.showModal();
}
function editRequirement(id){
  if(!requireSystems())return;
  const r=id?entity('requirements',id):{};
  workflowDialog(id?'编辑需求 · 保存后重新审核':'录入需求',`<div class="form-grid">${formField('name','需求标题',r.name || '')}${formField('system_id','所属系统',r.system_id || state.db.systems[0]?.id,'select',{options:state.db.systems.map(s=>[s.id,s.name])})}${formField('module','测试模块',r.module || '')}${formField('content','需求正文',r.content || '','textarea',{full:true,hint:'建议按业务规则逐行描述输入、操作、结果及边界。'})}</div>${id?'<p class="notice warning">修改需求会增加版本号，并将关联功能用例标记为来源过期、重新待审；历史审核记录保留。</p>':''}`,async form=>{
    await api('/api/requirements'+(id?'/'+id:''),Object.fromEntries(form),id?'PUT':'POST');toast('需求已保存');
  });
}
function requirementDetail(id){
  const r=entity('requirements',id),cases=state.db.functional_cases.filter(c=>c.requirement_id===id);
  openDetail(r.name,`<div class="detail-meta"><span class="badge purple">V${r.version}</span><span>${h(systemName(r.system_id))} / ${h(r.module)}</span></div><h3>需求原文</h3><p class="wf-pre requirement-source">${h(r.content)}</p><div class="row-actions">${wfButton('编辑需求','edit-requirement',id)}${deleteButton('requirements',id,'删除需求')}${wfButton('生成待审核草稿','generate',id,'primary')}</div><p class="notice">本地结构化规则：识别功能点、字段和操作规则，生成前可修改功能点与标题；复杂语义和缺失规则需人工核对。每次生成新批次，已有用例保留。</p><h3>此需求的功能用例（${cases.length}）</h3>${cases.map(c=>`<div class="wf-related">${wfButton(c.name,'functional-detail',c.id)}${reviewBadge(c)}<span>需求 V${c.requirement_version} · R${c.revision}</span></div>`).join('') || '<p class="muted">尚未生成。</p>'}`,'需求详情');
}
function functionalDetail(id){
  const c=entity('functional_cases',id),r=entity('requirements',c.requirement_id);
  openDetail(c.name,`<div class="detail-meta">${reviewBadge(c)}<span class="mono">${h(c.code)}</span><span>R${c.revision} · ${h(c.module)}</span></div><p>功能点：${h(c.feature_point || '未填写')}</p><p>${r?`来源：${h(r.name)} · 用例基于 V${c.requirement_version}，当前需求 V${r.version}`:'文件导入 · 未关联需求，可在编辑时补充'}</p>${c.source_type==='file_import'?`<p class="notice">文件导入：${h(c.import_filename)} · 第 ${c.import_row} 行 · 批次 ${h(c.import_batch_id)}。导入时为待审核状态。</p>`:''}<blockquote class="requirement-source">${h(c.source_excerpt)}</blockquote><h3>前置条件</h3><p class="wf-pre">${h(c.preconditions)}</p><h3>测试数据</h3><p class="wf-pre">${h(c.test_data)}</p>${table(['步骤','操作','可观察预期'],c.steps.map((s,i)=>`<tr><td>${i+1}</td><td class="wf-pre">${h(s.action)}</td><td class="wf-pre">${h(s.expected)}</td></tr>`))}<p class="muted">实际结果：${h(c.actual_result || '未填写')} · 测试结论：${h(c.conclusion || '未填写')}（审核不会产生执行结果）</p><div class="row-actions">${wfButton('编辑用例','edit-functional',id)}${deleteButton('functional_cases',id,'删除用例')}${c.review_status==='pending'?wfButton('审核通过','approve',id,'primary')+wfButton('驳回','reject',id):''}</div>${automationSummary(c)}<h3>审核历史</h3>${c.review_history.map(v=>`<div class="review-history"><strong>${h(v.reviewer)} · ${reviewLabels[v.decision]}</strong><small>R${v.revision} · 需求 V${v.requirement_version} · ${timeText(v.at)}</small><p>${h(v.comment || '无补充意见')}</p></div>`).join('') || '<p class="muted">尚无审核记录。</p>'}`,'功能用例详情');
}
function editFunctional(id){
  const c=entity('functional_cases',id);
  const stepFields=s=>`<div class="wf-step"><label>操作<textarea name="step_action" required rows="2">${h(s.action)}</textarea></label><label>可观察预期<textarea name="step_expected" required rows="2">${h(s.expected)}</textarea></label><button type="button" class="text-button" data-wf="remove-step">删除此步</button></div>`;
  workflowDialog('编辑功能用例 · 保存后待审核',`<div class="form-grid">${!c.requirement_id?formField('requirement_id','关联需求（选填）','','select',{required:false,full:true,options:[['','暂不关联'],...state.db.requirements.filter(r=>r.system_id===c.system_id).map(r=>[r.id,r.name])]}):''}${formField('name','用例标题',c.name)}${formField('feature_point','功能点',c.feature_point || '', 'text',{required:false})}${formField('module','测试模块',c.module)}${formField('priority','优先级',c.priority,'select',{options:['P0','P1','P2'].map(v=>[v,v])})}${formField('preconditions','前置条件',c.preconditions,'textarea',{full:true})}${formField('test_data','测试数据',c.test_data,'textarea',{full:true})}${formField('source_excerpt','需求依据 / 补充说明',c.source_excerpt,'textarea',{full:true,required:Boolean(c.requirement_id)})}</div><h3>操作步骤与预期结果</h3><div id="wf-steps">${c.steps.map(stepFields).join('')}</div>${wfButton('新增步骤','add-step')}<p class="notice">保存将产生新修订，已有审核结论保留在历史中，当前状态恢复待审核。</p>${c.source_stale?'<label class="checkbox"><input type="checkbox" name="confirm_source" required><span>我已核对当前需求版本，并确认此用例已完成适配。</span></label>':''}`,async form=>{
    const data=Object.fromEntries(form);delete data.step_action;delete data.step_expected;
    data.confirm_source=form.has('confirm_source');data.revision_token=c.revision;if(data.requirement_id && !data.source_excerpt)data.source_excerpt=entity('requirements',data.requirement_id).content;
    data.steps=form.getAll('step_action').map((a,i)=>({action:a,expected:form.getAll('step_expected')[i]}));
    await api('/api/functional_cases/'+id,data,'PUT');toast('用例已保存，等待重新审核');
  },'保存并提交待审');
}
function reviewSelected(ids,decision){
  if(!ids.length){toast('请先选择待审核用例',true);return;}
  if(ids.some(id=>entity('functional_cases',id).review_status!=='pending')){toast('批量审核仅支持待审核用例，请切换待审核状态后选择',true);return;}
  const items=ids.map(id=>({id,revision:entity('functional_cases',id).revision}));
  workflowDialog(`${decision==='approved'?'通过':'驳回'} ${ids.length} 条功能用例`,`<p>审核对象：${ids.map(id=>h(entity('functional_cases',id).name)).join('；')}</p><div class="form-grid">${formField('reviewer','审核人','boss')}${formField('comment','审核意见','','textarea',{required:decision==='rejected',full:true,hint:decision==='rejected'?'驳回必须填写修改原因。':'请先核对步骤、数据、预期和需求覆盖。'})}</div><p class="muted">当前为本地演示，审核人名称为手动填写。</p>`,async form=>{
    await api('/api/reviews',{items,decision,reviewer:form.get('reviewer'),comment:form.get('comment')});toast(decision==='approved'?'审核通过，已进入功能用例库':'已驳回，可编辑后重新提交');
  },decision==='approved'?'确认通过':'确认驳回');
}
document.addEventListener('change',event=>{
  const el=event.target;
  if(el.id==='review-select-all')document.querySelectorAll('[name="review-selected"]').forEach(box=>{box.checked=el.checked;if(el.checked)reviewChecked.add(box.value);else reviewChecked.delete(box.value);});
  if(el.name==='review-selected'){if(el.checked)reviewChecked.add(el.value);else reviewChecked.delete(el.value);}
  if(el.id==='review-select-all' || el.name==='review-selected'){
    const boxes=[...document.querySelectorAll('[name="review-selected"]')],count=boxes.filter(b=>b.checked).length,all=$('review-select-all');
    all.checked=boxes.length>0 && count===boxes.length;all.indeterminate=count>0 && count<boxes.length;
    $('review-selected-count').textContent=`已选 ${count} 条`;
  }
  if(el.id==='generation-select-all')document.querySelectorAll('[name="generation-selected"]').forEach(box=>box.checked=el.checked);
});

async function confirmBatchCaseDeletion(){
  const ids=selectedReviewIds();if(!ids.length){toast('请先选择要删除的用例',true);return;}
  const preview=await api('/api/functional_cases/batch-deletion-preview',{ids});
  if(!preview.can_delete){openDetail('暂不能批量删除',`<p class="notice warning">整批不会删除，请先处理以下关联。</p>${table(['所选用例','关联记录','处理方式'],preview.blockers.map(b=>`<tr><td>${h(b.case_name)}</td><td>${h(b.name)}</td><td>${h(b.reason)}</td></tr>`))}`,'批量删除检查');return;}
  workflowDialog(`批量删除 ${ids.length} 条用例`,`<p class="notice warning">将删除所选用例及其页面操作配置、独立报告和截图，无法在页面撤销。未选用例保留。</p><p>${h(Object.entries(preview.counts).map(([key,n])=>`${n} 条${recordLabels[key] || key}`).join('、'))}</p><ol>${preview.items.map(c=>`<li>${h(c.name)}</li>`).join('')}</ol>`,async()=>{
    if(reviewDraft?.dirty)throw new Error('当前修改尚未保存，请先取消删除并保存修改');
    const result=await api('/api/functional_cases/batch-delete',{ids,confirmation_token:preview.confirmation_token});
    if(ids.includes(reviewSelectionId)){reviewSelectionId=null;reviewDraft=null;pendingReviewSelection=null;}
    reviewChecked.clear();toast(result.warnings.length?result.warnings.join('；'):`已删除 ${ids.length} 条用例`,result.warnings.length>0);
  },'确认批量删除','danger');
}

async function previewGeneratedCases(id){
  const r=entity('requirements',id),analysis=await api('/api/requirements/'+id+'/analysis',{version:r.version});
  workflowDialog('核对功能点与用例标题',`<p class="notice">${h(analysis.notice)} 此次生成新批次，已有用例继续保留。</p><p>需求：${h(r.name)} · V${analysis.version} · 提取 ${new Set(analysis.candidates.map(c=>c.feature_point)).size} 个功能点 / ${analysis.candidates.length} 条候选用例</p><label class="generation-selection"><input type="checkbox" id="generation-select-all" checked>全选候选用例</label><div class="generation-candidates">${analysis.candidates.map((c,i)=>`<section class="generation-candidate"><label class="generation-selection"><input type="checkbox" name="generation-selected" value="${i}" checked>候选 ${i+1}${c.needs_confirmation?' · 含待确认规则':''}</label><div class="form-grid"><label>功能点<input name="generation-feature-${i}" maxlength="80" value="${h(c.feature_point)}"></label><label>用例标题<textarea name="generation-name-${i}" maxlength="160" rows="2">${h(c.name)}</textarea></label></div><details><summary>查看步骤、预期与需求依据</summary><p class="wf-pre">操作：${h(c.steps[0].action)}</p><p class="wf-pre">预期：${h(c.steps[0].expected)}</p><blockquote class="requirement-source">${h(c.source_excerpt)}</blockquote></details></section>`).join('')}</div>`,async form=>{
    const items=form.getAll('generation-selected').map(v=>{const i=Number(v);return {candidate_id:analysis.candidates[i].candidate_id,feature_point:form.get('generation-feature-'+i),name:form.get('generation-name-'+i)};});
    if(!items.length)throw new Error('请至少选择一条候选用例');
    const result=await api('/api/requirements/'+id+'/generate',{version:analysis.version,items});
    reviewFilter='pending';reviewChecked.clear();reviewDraft=null;reviewSelectionId=null;state.route='reviews';state.q='';state.system='';history.replaceState(null,'','#reviews');
    toast(`已生成 ${result.cases.length} 条待审核用例`);
  },'生成待审核用例');
}
document.addEventListener('click',async event=>{
  const button=event.target.closest('[data-wf]');if(!button)return;
  const {wf:action,id}=button.dataset;
  try{
    if(action.startsWith('batch-') && reviewDraft?.dirty){toast('请先保存当前修改，再进行批量操作',true);return;}
    if(action==='go-requirements')navigate('requirements');
    if(action==='go-reviews')navigate('reviews');
    if(action==='new-requirement')editRequirement();
    if(action==='edit-requirement')editRequirement(id);
    if(action==='requirement-detail')requirementDetail(id);
    if(action==='functional-detail')functionalDetail(id);
    if(action==='edit-functional')editFunctional(id);
    if(action==='filter'){reviewFilter=id;reviewChecked.clear();render();}
    if(action==='approve' || action==='reject')reviewSelected([id],action==='approve'?'approved':'rejected');
    if(action==='batch-approve' || action==='batch-reject')reviewSelected(selectedReviewIds(),action==='batch-approve'?'approved':'rejected');
    if(action==='batch-delete')await confirmBatchCaseDeletion();
    if(action==='add-step')$('wf-steps').insertAdjacentHTML('beforeend','<div class="wf-step"><label>操作<textarea name="step_action" required rows="2"></textarea></label><label>可观察预期<textarea name="step_expected" required rows="2"></textarea></label><button type="button" class="text-button" data-wf="remove-step">删除此步</button></div>');
    if(action==='remove-step')button.closest('.wf-step').remove();
    if(action==='generate'){
      if(workflowBusy)return;workflowBusy=true;button.disabled=true;
      try{await previewGeneratedCases(id);}finally{workflowBusy=false;button.disabled=false;}
    }
  }catch(error){toast(error.message,true);}
});
