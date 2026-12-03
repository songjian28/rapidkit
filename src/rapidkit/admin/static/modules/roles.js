import {renderResource} from './resource.js';
import * as ui from '../core/ui.js';

export async function renderRoles(ctx,module) { await renderResource(ctx,module); }
export async function renderPermissions(ctx,module) {
  const data = await ctx.api.request(module.endpoint);
  const codes = [...new Set([...data.items,...ctx.manifest.modules.flatMap(item=>[item.read_permission,item.write_permission]).filter(Boolean)])];
  const groups = Map.groupBy ? Map.groupBy(codes,code=>code.split(':')[0]) : codes.reduce((map,code)=>{const key=code.split(':')[0];map.set(key,[...(map.get(key)||[]),code]);return map;},new Map());
  const namespaces = new Map();
  for(const item of ctx.manifest.modules) for(const code of [item.read_permission,item.write_permission]) {
    if(code) namespaces.set(code.split(':')[0],item);
  }
  ctx.content.innerHTML = ui.pageHeader(module.title,module.description) + `<div class="notice">${ui.icon('info')}权限通过角色授予用户。此处展示内置及已注册管理模块的权限代码；角色也可配置自定义代码。</div><div class="permission-cards">${[...groups.entries()].map(([name,items])=>`<section class="panel permission-card"><span class="module-icon">${ui.icon(namespaces.get(name)?.icon||'key')}</span><h2>${ui.escape(namespaces.get(name)?.title||name)}</h2><p>${items.length} 项可用权限</p><div class="permission-code-list">${items.map(code=>`<div><code>${ui.escape(code)}</code><span class="muted">${ui.escape(code.endsWith(':read')?'查看':code.endsWith(':write')?'新增与修改':'自定义操作')}</span></div>`).join('')}</div></section>`).join('')}</div>`;
}
