export const root = document.querySelector('meta[name="rapidkit-api-root"]').content;
let token = null;
let unauthorized = () => {};

export class ApiError extends Error {
  constructor(message, status) { super(message); this.status = status; }
}

export function setToken(value) { token = value; }
export function onUnauthorized(callback) { unauthorized = callback; }
export async function request(path, options = {}) {
  if (!path.startsWith('/') || path.startsWith('//')) throw new Error('仅允许当前应用的 API 地址');
  const headers = { Accept: 'application/json', ...options.headers };
  if (token) headers.Authorization = `Bearer ${token}`;
  if (options.body !== undefined) headers['Content-Type'] = 'application/json';
  const response = await fetch(root + path, {
    ...options, headers, credentials: 'omit', cache: 'no-store',
    body: options.body === undefined ? undefined : JSON.stringify(options.body),
  });
  const data = response.status === 204 ? null : await response.json().catch(() => null);
  if (!response.ok) {
    let message = data?.error?.message || data?.detail || `请求失败（${response.status}）`;
    if (Array.isArray(message)) message = message.map(item => `${item.loc?.slice(1).join('.') || '参数'}：${item.msg}`).join('；');
    if (response.status === 401 && token) { token = null; unauthorized('登录已失效，请重新登录。'); }
    const translations = {
      'Invalid username or password': '用户名或密码不正确，或账号已停用。',
      'Permission denied': '你没有执行此操作的权限。',
      'Administrator access required': '此操作仅限超级管理员。',
      'Current password is incorrect': '当前密码不正确。',
      'Username already exists': '用户名已存在。',
      'Record not found': '记录不存在或当前账号不可访问。',
      'Data access denied': '当前账号无法访问此数据。',
    };
    throw new ApiError(translations[message] || String(message), response.status);
  }
  return data;
}

export async function all(path) {
  const items = [];
  let total;
  do {
    const page = await request(`${path}?offset=${items.length}&limit=100`);
    items.push(...page.items);
    total = page.total;
    if (!page.items.length) break;
  } while (items.length < total);
  return items;
}
