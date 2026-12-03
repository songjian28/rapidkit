// Standalone DOM regression: business actions come only from module metadata.
import assert from 'node:assert/strict';
import {JSDOM} from 'jsdom';
import {renderResource} from '../src/rapidkit/admin/static/modules/resource.js';

const dom = new JSDOM('<main id="content"></main><div id="toasts"></div><dialog id="modal"></dialog>');
globalThis.document = dom.window.document;
dom.window.HTMLDialogElement.prototype.showModal = function(){this.open=true;};
dom.window.HTMLDialogElement.prototype.close = function(){this.open=false;};
const calls = [];
let missing = false;
const module = {
  key:'documents', title:'文档管理', item_label:'文档', endpoint:'/documents',
  kind:'resource', can_create:true, columns:[{key:'id',label:'ID'}], fields:[],
  detail_actions:[{label:'查看摘要',path:'/documents/{id}/summary',not_found_message:'摘要尚未生成。'}],
};
await renderResource({
  content:document.querySelector('#content'), manifest:{modules:[module]},
  api:{request:async path=>{
    calls.push(path);
    if(path.startsWith('/documents?'))return {items:[{id:'document/one'}],total:1};
    if(missing)throw Object.assign(new Error('Not found'),{status:404});
    return {summary:'<script>example</script>'};
  }},
},module);
assert.equal(document.querySelector('#create-record').textContent,'新建文档');
await document.querySelector('[data-extra-action]').onclick();
assert.equal(calls.at(-1),'/documents/document%2Fone/summary');
assert.ok(document.querySelector('.json-detail').textContent.includes('<script>example</script>'));
assert.equal(document.querySelector('.json-detail script'),null);
assert.ok(document.querySelector('[data-detail]'),'Generic record details remain available');
missing = true;
await document.querySelector('[data-extra-action]').onclick();
assert.equal(document.querySelector('.toast.error').textContent,'摘要尚未生成。');
document.querySelector('[data-detail]').click();
assert.ok(document.querySelector('.json-detail').textContent.includes('document/one'));
console.log('PASS: configured detail action, encoded ID, escaped data, custom 404 and generic details');
