import * as api from './core/api.js';
import * as ui from './core/ui.js';
import {renderOverview} from './modules/overview.js';
import {renderResource} from './modules/resource.js';
import {renderUsers} from './modules/users.js';
import {renderRoles,renderPermissions} from './modules/roles.js';
import {renderProfile} from './modules/profile.js';

const app = document.querySelector('#app');
const title = document.querySelector('meta[name="application-name"]').content;
const {escape:e,icon} = ui;
const renderers = new Map([['users',renderUsers],['roles',renderRoles],['permissions',renderPermissions],['tasks',renderResource],['resource',renderResource]]);
let manifest = null, profile = null, current = 'overview', revision = 0;
const brand = `<span class="brand-mark">R</span><span>RapidKit<span class="brand-subtitle">应用管理控制台</span></span>`;

function login(message = '') {
  revision++; manifest=null;profile=null;api.setToken(null);
  const dialog=document.querySelector('#modal'); if(dialog.open)dialog.close();
  app.innerHTML = `<main class="login-layout"><section class="login-story"><a class="brand" href="#">${brand}</a><div class="login-story-content"><p class="eyebrow">A WORKSPACE THAT WORKS</p><h1>让管理，<br>回归简单。</h1><p>连接你的成员、权限与业务。<br>从一个清晰的工作空间开始。</p><div class="login-feature">${icon('layers')}模块化组合<span></span>${icon('shield')}权限与数据隔离</div></div><div class="login-decoration" aria-hidden="true"><i></i><i></i><i></i></div><footer>RapidKit Console <span>为高效的工作而构建</span></footer></section><section class="login-form-side"><div class="login-form-wrap"><span class="login-label">欢迎回来</span><h2>登录你的工作空间</h2><p class="muted">${e(title)} · 使用你的账号继续</p><form id="login-form"><label class="field"><span>用户名</span><input name="username" placeholder="请输入用户名" autocomplete="username" required minlength="3" maxlength="64"></label><label class="field"><span>密码</span><input name="password" type="password" placeholder="请输入密码" autocomplete="current-password" required maxlength="128"></label><p class="form-error" id="login-error" role="alert">${e(message)}</p><button class="button primary login-submit" type="submit">登录控制台</button></form><p class="login-help">账号由管理员创建。如需访问权限，请联系你的管理员。</p></div><div class="login-security">${icon('shield')}安全连接你的工作空间</div></section></main>`;
  document.querySelector('#login-form').onsubmit = async event=>{
    event.preventDefault();const form=event.currentTarget,button=form.querySelector('button'),data=new FormData(form);
    button.disabled=true;button.textContent='正在验证…';document.querySelector('#login-error').textContent='';
    try{
      const result=await api.request('/auth/login',{method:'POST',body:{username:data.get('username'),password:data.get('password')}});
      api.setToken(result.access_token); form.reset();
      [manifest,profile]=await Promise.all([api.request('/admin/api/modules'),api.request('/users/me')]);
      shell(); await navigate(location.hash.slice(1)||'overview');
    }catch(error){
      if(document.querySelector('#login-error'))document.querySelector('#login-error').textContent=error.message;
      api.setToken(null);button.disabled=false;button.textContent='登录控制台';
    }
  };
}

function shell() {
  const management=manifest.modules.filter(module=>module.admin_only),business=manifest.modules.filter(module=>!module.admin_only);
  const links = modules=>modules.map(module=>`<button class="nav-item" data-nav="${e(module.key)}">${icon(module.icon)}<span>${e(module.title)}</span></button>`).join('');
  app.innerHTML = `<div class="console"><aside class="sidebar"><a class="brand" href="#overview">${brand}</a><div class="workspace-selector"><span class="workspace-logo">${e(manifest.app_name.slice(0,1))}</span><div><strong>${e(manifest.app_name)}</strong><small>应用工作空间</small></div></div><nav aria-label="管理导航"><p class="nav-label">工作台</p><button class="nav-item" data-nav="overview">${icon('overview')}<span>运行概览</span></button>${management.length?'<p class="nav-label">组织管理</p>'+links(management):''}${business.length?'<p class="nav-label">业务管理</p>'+links(business):''}</nav><div class="sidebar-footer"><div class="sidebar-note">${icon('layers')}按需组合，保持简单</div><button class="sidebar-profile" data-nav="profile"><span class="avatar">${e(profile.username.slice(0,2).toUpperCase())}</span><span><strong>${e(profile.display_name||profile.username)}</strong><small>${profile.is_superuser?'超级管理员':'个人设置'}</small></span>${icon('chevron')}</button></div></aside><div class="sidebar-scrim" id="sidebar-scrim"></div><div class="main-shell"><header class="topbar"><div class="breadcrumb"><button class="icon-button mobile-menu" id="mobile-menu" aria-label="展开菜单">${icon('menu')}</button><span>控制台</span><span class="breadcrumb-slash">/</span><strong id="breadcrumb-title">运行概览</strong></div><div class="topbar-actions"><span id="connection-state" class="connection">正在检查服务</span><a class="docs-link" href="${e(api.root)}/docs" target="_blank" rel="noopener">API 文档</a><button class="icon-button" id="logout" aria-label="退出登录" title="退出登录">${icon('logout')}</button></div></header><main id="page-content" class="page-content" tabindex="-1"></main><footer class="main-footer"><span>RapidKit Console</span><span>一个工作空间，连接每个模块。</span></footer></div></div>`;
  app.querySelectorAll('[data-nav]').forEach(button=>button.onclick=()=>navigate(button.dataset.nav));
  app.querySelector('#logout').onclick=()=>logout();
  app.querySelector('#mobile-menu').onclick=()=>app.querySelector('.console').classList.toggle('sidebar-open');
  app.querySelector('#sidebar-scrim').onclick=()=>app.querySelector('.console').classList.remove('sidebar-open');
  api.request('/health/ready').then(()=>{const element=document.querySelector('#connection-state');if(element){element.textContent='服务运行正常';element.classList.add('connected');}}).catch(()=>{const element=document.querySelector('#connection-state');if(element)element.textContent='服务暂时不可用';});
}

async function navigate(key) {
  if(!manifest)return;
  const version=++revision;
  try{
    const latest=await api.request('/admin/api/modules');
    if(version!==revision||!profile)return;
    manifest=latest;
    if(!['overview','profile'].includes(key)&&!manifest.modules.some(module=>module.key===key))key='overview';
    current=key;history.replaceState(null,'','#'+key);
    // Rebuild navigation when server-side roles or enabled modules change.
    shell();
    app.querySelectorAll('[data-nav]').forEach(button=>{button.classList.toggle('active',button.dataset.nav===key);if(button.dataset.nav===key)button.setAttribute('aria-current','page');});
    const module=manifest.modules.find(item=>item.key===key);
    document.querySelector('#breadcrumb-title').textContent=key==='overview'?'运行概览':key==='profile'?'个人设置':module.title;
    const content=document.querySelector('#page-content');content.innerHTML='<div class="loading">正在加载数据…</div>';
    const ctx={api,manifest,profile,content,navigate,logout};
    if(key==='overview')await renderOverview(ctx);
    else if(key==='profile')await renderProfile(ctx);
    else await (renderers.get(module.kind)||renderResource)(ctx,module);
  }catch(error){
    if(version!==revision||!manifest)return;
    const content=document.querySelector('#page-content');
    if(content){content.innerHTML=ui.empty('页面暂时无法加载',error.message)+'<button class="button secondary retry-button" id="retry-page">重试</button>';document.querySelector('#retry-page').onclick=()=>navigate(current);}
  }
}

function logout(message='') {api.setToken(null);history.replaceState(null,'','#overview');login(message);}
api.onUnauthorized(message=>logout(message));
window.addEventListener('hashchange',()=>{if(manifest)navigate(location.hash.slice(1)||'overview');});
login();
