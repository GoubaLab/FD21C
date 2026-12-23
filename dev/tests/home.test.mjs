import {test} from 'node:test';
import assert from 'node:assert/strict';
import vm from 'node:vm';
import {readFile} from 'node:fs/promises';
const i18n=await readFile(new URL('../../web/i18n.js',import.meta.url),'utf8');
const js=await readFile(new URL('../../web/home.js',import.meta.url),'utf8');
const html=await readFile(new URL('../../web/index.html',import.meta.url),'utf8');
const tick=()=>new Promise(resolve=>setImmediate(resolve));
async function setup(pass=true) {
 const seen=[];
 const fields={};
 for(const match of html.matchAll(/\bid="([^"]+)"/g)){
    fields[match[1]]={disabled:false,value:'',checked:false,classList:{toggle(){}},add(){},replaceChildren(){}};
 }
 const link={classList:{toggle(){}}};
 const env={document:{getElementById:id=>fields[id],querySelector:s=>s==='.link'?link:{content:'tok'}},
  location:{protocol:'http:'},Option:class{},setInterval,clearInterval,setTimeout,
  fetch:async (url,opt)=>{
   assert.equal(url,'/api');assert.equal(opt.headers['X-Session'],'tok');
   const action=JSON.parse(opt.body).action;seen.push(action);
   const data={ports:[{port:'COM4',known:true}],check:{info:{firmware:'0.8.0',pcb:'RevC4.6',sysclk_hz:144000000,usbclk_hz:48000000},state:{flags:36,rx_errors:0,event_overflows:0},uid_tail:'CAFE',passed:pass,review:false},
    demo:{configuration_seen:true,events:['SET_CONFIGURATION']},recover:{ready:true}};
   return {ok:true,json:async()=>data[action]};
  }};
 vm.runInNewContext(i18n+'\n'+js,env);
 await tick(); return {f:fields,seen};
}
test('startup lists ports only and requires explicit port, passing selftest and permission',async()=>{
 const {f,seen}=await setup();assert.deepEqual(seen,['ports']);assert.ok(f.demo.disabled);
 f.ports.value='COM4';f.ports.onchange();await f.check.onclick();
 assert.match(f.note.textContent,/三次 PING/);assert.ok(f.demo.disabled);
 f.allow.checked=true;f.allow.onchange();assert.equal(f.demo.disabled,false);
 await f.demo.onclick();assert.match(f.result.textContent,/配置 1/);
 f.ports.onchange();assert.ok(f.demo.disabled);
});
test('failed selftest cannot enable demo and recover requires fresh check',async()=>{
 const {f}=await setup(false);
 f.ports.value='COM4';f.ports.onchange();await f.check.onclick();
 f.allow.checked=true;f.allow.onchange();assert.ok(f.demo.disabled);
 await f.recover.onclick();assert.match(f.result.textContent,/链路已恢复/);
 assert.ok(f.demo.disabled);
});
