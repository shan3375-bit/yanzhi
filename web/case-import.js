'use strict';
const importFields=['用例标题','测试模块','优先级','前置条件','测试数据','需求依据','操作步骤','预期结果'];
let importSession=null;
let importTimer=null;
function freshImportSession(){return {system_id:state.system || state.db.systems[0]?.id || '',requirement_id:'',rows:[],raw:null,mapping:{},sequence:0,result:null,busy:false,removed:[],error:'',filename:''};}
function startCaseImport(){if(!importSession || (!importSession.rows.length && !importSession.raw))importSession=freshImportSession();navigate('imports');}
function importPayload(){const s=importSession,r=entity('requirements',s.requirement_id);return {filename:s.filename,system_id:s.system_id,requirement_id:s.requirement_id,requirement_version:r?.version,rows:s.rows};}
function importCell(row,field,rows=2){return `<textarea aria-label="第${row.row}行${field}" data-import-row="${row.row}" data-import-field="${field}" rows="${rows}">${h(row.fields[field])}</textarea>`;}
function renderImportPage(){
  if(!state.db.systems.length)return heading('导入用例','请先新增所属系统，再导入已有用例。')+'<div class="panel version-welcome"><h2>先准备所属系统</h2><p>用例需要归属一个系统，测试时才能使用对应地址。</p><a class="button primary" href="#systems">进入系统管理</a></div>';
  if(!importSession)importSession=freshImportSession();const s=importSession;
  return heading('导入用例','上传表格，直接检查修改，提交后由人工审核。',`<a class="button secondary" href="/api/functional_cases/import/template.xlsx" download="功能用例导入模板.xlsx">下载模板</a>${wfButton('返回用例库','go-functional')}`)+
    `<div class="import-page"><div class="import-settings panel"><label>所属系统<select id="import-system">${options(state.db.systems,s.system_id)}</select></label><label>关联需求 <span class="muted">选填，可稍后补充</span><select id="import-requirement"><option value="">暂不关联需求</option>${options(state.db.requirements.filter(r=>r.system_id===s.system_id),s.requirement_id)}</select></label><p>所有用例先待审，通过后入库。</p></div>
    <label class="import-drop ${s.rows.length?'compact':''}" id="import-drop"><span class="import-upload-icon">↑</span><strong>${s.busy?'正在读取表格…':s.filename?h(s.filename):'点击选择，或将表格拖到这里'}</strong><span>${s.filename?'重新选择文件会替换当前导入草稿':'支持 Excel .xlsx 和 CSV · 最大 1MB / 200 条 · 不必先套模板'}</span><input type="file" id="import-file" accept=".xlsx,.csv" aria-label="选择用例文件" ${s.busy?'disabled':''}></label>
    <div id="import-page-error" role="alert" ${s.error?'':'hidden'} class="notice warning">${h(s.error)}</div>
    ${s.raw?`<details class="import-mapping panel"><summary>已识别 ${Object.values(s.mapping).filter(Boolean).length} 个字段 · 调整列对应</summary><div class="mapping-grid">${importFields.map(field=>`<label>${field}${['用例标题','操作步骤','预期结果'].includes(field)?' *':''}<select data-import-map="${field}"><option value="">${['用例标题','操作步骤','预期结果'].includes(field)?'请选择对应列':'不使用此列'}</option>${s.raw.columns.map(c=>`<option value="${h(c.id)}" ${s.mapping[field]===c.id?'selected':''}>${h(c.name)}</option>`).join('')}</select></label>`).join('')}</div><p class="muted">未选择的列不会导入。重新应用列对应会替换下方表格中的修改。</p><button type="button" class="button secondary" data-import-action="remap">应用列对应</button></details>`:''}
    ${s.rows.length?`<div class="import-edit-heading"><h2>检查用例 <span>${s.rows.length} 条</span></h2><span>可直接修改单元格；多步操作与预期按行对应。</span>${s.removed.length?'<button type="button" class="text-button" data-import-action="restore">恢复移除的行</button>':''}</div><div class="panel import-editor-table"><div class="table-scroll"><table><thead><tr><th>文件行</th><th>用例标题 / 校验</th><th>模块 / 优先级</th><th>操作步骤</th><th>预期结果</th><th>操作</th></tr></thead><tbody>${s.rows.map(row=>`<tr data-import-editor="${row.row}"><td>${row.row}</td><td>${importCell(row,'用例标题')}<p class="import-row-error" data-import-error="${row.row}"></p><details><summary>前置条件、数据与依据</summary><label>前置条件${importCell(row,'前置条件')}</label><label>测试数据${importCell(row,'测试数据')}</label><label>需求依据${importCell(row,'需求依据')}</label></details></td><td>${importCell(row,'测试模块',1)}<select aria-label="第${row.row}行优先级" data-import-row="${row.row}" data-import-field="优先级">${[...new Set([row.fields['优先级'] || 'P1','P0','P1','P2'])].map(p=>`<option ${p===(row.fields['优先级'] || 'P1')?'selected':''}>${h(p)}</option>`).join('')}</select></td><td>${importCell(row,'操作步骤',4)}</td><td>${importCell(row,'预期结果',4)}</td><td><button type="button" class="text-button" data-import-action="remove" data-row="${row.row}">移除此行</button></td></tr>`).join('')}</tbody></table></div></div>`:`<div class="import-start-hint">${s.removed.length?'<button type="button" class="button secondary" data-import-action="restore">恢复移除的行</button><br>':''}<strong>已有自己的表格也可以直接上传</strong><p>自动识别“用例名称 / 标题”“测试步骤 / 操作步骤”“预期 / 预期结果”等常用列名。识别不准确时，可调整列对应。</p><a href="/api/functional_cases/import/template.csv" download="功能用例导入模板.csv">下载 CSV 模板</a></div>`}
    <div class="import-submitbar"><div id="import-validation-status">${s.rows.length?'正在校验…':'选择文件后在表格中检查，无需先创建需求。'}</div><button type="button" id="import-submit" class="button primary" data-import-action="submit" disabled>提交 ${s.rows.length || ''} 条待审核</button></div></div>`;
}
function showImportValidation(){
  const s=importSession;if(state.route!=='imports' || !$('import-validation-status'))return;
  const result=s.result;
  $('import-validation-status').textContent=s.busy?'正在提交…':!s.rows.length?'选择文件后在表格中检查，无需先创建需求。':!result?'正在校验…':result.can_import?`${result.total} 条校验通过 · 提交后全部待审核`:`${result.errors.length} 条需要修改 · 在对应行直接修正`;
  $('import-submit').disabled=s.busy || !result?.can_import;
  document.querySelectorAll('[data-import-error]').forEach(el=>{const error=result?.errors.find(e=>e.row===Number(el.dataset.importError));el.textContent=error?.message || '';el.closest('tr').classList.toggle('invalid',Boolean(error));});
  $('import-page-error').textContent=s.error;$('import-page-error').hidden=!s.error;
}
function queueImportValidation(){
  clearTimeout(importTimer);const s=importSession;s.result=null;s.error='';s.sequence++;showImportValidation();
  if(!s.rows.length)return;
  const sequence=s.sequence;importTimer=setTimeout(async()=>{
    try{const result=await api('/api/functional_cases/import/preview',importPayload());if(importSession===s && sequence===s.sequence){s.result=result;showImportValidation();}}
    catch(error){if(importSession===s && sequence===s.sequence){s.error=error.message;s.result=null;showImportValidation();$('import-validation-status')?.replaceChildren(document.createTextNode('校验未完成，请处理上方提示。'));}}
  },350);
}
function applyImportMapping(){
  const s=importSession;if(!s.raw)return;
  s.rows=s.raw.rows.map(row=>({row:row.row,fields:Object.fromEntries(importFields.map(field=>[field,s.mapping[field]!==''?row.values[Number(s.mapping[field])] || '':'']))}));
  s.removed=[];render();queueImportValidation();
}
async function readImportFile(file){
  if(!file)return;const s=importSession;
  if(file.size>1024*1024 || !/\.(xlsx|csv)$/i.test(file.name)){s.error='请选择不超过1MB的 .xlsx 或 .csv 文件';showImportValidation();return;}
  clearTimeout(importTimer);s.busy=true;s.sequence++;const sequence=s.sequence;render();
  try{
    const file_base64=await new Promise((resolve,reject)=>{const reader=new FileReader();reader.onload=()=>resolve(reader.result.split(',')[1]);reader.onerror=()=>reject(new Error('文件读取失败，请重新选择'));reader.readAsDataURL(file);});
    const raw=await api('/api/functional_cases/import/parse',{filename:file.name,file_base64});
    if(importSession!==s || sequence!==s.sequence)return;
    s.raw=raw;s.filename=raw.filename;s.mapping=raw.mapping;s.busy=false;s.error='';applyImportMapping();
  }catch(error){if(importSession===s){s.busy=false;s.error=error.message;render();showImportValidation();}}
}
async function submitImportDraft(){
  const s=importSession;if(s.busy || !s.result?.can_import)return;
  s.busy=true;showImportValidation();
  try{const result=await api('/api/functional_cases/import',importPayload());s.rows=[];s.raw=null;reviewFilter='pending';reviewDraft=null;await load(true);reviewSelectionId=result.cases[0].id;navigate('reviews');toast(`已提交 ${result.count} 条待审核，可以在右侧直接修改并审核`);}
  catch(error){s.error=error.message;s.result=null;showImportValidation();}
  finally{s.busy=false;showImportValidation();}
}
document.addEventListener('click',event=>{
  if(event.target.closest('[data-wf="import-cases"]'))startCaseImport();
  const button=event.target.closest('[data-import-action]');if(!button)return;const s=importSession;
  if(button.dataset.importAction==='remap'){document.querySelectorAll('[data-import-map]').forEach(el=>s.mapping[el.dataset.importMap]=el.value);applyImportMapping();}
  if(button.dataset.importAction==='remove'){const index=s.rows.findIndex(r=>r.row===Number(button.dataset.row));s.removed.push(s.rows.splice(index,1)[0]);render();queueImportValidation();}
  if(button.dataset.importAction==='restore'){s.rows.push(...s.removed);s.rows.sort((a,b)=>a.row-b.row);s.removed=[];render();queueImportValidation();}
  if(button.dataset.importAction==='submit')submitImportDraft();
});
document.addEventListener('input',event=>{if(event.target.matches('[data-import-field]')){const row=importSession.rows.find(r=>r.row===Number(event.target.dataset.importRow));row.fields[event.target.dataset.importField]=event.target.value;queueImportValidation();}});
document.addEventListener('change',event=>{
  if(event.target.id==='import-file')readImportFile(event.target.files[0]);
  if(event.target.id==='import-system'){importSession.system_id=event.target.value;importSession.requirement_id='';render();queueImportValidation();}
  if(event.target.id==='import-requirement'){importSession.requirement_id=event.target.value;queueImportValidation();}
});
document.addEventListener('dragover',event=>{if(event.target.closest('#import-drop')){event.preventDefault();event.target.closest('#import-drop').classList.add('dragging');}});
document.addEventListener('dragleave',event=>event.target.closest('#import-drop')?.classList.remove('dragging'));
document.addEventListener('drop',event=>{if(event.target.closest('#import-drop')){event.preventDefault();readImportFile(event.dataTransfer.files[0]);}});
