import {renderResource} from './resource.js';
import * as ui from '../core/ui.js';

export async function renderUsers(ctx, module) {
  await renderResource(ctx, module, ctx.manifest.features.permissions ? {
    actions: row => `<button class="text-button" data-roles="${ui.escape(row.id)}">分配角色</button>`,
    bind: panel => panel.querySelectorAll('[data-roles]').forEach(button => {
      button.onclick = async () => {
        try {
          const userId = button.dataset.roles;
          const [roles, assigned] = await Promise.all([ctx.api.all('/roles'),ctx.api.request(`/users/${encodeURIComponent(userId)}/roles`)]);
          const ids = new Set(assigned.map(role=>role.id));
          ui.openDialog({title:'分配用户角色',description:'替换该用户的全部角色，权限在下一次请求生效。',body:roles.length?`<div class="role-options">${roles.map(role=>`<label class="role-option"><input type="checkbox" name="role_ids" value="${ui.escape(role.id)}" ${ids.has(role.id)?'checked':''}><span><strong>${ui.escape(role.name)}</strong><small>${ui.escape(role.description || '暂无说明')}</small></span><span class="tag">${role.permissions.length} 项权限</span></label>`).join('')}</div>`:ui.empty('还没有可分配的角色','请先到角色管理中创建角色。'),onSubmit:async data=>{
            await ctx.api.request(`/users/${encodeURIComponent(userId)}/roles`,{method:'PUT',body:{role_ids:data.getAll('role_ids')}});
            ui.toast('角色分配已更新');
          }});
        } catch(error) {ui.toast(error.message,true);}
      };
    }),
  } : {});
}
