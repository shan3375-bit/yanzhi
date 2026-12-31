'use strict';
let reviewSelectionId=null;
const reviewChecked=new Set();
function visibleReviewCases(){return filtered(state.db.functional_cases).filter(c=>!reviewFilter || c.review_status===reviewFilter);}
function selectedReviewIds(){return visibleReviewCases().filter(c=>reviewChecked.has(c.id)).map(c=>c.id);}
let reviewDraft=null;
let pendingReviewSelection=null;
let reviewReviewer='boss';
let reviewBusy=false;
let reviewWorkspaceError='';

function editableCaseData(c){return {name:c.name,feature_point:c.feature_point || '',module:c.module,priority:c.priority,preconditions:c.preconditions,test_data:c.test_data,source_excerpt:c.source_excerpt,requirement_id:c.requirement_id || '',steps:c.steps.map(s=>({...s})),confirm_source:false};}
function beginReviewDraft(c){reviewSelectionId=c.id;reviewDraft={id:c.id,revision:c.revision,base:editableCaseData(c),data:editableCaseData(c),dirty:false,comment:''};reviewWorkspaceError='';}
function reviewField(key,label,type='text',extra=''){
  const value=reviewDraft.data[key] || '';
  return `<label class="review-field">${label}${type==='textarea'?`<textarea data-review-field="${key}" ${extra} rows="2">${h(value)}</textarea>`:`<input data-review-field="${key}" value="${h(value)}" ${extra}>`}</label>`;
}
function inlineReviewSteps(){return reviewDraft.data.steps.map((s,i)=>`<div class="inline-review-step"><span>${i+1}</span><label>操作步骤<textarea data-review-step="${i}" data-step-key="action" aria-label="第${i+1}步操作" required rows="3">${h(s.action)}</textarea></label><label>预期结果<textarea data-review-step="${i}" data-step-key="expected" aria-label="第${i+1}步预期" required rows="3">${h(s.expected)}</textarea></label><button type="button" class="text-button" data-rw="remove-step" data-index="${i}" aria-label="删除第${i+1}步">×</button></div>`).join('');}
function renderReviewWorkspace(){
  const all=filtered(state.db.functional_cases),rows=all.filter(c=>!reviewFilter || c.review_status===reviewFilter);
  for(const id of reviewChecked)if(!rows.some(c=>c.id===id))reviewChecked.delete(id);
  if(!rows.length && !reviewDraft?.dirty){reviewDraft=null;reviewSelectionId=null;}
  let current=entity('functional_cases',reviewSelectionId);
  if(!current || (!rows.some(c=>c.id===current.id) && !reviewDraft?.dirty))current=rows[0];
  if(current && (!reviewDraft || reviewDraft.id!==current.id))beginReviewDraft(current);
  if(current && !reviewDraft.dirty && reviewDraft.revision!==current.revision)beginReviewDraft(current);
  const tabs=`<div class="review-toolbar"><div class="review-tabs">${[['pending','待审核'],['approved','已通过'],['rejected','已驳回'],['','全部']].map(([k,t])=>`<button type="button" data-wf="filter" data-id="${k}" class="${reviewFilter===k?'selected':''}">${t} <span>${all.filter(c=>!k || c.review_status===k).length}</span></button>`).join('')}</div><div>${wfButton('批量通过','batch-approve','','primary')}${wfButton('批量驳回','batch-reject')}${wfButton('批量删除','batch-delete','','danger')}<span id="review-selected-count" class="muted">已选 ${selectedReviewIds().length} 条</span></div></div>`;
  const list=`<aside class="review-queue panel"><div class="review-queue-heading"><strong>用例列表 · ${rows.length}</strong><label><input type="checkbox" id="review-select-all" aria-label="选择当前列表全部用例" ${rows.length && rows.every(c=>reviewChecked.has(c.id))?'checked':''}> 全选当前列表</label></div>${rows.map(c=>`<div class="review-queue-item ${current?.id===c.id?'active':''}"><input type="checkbox" name="review-selected" value="${h(c.id)}" ${reviewChecked.has(c.id)?'checked':''} aria-label="选择 ${h(c.name)}"><button type="button" data-rw="select" data-id="${h(c.id)}" ${current?.id===c.id?'aria-current="true"':''}><strong>${h(c.name)}</strong><small>${c.feature_point?h(c.feature_point)+' · ':''}${h(systemName(c.system_id))} · ${h(c.module)}</small><span>${reviewBadge(c)} ${c.source_type==='file_import'?'<span class="queue-source">文件导入</span>':''} <small>R${c.revision}</small></span></button></div>`).join('') || '<p class="review-queue-empty">当前筛选下没有用例</p>'}</aside>`;
  const editor=current?renderInlineReview(current):`<div class="panel review-finished"><span>✓</span><h2>${reviewFilter==='pending'?'当前待审已处理完':'没有此状态的用例'}</h2><p>可以切换状态查看，或继续导入用例。</p>${wfButton('导入用例','import-cases','','primary')}</div>`;
  return heading('用例审核','左侧选择，右侧直接修改；通过后自动进入下一条。',wfButton('导入用例','import-cases'))+filters()+tabs+`<div class="review-workspace">${list}${editor}</div>`;
}
function renderInlineReview(c){
  const d=reviewDraft.data,r=entity('requirements',d.requirement_id),unlinked=!c.requirement_id;
  return `<section class="panel review-editor"><header class="review-editor-heading"><div><span>${reviewBadge(c)} <span class="mono">${h(c.code)} · R${c.revision}</span></span><h2>检查并完善用例</h2></div><span id="review-dirty-state">${reviewDraft.dirty?'有未保存修改':'内容已保存'}</span></header>
  ${pendingReviewSelection?`<div class="review-switch-prompt" role="alert">当前修改尚未保存。<div><button type="button" class="button primary" data-rw="save-switch">保存并切换</button><button type="button" class="button secondary" data-rw="discard-switch">放弃修改并切换</button><button type="button" class="text-button" data-rw="stay">继续编辑</button></div></div>`:''}
  <form id="inline-review-form"><fieldset ${reviewBusy?'disabled':''}><div class="review-editor-body"><div class="review-form-grid">${reviewField('name','用例标题','text','required maxlength="160"')}${reviewField('feature_point','功能点','text','maxlength="80"')}<details class="review-classification"><summary>模块：${h(d.module)} · ${h(d.priority)} <span>修改归属信息</span></summary><div class="review-module-priority">${reviewField('module','模块','text','required maxlength="160"')}<label class="review-field">优先级<select data-review-field="priority">${['P0','P1','P2'].map(p=>`<option ${d.priority===p?'selected':''}>${p}</option>`).join('')}</select></label></div></details></div>
  <details class="review-context"><summary>${r?'需求：'+h(r.name)+' · V'+r.version:'未关联需求 · 可补充关联'} ${c.source_type==='file_import'?' / 文件导入':''}</summary>${unlinked?`<label class="review-field">关联需求（选填）<select data-review-field="requirement_id"><option value="">暂不关联</option>${options(state.db.requirements.filter(req=>req.system_id===c.system_id),d.requirement_id)}</select></label>`:`<p>用例依据 V${c.requirement_version}，当前需求 V${r?.version}</p>`}${r?`<p class="requirement-source">${h(r.content)}</p>`:''}${c.source_type==='file_import'?`<p class="muted">${h(c.import_filename)} · 第 ${c.import_row} 行</p>`:''}${reviewField('source_excerpt','需求依据 / 补充说明','textarea',r?'required':'')}</details>
  ${c.source_stale?`<div class="notice warning">需求已变更，请展开需求原文核对。<label><input type="checkbox" data-review-field="confirm_source" ${d.confirm_source?'checked':''}> 我已确认用例适配当前需求</label></div>`:''}
  <div class="review-steps-heading"><h3>操作步骤与预期</h3><button type="button" class="text-button" data-rw="add-step">＋ 添加步骤</button></div><div id="inline-review-steps">${inlineReviewSteps()}</div><details class="review-context"><summary>前置条件和测试数据</summary><div class="review-form-grid">${reviewField('preconditions','前置条件','textarea')}${reviewField('test_data','测试数据','textarea')}</div></details>
  ${c.review_history.length?`<details class="review-context"><summary>审核历史（${c.review_history.length}）</summary>${c.review_history.map(v=>`<div class="review-history"><strong>${h(v.reviewer)} · ${reviewLabels[v.decision]}</strong><small>R${v.revision} · ${timeText(v.at)}</small><p>${h(v.comment || '无补充意见')}</p></div>`).join('')}</details>`:''}
  <div class="review-signoff"><label>审核人<input id="inline-reviewer" value="${h(reviewReviewer)}" required maxlength="80"></label><label>审核意见 <span class="muted">驳回时必填</span><input id="inline-review-comment" value="${h(reviewDraft.comment)}" maxlength="4000" placeholder="需要补充或修改的内容"></label></div><p id="review-workspace-error" class="review-inline-error" role="alert" ${reviewWorkspaceError?'':'hidden'}>${h(reviewWorkspaceError)}</p></div>
  <footer class="review-editor-footer"><span>修改后需重新审核</span><div>${deleteButton('functional_cases',c.id,'删除用例')}<button type="button" class="button secondary" data-rw="save">${c.review_status==='pending'?'保存修改':'保存并重新提交'}</button>${c.review_status==='pending'?'<button type="button" class="button secondary" data-rw="reject">驳回，下一条</button><button type="button" class="button primary" id="inline-review-approve" data-rw="approve">'+(reviewDraft.dirty?'保存并通过，下一条':'通过，下一条')+'</button>':''}</div></footer></fieldset></form></section>`;
}
function markReviewDirty(){reviewDraft.dirty=JSON.stringify(reviewDraft.data)!==JSON.stringify(reviewDraft.base);if($('review-dirty-state'))$('review-dirty-state').textContent=reviewDraft.dirty?'有未保存修改':'内容已保存';if($('inline-review-approve'))$('inline-review-approve').textContent=reviewDraft.dirty?'保存并通过，下一条':'通过，下一条';}
function requestReviewSelection(id){if(reviewBusy || id===reviewSelectionId)return;if(reviewDraft?.dirty){pendingReviewSelection=id;render();return;}beginReviewDraft(entity('functional_cases',id));render();}
async function saveReviewWorkspace(action){
  if(reviewBusy || !reviewDraft)return;const form=$('inline-review-form');if(!form.reportValidity())return;
  if(action==='reject' && !reviewDraft.comment.trim()){$('inline-review-comment').setCustomValidity('请填写驳回原因');$('inline-review-comment').reportValidity();$('inline-review-comment').setCustomValidity('');return;}
  const draft=reviewDraft,c=entity('functional_cases',draft.id),data={...draft.data,steps:draft.data.steps.map(s=>({...s})),revision_token:draft.revision};
  const queue=filtered(state.db.functional_cases).filter(c=>!reviewFilter || c.review_status===reviewFilter),index=queue.findIndex(c=>c.id===draft.id),next=queue[index+1] || queue[index-1];
  reviewBusy=true;reviewWorkspaceError='';form.querySelector('fieldset').disabled=true;
  try{
    if(action==='approve' || action==='reject')await api('/api/functional_cases/'+draft.id+'/review',{revision:draft.revision,case_data:draft.dirty?data:undefined,decision:action==='approve'?'approved':'rejected',reviewer:reviewReviewer,comment:draft.comment});
    else await api('/api/functional_cases/'+draft.id,data,'PUT');
    const switchId=action==='save-switch'?pendingReviewSelection:null;
    reviewDraft=null;pendingReviewSelection=null;
    reviewSelectionId=switchId || (['approve','reject'].includes(action)?next?.id:draft.id);
    await load(true);toast(action==='approve'?'已通过，已切换下一条':action==='reject'?'已驳回，已切换下一条':'修改已保存，等待审核');
  }catch(error){reviewWorkspaceError=error.message;const el=$('review-workspace-error');if(el){el.hidden=false;el.textContent=error.message;}}
  finally{reviewBusy=false;const fieldset=$('inline-review-form')?.querySelector('fieldset');if(fieldset)fieldset.disabled=false;}
}
document.addEventListener('input',event=>{
  const el=event.target;if(!el.closest('#inline-review-form'))return;
  if(el.id==='inline-reviewer'){reviewReviewer=el.value;return;}
  if(el.id==='inline-review-comment'){reviewDraft.comment=el.value;return;}
  if(el.dataset.reviewField){reviewDraft.data[el.dataset.reviewField]=el.type==='checkbox'?el.checked:el.value;markReviewDirty();}
  if(el.dataset.reviewStep!==undefined){reviewDraft.data.steps[Number(el.dataset.reviewStep)][el.dataset.stepKey]=el.value;markReviewDirty();}
});
document.addEventListener('change',event=>{
  if(event.target.dataset.reviewField==='requirement_id'){const r=entity('requirements',event.target.value);reviewDraft.data.requirement_id=event.target.value;if(r && !reviewDraft.data.source_excerpt)reviewDraft.data.source_excerpt=r.content;markReviewDirty();render();}
});
document.addEventListener('submit',event=>{if(event.target.id==='inline-review-form'){event.preventDefault();saveReviewWorkspace('save');}});
document.addEventListener('click',event=>{
  const button=event.target.closest('[data-rw]');if(!button)return;const action=button.dataset.rw;
  if(action==='select')requestReviewSelection(button.dataset.id);
  if(['save','save-switch','approve','reject'].includes(action))saveReviewWorkspace(action);
  if(action==='discard-switch'){const id=pendingReviewSelection;pendingReviewSelection=null;beginReviewDraft(entity('functional_cases',id));render();}
  if(action==='stay'){pendingReviewSelection=null;render();}
  if(action==='add-step'){reviewDraft.data.steps.push({action:'',expected:''});markReviewDirty();$('inline-review-steps').innerHTML=inlineReviewSteps();}
  if(action==='remove-step'){if(reviewDraft.data.steps.length===1){toast('至少保留一个步骤',true);return;}reviewDraft.data.steps.splice(Number(button.dataset.index),1);markReviewDirty();$('inline-review-steps').innerHTML=inlineReviewSteps();}
});
