// DOM integration tests against the disposable preview server; no real browser is driven.
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import {readFileSync} from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import vm from 'node:vm';
import {JSDOM} from 'jsdom';

const origin = process.env.RAPIDKIT_PREVIEW_ORIGIN || 'http://127.0.0.1:8765';
assert.match(origin,/^http:\/\/127\.0\.0\.1:\d+$/,'Only disposable local preview servers are supported');
const password = readFileSync(0,'utf8').trim();
assert.ok(password.length>=12,'Supply the disposable preview password on stdin');
const staticRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)),'../src/rapidkit/admin/static');

async function makePage() {
  const html = await (await fetch(origin+'/admin')).text();
  const dom = new JSDOM(html,{url:origin+'/admin',runScripts:'outside-only',pretendToBeVisual:true});
  dom.window.fetch=(url,options)=>fetch(new URL(url,origin),options);
  dom.window.HTMLDialogElement.prototype.showModal=function(){this.open=true;};
  dom.window.HTMLDialogElement.prototype.close=function(){this.open=false;};
  const cache = new Map();
  async function load(filename) {
    if(cache.has(filename))return cache.get(filename);
    const pending=(async()=>{
      assert.ok(filename.startsWith(staticRoot+path.sep));
      const module = new vm.SourceTextModule(await readFile(filename,'utf8'),{
        context:dom.getInternalVMContext(),identifier:filename,
      });
      await module.link((specifier,parent)=>load(path.resolve(path.dirname(parent.identifier),specifier)));
      return module;
    })();
    cache.set(filename,pending);return pending;
  }
  const module=await load(path.join(staticRoot,'app.js'));
  await module.evaluate();
  return {dom,api:(await load(path.join(staticRoot,'core/api.js'))).namespace};
}

const {dom,api}=await makePage();
const document=dom.window.document;
const find=selector=>document.querySelector(selector);
const text=selector=>find(selector)?.textContent||'';
async function waitFor(predicate,label) {
  const deadline=Date.now()+12000;
  while(Date.now()<deadline){if(predicate())return;await new Promise(resolve=>setTimeout(resolve,25));}
  throw new Error(`Timed out: ${label}; displayed errors: ${text('#dialog-error')} ${text('#login-error')}`);
}
function fill(name,value,formSelector='#dialog-form') {
  const field=find(`${formSelector} [name="${name}"]`);assert.ok(field,`Field missing: ${name}`);
  field.value=value;
}
function submit(selector='#dialog-form') {
  const form=find(selector);assert.ok(form);assert.equal(form.checkValidity(),true,'Form must be valid');
  form.dispatchEvent(new dom.window.Event('submit',{bubbles:true,cancelable:true}));
}
async function navigate(key,title) {
  find(`[data-nav="${key}"]`).click();
  await waitFor(()=>text('h1')===title,`Navigate ${key}`);
  if(find('#rows'))await waitFor(()=>!find('#reload-records').disabled,`Rows ${key}`);
}
async function signIn(username,secret) {
  fill('username',username,'#login-form');fill('password',secret,'#login-form');submit('#login-form');
  await waitFor(()=>text('h1')==='运行概览','Sign in');
}
function rowContaining(value) {return [...document.querySelectorAll('#rows tr')].find(row=>row.textContent.includes(value));}
async function save() {submit();await waitFor(()=>!find('#modal').open,'Save dialog');}
const unique=Date.now().toString(36);

try {
  assert.ok(find('#login-form'));
  await signIn('admin',password);
  assert.equal(document.querySelectorAll('.stat-card').length,4);
  console.log('PASS login, live overview counts and navigation');

  await navigate('users','用户管理');
  find('#create-record').click();await waitFor(()=>find('#modal').open,'Create user form');
  const username='qa_'+unique, unsafe='<img src=x onerror=alert(1)>';
  fill('username',username);fill('display_name',unsafe);fill('password',password);await save();
  assert.ok(rowContaining(username));
  assert.equal(find('#rows img'),null,'User text must not become executable HTML');
  assert.ok(text('#rows').includes(unsafe));
  rowContaining(username).querySelector('[data-edit]').click();await waitFor(()=>find('#modal').open,'Edit user');
  fill('display_name','测试成员');await save();assert.ok(text('#rows').includes('测试成员'));
  rowContaining(username).querySelector('[data-roles]').click();
  await waitFor(()=>find('#modal').open&&find('[name=role_ids]'),'Role assignment');
  find('[name=role_ids]').checked=true;await save();
  const user=(await api.request('/users?limit=100')).items.find(item=>item.username===username);
  assert.equal((await api.request(`/users/${user.id}/roles`)).length,1);
  console.log('PASS user create/edit, escaped content and role assignment');

  await navigate('roles','角色管理');
  find('#create-record').click();await waitFor(()=>find('#modal').open,'Create role');
  const roleName='qa_'+unique;
  fill('name',roleName);fill('description','测试角色');
  assert.ok(find('[name=permissions][value="products:read"]'),find('#modal').innerHTML);
  find('[name=permissions][value="products:read"]').checked=true;
  fill('custom_permissions','reports:read');await save();
  assert.ok(rowContaining(roleName));
  rowContaining(roleName).querySelector('[data-edit]').click();await waitFor(()=>find('#modal').open,'Edit role');
  find('[name=permissions][value="products:read"]').checked=false;await save();
  const role=(await api.request('/roles?limit=100')).items.find(item=>item.name===roleName);
  assert.deepEqual([...role.permissions],['reports:read']);
  rowContaining(roleName).querySelector('[data-delete]').click();await waitFor(()=>find('#modal').open,'Delete role');
  await save();assert.equal(rowContaining(roleName),undefined);
  console.log('PASS role create/edit/custom permissions/delete');

  await navigate('permissions','权限目录');
  assert.ok(document.querySelectorAll('.permission-card').length>=3);
  await navigate('products','商品管理');
  find('#create-record').click();await waitFor(()=>find('#modal').open,'Create product');
  const productName='控制台测试商品_'+unique;
  fill('name',productName);fill('price_cents','12345');fill('stock','7');await save();
  rowContaining(productName).querySelector('[data-edit]').click();await waitFor(()=>find('#modal').open,'Edit product');
  fill('stock','9');await save();
  const product=(await api.request('/products?limit=100')).items.find(item=>item.name===productName);
  assert.equal(product.stock,9);
  rowContaining(productName).querySelector('[data-delete]').click();await waitFor(()=>find('#modal').open,'Delete product');await save();
  assert.equal(rowContaining(productName),undefined);
  console.log('PASS permissions catalog and product create/edit/delete');

  await navigate('orders','订单管理');
  const existing=(await api.request('/products?limit=1')).items[0];
  const previous=(await api.request('/orders?limit=1')).total;
  find('#create-record').click();await waitFor(()=>find('#modal').open,'Create order');
  fill('product_id',String(existing.id));fill('quantity','1');await save();
  assert.equal((await api.request('/orders?limit=1')).total,previous+1);
  find('[data-detail]').click();assert.ok(text('.json-detail').includes('owner_id'));
  find('[data-close]').click();
  await navigate('tasks','后台任务');
  find('#task-status').value='queued';find('#task-status').dispatchEvent(new dom.window.Event('change'));
  await waitFor(()=>!find('#reload-records').disabled,'Task filter');
  assert.ok(text('#rows').includes('等待执行'));
  assert.equal(document.querySelectorAll('#rows .status-failed').length,0);
  console.log('PASS order creation, audit details and task status filtering');

  await navigate('profile','个人设置');
  fill('current_password',password,'#password-form');fill('new_password',password+'A','#password-form');
  fill('confirm_password',password+'A','#password-form');submit('#password-form');
  await waitFor(()=>find('#login-form'),'Password change logs out');
  assert.ok(text('#login-error').includes('密码已修改'));
  await signIn('admin',password+'A');find('#logout').click();
  await signIn('reader',password);
  assert.equal(find('[data-nav=users]'),null);
  assert.equal(find('[data-nav=roles]'),null);
  await navigate('products','商品管理');assert.equal(find('#create-record'),null);assert.equal(find('[data-edit]'),null);
  await navigate('orders','订单管理');assert.equal(text('#record-count'),'0','Reader must not see admin orders');
  assert.equal(dom.window.localStorage.length,0);assert.equal(dom.window.sessionStorage.length,0);
  console.log('PASS password invalidation, reader permissions and owner scoping');
  const fresh=await makePage();assert.ok(fresh.dom.window.document.querySelector('#login-form'));fresh.dom.window.close();
  console.log('PASS refresh starts unauthenticated and no credentials are persisted');
} finally {dom.window.close();}
