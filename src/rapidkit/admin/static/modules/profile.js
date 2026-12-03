import * as ui from '../core/ui.js';

export async function renderProfile(ctx) {
  const profile = await ctx.api.request('/users/me');
  ctx.content.innerHTML = ui.pageHeader('个人设置','查看账号信息，维护你的登录安全。') + `<div class="profile-grid"><section class="panel profile-card"><span class="large-avatar">${ui.escape(profile.username.slice(0,2).toUpperCase())}</span><h2>${ui.escape(profile.display_name||profile.username)}</h2><p>@${ui.escape(profile.username)}</p><span class="badge positive">${profile.is_superuser?'超级管理员':'普通用户'}</span><dl><div><dt>账号编号</dt><dd class="mono">${ui.escape(profile.id)}</dd></div><div><dt>创建时间</dt><dd>${ui.escape(ui.date(profile.created_at))}</dd></div><div><dt>角色</dt><dd>${ui.escape(profile.roles.join('、')||'暂无分配')}</dd></div></dl></section><section class="panel password-card"><div class="section-heading"><div><h2>修改密码</h2><p>修改成功后，当前及其他已签发的登录凭据将失效。</p></div>${ui.icon('key')}</div><form id="password-form"><label class="field"><span>当前密码</span><input name="current_password" type="password" autocomplete="current-password" required maxlength="128"></label><label class="field"><span>新密码</span><input name="new_password" type="password" autocomplete="new-password" required minlength="12" maxlength="128"><small>请输入 12–128 个字符。</small></label><label class="field"><span>确认新密码</span><input name="confirm_password" type="password" autocomplete="new-password" required minlength="12" maxlength="128"></label><p class="form-error" role="alert" id="password-error"></p><button class="button primary" type="submit">保存新密码</button></form></section></div>`;
  ctx.content.querySelector('#password-form').onsubmit = async event=>{
    event.preventDefault(); const form=event.currentTarget,data=new FormData(form),button=form.querySelector('button');
    const errorElement=form.querySelector('#password-error');errorElement.textContent='';
    if(data.get('new_password')!==data.get('confirm_password')){errorElement.textContent='两次输入的新密码不一致。';return;}
    button.disabled=true;
    try {await ctx.api.request('/users/me/password',{method:'POST',body:{current_password:data.get('current_password'),new_password:data.get('new_password')}});ctx.logout('密码已修改，请使用新密码重新登录。');}
    catch(error){errorElement.textContent=error.message;}
    finally{button.disabled=false;}
  };
}
