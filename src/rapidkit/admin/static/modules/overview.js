import * as ui from '../core/ui.js';
const {escape:e,icon} = ui;

export async function renderOverview(ctx) {
  const resources = ctx.manifest.modules.filter(module=>module.kind!=='permissions');
  const stats = await Promise.all(resources.map(async module=>{
    try {const page=await ctx.api.request(`${module.endpoint}?limit=1`); return {...module,total:page.total};}
    catch(error){if(error.status===401)throw error;return {...module,total:null};}
  }));
  const roleText = ctx.profile.is_superuser ? '超级管理员' : ctx.profile.roles.join('、') || '普通用户';
  ctx.content.innerHTML = ui.pageHeader('运行概览','你好，'+(ctx.profile.display_name||ctx.profile.username)+'。所有工作，从这里开始。',`<a class="button secondary" href="${e(ctx.api.root)}/docs" target="_blank" rel="noopener">API 文档${icon('layers')}</a>`) +
    `<section class="welcome-band"><div><span class="welcome-label">RAPIDKIT CONSOLE</span><h2>让每个模块，各司其职。</h2><p>成员、权限与业务数据，统一管理，清晰可控。</p><span class="welcome-tag">${icon('shield')}${e(ctx.manifest.features.ownership?'按用户隔离业务数据':'共享数据模式')}</span></div><div class="welcome-art" aria-hidden="true"><div class="art-layer layer-one"></div><div class="art-layer layer-two"></div><div class="art-layer layer-three">${icon('layers')}</div></div></section>`+
    `<div class="stats-grid">${stats.slice(0,4).map(module=>`<button class="stat-card" data-go="${e(module.key)}"><div class="stat-top"><span>${e(module.item_label||module.title.replace('管理',''))}总数</span><span class="stat-icon">${icon(module.icon)}</span></div><strong>${module.total===null?'—':Number(module.total).toLocaleString('zh-CN')}</strong><span class="stat-note">当前权限范围内的记录${icon('chevron')}</span></button>`).join('')}</div>`+
    `<div class="overview-grid"><section class="panel"><div class="section-heading"><div><h2>工作模块</h2><p>按需组合，快速进入你的工作。</p></div><span class="count-pill">${ctx.manifest.modules.length} 个模块</span></div><div class="module-grid">${ctx.manifest.modules.map(module=>`<button class="module-card" data-go="${e(module.key)}"><span class="module-icon">${icon(module.icon)}</span><span><strong>${e(module.title)}</strong><small>${e(module.description)}</small></span>${icon('chevron','module-chevron')}</button>`).join('') || ui.empty('暂无可访问模块','请联系管理员分配业务权限。')}</div></section><section class="panel workspace-card"><div class="section-heading"><h2>当前工作空间</h2>${icon('layers')}</div><dl><div><dt>应用名称</dt><dd>${e(ctx.manifest.app_name)}</dd></div><div><dt>当前身份</dt><dd>${e(roleText)}</dd></div><div><dt>角色权限</dt><dd><span class="badge ${ctx.manifest.features.permissions?'positive':'neutral'}">${ctx.manifest.features.permissions?'已开启':'未开启'}</span></dd></div><div><dt>数据归属</dt><dd><span class="badge ${ctx.manifest.features.ownership?'positive':'neutral'}">${ctx.manifest.features.ownership?'用户隔离':'共享模式'}</span></dd></div></dl><div class="workspace-tip">${icon('shield')}所有数据操作均由服务器验证身份与访问范围。</div></section></div>`;
  ctx.content.querySelectorAll('[data-go]').forEach(button=>button.onclick=()=>ctx.navigate(button.dataset.go));
}
