/* Run from the isolated frontend copy: node <this-file> */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const ts = require(require('node:path').resolve('node_modules/typescript'));
const code = ts.transpileModule(fs.readFileSync('src/api/client.ts','utf8').replaceAll('import.meta.env','({})'), {compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2020}}).outputText;
function storage(initial={}) { const data=new Map(Object.entries(initial)); return {getItem:k=>data.get(k)??null,setItem:(k,v)=>data.set(k,v),removeItem:k=>data.delete(k)}; }
const requests=[],sockets=[],events=[];
let status=200;
const context={exports:{},URL,localStorage:storage({dashboard_auth_token:'legacy-secret'}),sessionStorage:storage(),
  Event:class {constructor(type){this.type=type;}},
  window:{location:{href:'http://localhost:5173/'},dispatchEvent:event=>events.push(event.type)},
  WebSocket:class {constructor(url,protocols){this.url=url;this.protocols=protocols;this.listeners={};sockets.push(this);} addEventListener(name,fn){this.listeners[name]=fn;}},
  fetch:async(url,options)=>{requests.push({url,options});return {status,ok:status>=200&&status<300,json:async()=>{assert.notEqual(status,204);return {ticket:'synthetic-one-use-ticket'};}};}};
vm.runInNewContext(code,context);
const api=context.exports;
(async()=>{
  assert.equal(context.localStorage.getItem('dashboard_auth_token'),null);
  api.setToken('synthetic-bearer');api.setRole('read-only');
  assert.equal(context.sessionStorage.getItem('dashboard_auth_token'),'synthetic-bearer');
  await api.openAuthenticatedSocket('/ws/monitor');
  assert.equal(requests[0].url,'/api/v1/auth/ws-ticket');
  assert.equal(requests[0].options.headers.Authorization,'Bearer synthetic-bearer');
  assert.equal(sockets[0].url,'ws://localhost:5173/api/v1/ws/monitor');
  assert.equal(sockets[0].protocols[1],'ticket.synthetic-one-use-ticket');
  assert.ok(!sockets[0].url.includes('token')&&!sockets[0].url.includes('bearer'));
  status=204;await api.logout();
  assert.equal(requests.at(-1).url,'/api/v1/auth/logout');
  assert.equal(api.isAuthenticated(),false);
  api.setToken('again');sockets[0].listeners.close({code:1008});
  assert.equal(api.isAuthenticated(),false);
  assert.equal(events.at(-1),'dashboard:auth-required');
  console.log('6 frontend security checks passed (mock fetch/WebSocket/storage; no network).');
})().catch(error=>{console.error(error);process.exitCode=1;});
