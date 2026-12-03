import * as ui from '../core/ui.js';
const {escape: e, icon} = ui;

export async function renderResource(ctx, module, extras = {}) {
  let offset = 0, query = '', status = '', page = {items:[],total:0};
  const limit = 20;
  const itemLabel = module.item_label || module.title.replace('管理','');
  ctx.content.innerHTML = ui.pageHeader(module.title, module.description,
    module.can_create ? `<button class="button primary" id="create-record">${icon('plus')}新建${e(itemLabel)}</button>` : '') +
    `<section class="panel"><div class="table-toolbar"><div class="table-title"><h2>全部记录</h2><span class="count-pill" id="record-count">—</span></div><div class="table-controls">${module.kind==='tasks'?'<select id="task-status" aria-label="筛选任务状态"><option value="">全部状态</option><option value="queued">等待执行</option><option value="running">执行中</option><option value="succeeded">已完成</option><option value="failed">失败</option></select>':''}<label class="search-field">${icon('search')}<input id="table-search" type="search" placeholder="搜索当前页…" aria-label="搜索当前页"></label><button class="icon-button" id="reload-records" aria-label="刷新列表">${icon('refresh')}</button></div></div><div class="table-scroll"><table><thead><tr>${module.columns.map(column=>`<th>${e(column.label)}</th>`).join('')}<th class="actions-col">操作</th></tr></thead><tbody id="rows"></tbody></table></div><div id="empty-state"></div><div class="table-footer"><span id="page-summary"></span><div class="pagination"><button class="button secondary small" id="prev-page">上一页</button><span id="page-number"></span><button class="button secondary small" id="next-page">下一页</button></div></div></section>`;
  const panel = ctx.content;
  const refresh = async () => {
    panel.querySelector('#reload-records').disabled = true;
    try {
      page = await ctx.api.request(`${module.endpoint}?offset=${offset}&limit=${limit}${status?'&status='+encodeURIComponent(status):''}`);
      draw();
    } finally { panel.querySelector('#reload-records').disabled = false; }
  };
  const act = callback => async (...args) => { try { await callback(...args); } catch(error) { ui.toast(error.message, true); } };
  const draw = () => {
    const rows = page.items.filter(row => !query || JSON.stringify(row).toLocaleLowerCase().includes(query.toLocaleLowerCase()));
    panel.querySelector('#record-count').textContent = page.total;
    panel.querySelector('#rows').innerHTML = rows.map((row,index)=>`<tr>${module.columns.map(column=>`<td>${column.key==='is_active'?`<span class="badge ${row.is_active?'positive':'neutral'}">${row.is_active?'已启用':'已停用'}</span>`:column.key==='is_superuser'?`<span class="${row.is_superuser?'admin-label':'muted'}">${row.is_superuser?'超级管理员':'普通用户'}</span>`:ui.format(row[column.key],column.format)}</td>`).join('')}<td class="row-actions"><div>${extras.actions?extras.actions(row):''}${(module.detail_actions||[]).map((action,actionIndex)=>`<button class="text-button" data-extra-row="${index}" data-extra-action="${actionIndex}">${e(action.label)}</button>`).join('')}${module.can_edit?`<button class="text-button" data-edit="${index}">编辑</button>`:''}${module.can_delete && !row.is_superuser?`<button class="text-button destructive" data-delete="${index}">删除</button>`:''}${!module.can_edit&&!module.can_delete?'<button class="text-button" data-detail="'+index+'">详情</button>':''}</div></td></tr>`).join('');
    panel.querySelector('#empty-state').innerHTML = rows.length ? '' : ui.empty(query?'未找到匹配记录':'暂无记录',query?'请更换关键词，搜索仅覆盖当前页。':'数据会显示在这里。');
    panel.querySelector('#page-summary').textContent = page.total ? `共 ${page.total} 条 · 当前 ${offset+1}–${Math.min(offset+limit,page.total)} 条${query?' · 筛选 '+rows.length+' 条':''}` : '共 0 条记录';
    panel.querySelector('#page-number').textContent = `${Math.floor(offset/limit)+1} / ${Math.max(1,Math.ceil(page.total/limit))}`;
    panel.querySelector('#prev-page').disabled = offset === 0;
    panel.querySelector('#next-page').disabled = offset + limit >= page.total;
    panel.querySelectorAll('[data-edit]').forEach(button => button.onclick = act(()=>edit(rows[Number(button.dataset.edit)])));
    panel.querySelectorAll('[data-delete]').forEach(button => button.onclick = ()=>remove(rows[Number(button.dataset.delete)]));
    panel.querySelectorAll('[data-detail]').forEach(button => button.onclick = ()=>ui.showDetails('记录详情', rows[Number(button.dataset.detail)]));
    panel.querySelectorAll('[data-extra-action]').forEach(button => button.onclick = act(async()=>{
      const action=module.detail_actions[Number(button.dataset.extraAction)];
      const row=rows[Number(button.dataset.extraRow)];
      try {
        const result=await ctx.api.request(action.path.replaceAll('{id}',encodeURIComponent(String(row.id))));
        ui.showDetails(action.label,result);
      } catch(error) {
        if(error.status===404) ui.toast(action.not_found_message,true);
        else throw error;
      }
    }));
    if(extras.bind) extras.bind(panel, rows, refresh);
  };
  const edit = async (row = null) => {
    const fields = module.fields.filter(field => row ? !field.create_only : !field.edit_only);
    const catalog = fields.some(field=>field.kind==='permissions') ? (await ctx.api.request('/permissions')).items : [];
    const known = [...new Set([...catalog,
      ...ctx.manifest.modules.flatMap(item=>[item.read_permission,item.write_permission]).filter(Boolean),
      ...(row?.permissions || [])])];
    const body = fields.map(field => {
      const value = row?.[field.key] ?? (field.kind === 'boolean' ? true : '');
      const isPassword = field.kind==='password';
      const required = field.required && !(row && isPassword);
      if (field.kind === 'permissions') return `<fieldset class="permission-field"><legend>${e(field.label)}</legend><div class="checkbox-grid">${known.map(code=>`<label class="check-option"><input type="checkbox" name="permissions" value="${e(code)}" ${row?.permissions?.includes(code)?'checked':''}><span>${e(code)}</span></label>`).join('')}</div><label class="field"><span>自定义权限代码（每行一个，可选）</span><textarea name="custom_permissions" rows="2" placeholder="reports:read"></textarea></label></fieldset>`;
      if (field.kind === 'boolean') return `<label class="check-option"><input type="checkbox" name="${e(field.key)}" ${value?'checked':''} ${row?.is_superuser?'disabled':''}><span>${e(field.label)}</span></label>`;
      const attrs = `${required?'required':''} ${field.minimum!==null?'min="'+field.minimum+'"':''} ${field.maximum!==null?'max="'+field.maximum+'"':''} ${field.max_length!==null?'maxlength="'+field.max_length+'"':''} ${field.min_length!==null?'minlength="'+field.min_length+'"':''}`;
      return `<label class="field"><span>${e(field.label)}${required?'<b>*</b>':''}</span>${field.kind==='textarea'?`<textarea name="${e(field.key)}" ${attrs}>${e(value)}</textarea>`:`<input name="${e(field.key)}" type="${field.kind==='number'?'number':isPassword?'password':'text'}" value="${isPassword?'':e(value)}" ${attrs} ${field.kind==='number'?'step="1"':''} autocomplete="${isPassword?'new-password':'off'}">`}${field.help?'<small>'+e(field.help)+'</small>':''}</label>`;
    }).join('');
    ui.openDialog({title:row?`编辑${itemLabel}`:`新建${itemLabel}`,description:row?'仅保存本次修改的业务字段。':'填写信息，保存后即可使用。',body,onSubmit:async data=>{
      const values = {};
      for(const field of fields) {
        if(field.kind==='permissions') values[field.key] = [...new Set([...data.getAll('permissions'),...String(data.get('custom_permissions')||'').split(/[\n,，]/).map(item=>item.trim()).filter(Boolean)])];
        else if(field.kind==='boolean') { if(!row?.is_superuser) values[field.key] = data.has(field.key); }
        else if(field.kind==='number') values[field.key] = Number(data.get(field.key));
        else if(!(row && field.kind==='password' && !data.get(field.key))) values[field.key] = String(data.get(field.key)||'');
      }
      await ctx.api.request(row?`${module.endpoint}/${encodeURIComponent(row.id)}`:module.endpoint,{method:row?module.edit_method:'POST',body:values});
      ui.toast(row?'更改已保存':'创建成功');
      if(offset && !row) offset=0;
      await refresh();
    }});
  };
  const remove = row => ui.openDialog({title:'确认删除记录',description:'此操作无法撤销。',body:`<p>确定删除 <strong>${e(row.username||row.name||row.id)}</strong> 吗？关联约束由服务器校验。</p>`,submit:'确认删除',danger:true,onSubmit:async()=>{
    await ctx.api.request(`${module.endpoint}/${encodeURIComponent(row.id)}`,{method:'DELETE'});
    if(page.items.length===1 && offset) offset=Math.max(0,offset-limit);
    ui.toast('记录已删除'); await refresh();
  }});
  panel.querySelector('#table-search').oninput = event => {query=event.target.value; draw();};
  panel.querySelector('#reload-records').onclick = act(refresh);
  panel.querySelector('#prev-page').onclick = act(async()=>{offset=Math.max(0,offset-limit);await refresh();});
  panel.querySelector('#next-page').onclick = act(async()=>{offset+=limit;await refresh();});
  if(module.can_create) panel.querySelector('#create-record').onclick = act(()=>edit());
  if(module.kind==='tasks') panel.querySelector('#task-status').onchange = act(async event=>{status=event.target.value;offset=0;await refresh();});
  await refresh();
}
