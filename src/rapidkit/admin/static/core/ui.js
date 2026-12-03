export const escape = value => String(value ?? '').replace(/[&<>"']/g, character => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[character]));
const paths = {
  overview: '<rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/><rect x="3" y="14" width="7" height="7" rx="1.5"/><rect x="14" y="14" width="7" height="7" rx="1.5"/>',
  users: '<path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2m20 0v-2a4 4 0 0 0-3-3.87M15 3.13a4 4 0 0 1 0 7.75"/><circle cx="9" cy="7" r="4"/>',
  shield: '<path d="m12 3 8 3v6c0 5-8 9-8 9s-8-4-8-9V6z"/><path d="m8 12 3 3 5-6"/>',
  key: '<circle cx="8" cy="15" r="5"/><path d="m11.5 11.5 9-9m-4 4 3 3m-6 0 3 3"/>',
  box: '<path d="m12 3 9 5-9 5-9-5zM3 8v10l9 5 9-5V8M12 13v10M7 5.8l10 5.5"/>',
  clipboard: '<rect x="5" y="4" width="14" height="17" rx="2"/><path d="M9 4V2h6v2M9 10h6m-6 4h6m-6 4h3"/>',
  tasks: '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="m7 9 2 2-2 2m6 1h4M3 7h18"/>',
  layers: '<path d="m12 3 10 5-10 5L2 8zm-9 9 9 5 9-5M3 16l9 5 9-5"/>',
  search: '<circle cx="10.5" cy="10.5" r="6.5"/><path d="m16 16 5 5"/>',
  plus: '<path d="M12 5v14M5 12h14"/>', refresh: '<path d="M20 7v5h-5M4 17v-5h5"/><path d="M6.1 6a8 8 0 0 1 13.6 5M4.3 13A8 8 0 0 0 18 18"/>',
  logout: '<path d="M9 4H4v16h5m5-12 4 4-4 4m-6-4h14"/>',
  profile: '<circle cx="12" cy="8" r="4"/><path d="M4 21v-2a8 8 0 0 1 16 0v2"/>',
  close: '<path d="m6 6 12 12M6 18 18 6"/>',
  chevron: '<path d="m9 5 7 7-7 7"/>', menu: '<path d="M3 6h18M3 12h18M3 18h18"/>',
  check: '<path d="m5 12 4 4L19 6"/>', info: '<circle cx="12" cy="12" r="9"/><path d="M12 11v6m0-10v1"/>',
};
export function icon(name, extra = '') { return `<svg class="icon ${extra}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${paths[name] || paths.layers}</svg>`; }
export function toast(message, error = false) {
  const item = document.createElement('div'); item.className = `toast ${error ? 'error' : ''}`;
  item.textContent = message; document.querySelector('#toasts').append(item);
  setTimeout(() => item.remove(), 5000);
}
export function date(value) {
  if (value === null || value === undefined) return '—';
  const parsed = new Date(typeof value === 'number' ? value * 1000 : value);
  return Number.isNaN(parsed.getTime()) ? '—' : new Intl.DateTimeFormat('zh-CN', {month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit'}).format(parsed);
}
export function status(value) {
  const labels = { queued:'等待执行',running:'执行中',succeeded:'已完成',failed:'失败' };
  return `<span class="badge status-${escape(value)}">${escape(labels[value] || value)}</span>`;
}
export function format(value, kind = 'text') {
  if (value === null || value === undefined || value === '') return '<span class="muted">—</span>';
  if (kind === 'boolean') return `<span class="badge ${value ? 'positive' : 'neutral'}">${value ? '是' : '否'}</span>`;
  if (kind === 'money') return `<span class="number">¥${(Number(value)/100).toLocaleString('zh-CN',{minimumFractionDigits:2,maximumFractionDigits:2})}</span>`;
  if (kind === 'datetime') return `<span class="muted nowrap">${escape(date(value))}</span>`;
  if (kind === 'status') return status(value);
  if (kind === 'id') return `<span class="mono" title="${escape(value)}">${escape(String(value).length > 14 ? String(value).slice(0,8)+'…'+String(value).slice(-4) : value)}</span>`;
  if (Array.isArray(value)) return value.length ? `<div class="tag-list">${value.map(code=>`<span class="tag">${escape(code)}</span>`).join('')}</div>` : '<span class="muted">暂无权限</span>';
  return escape(value);
}
export function pageHeader(title, description, action = '') {
  return `<div class="page-heading"><div><p class="eyebrow">工作空间 / WORKSPACE</p><h1>${escape(title)}</h1><p>${escape(description)}</p></div><div class="heading-actions">${action}</div></div>`;
}
export function empty(message = '暂无数据', detail = '新增一条记录，开始管理你的应用。') {
  return `<div class="empty">${icon('layers')}<h3>${escape(message)}</h3><p>${escape(detail)}</p></div>`;
}
export function openDialog({title, description = '', body, submit = '保存更改', onSubmit, danger = false}) {
  const dialog = document.querySelector('#modal');
  if (dialog.open) dialog.close();
  dialog.innerHTML = `<form id="dialog-form"><div class="dialog-heading"><div><h2 id="modal-title">${escape(title)}</h2><p>${escape(description)}</p></div><button type="button" class="icon-button" data-close aria-label="关闭">${icon('close')}</button></div><div class="dialog-body">${body}</div><p class="form-error" role="alert" id="dialog-error"></p><div class="dialog-footer"><button type="button" class="button secondary" data-close>取消</button><button class="button ${danger?'danger':'primary'}" type="submit">${escape(submit)}</button></div></form>`;
  dialog.querySelectorAll('[data-close]').forEach(button => button.onclick = () => dialog.close());
  dialog.querySelector('form').onsubmit = async event => {
    event.preventDefault(); const button = dialog.querySelector('button[type=submit]');
    button.disabled = true; dialog.querySelector('#dialog-error').textContent = '';
    try { await onSubmit(new FormData(event.currentTarget), event.currentTarget); dialog.close(); }
    catch (error) { dialog.querySelector('#dialog-error').textContent = error.message; }
    finally { button.disabled = false; }
  };
  dialog.showModal();
  return dialog;
}
export function showDetails(title, data) {
  const dialog = openDialog({title, body:'<pre class="json-detail"></pre>', submit:'完成', onSubmit:async()=>{}});
  dialog.querySelector('.json-detail').textContent = JSON.stringify(data, null, 2);
}
