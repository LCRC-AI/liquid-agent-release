import assert from 'node:assert/strict';
import test from 'node:test';
import { readFile } from 'node:fs/promises';
import vm from 'node:vm';
const source = await readFile(new URL('../../docs_theme/workspace-handoff.js', import.meta.url), 'utf8');
async function run({url='https://example.org/project/docs/en/getting-started/installation/?launch=1',home='https://example.org/project/#/',stored,reply=()=>null,lang='en'}={}) {
  const calls=[],redirects=[],history=[];
  const storage=new Map([['existing-workspace','untouched'],...(stored?[['liquid-agent.last-local-origin',stored]]:[])]);
  let status;
  await vm.runInNewContext(source,{
    URL,AbortController,setTimeout,clearTimeout,
    location:{href:url,replace:url=>redirects.push(String(url))},
    history:{state:null,replaceState:(_,__,url)=>history.push(String(url))},
    document:{documentElement:{lang},createElement:()=>({setAttribute(){}}),querySelector:selector=>selector==='.docs-home'?{href:home}:{prepend:node=>{status=node;}}},
    localStorage:{getItem:key=>storage.get(key),setItem:(key,value)=>storage.set(key,value)},
    fetch:async(url,options)=>{
      calls.push({url:String(url),options});
      const result=await reply(String(url),options);
      return {ok:Boolean(result),json:async()=>result};
    },
  });
  return {calls,redirects,history,status,storage};
}
const healthy={status:'ok',app:'liquidbiopsy-agent-web'};
test('ordinary installation and homepage reading do not trigger discovery',async()=>{
  const result=await run({url:'https://example.org/project/docs/en/getting-started/installation/'});
  assert.deepEqual(result.calls,[]);assert.deepEqual(result.redirects,[]);
});
test('same local origin wins, preserving custom port and browser storage namespace',async()=>{
  const result=await run({url:'http://localhost:18851/docs/en/getting-started/installation/?launch=1',home:'http://localhost:18851/#/',reply:()=>healthy});
  assert.deepEqual(result.redirects,['http://localhost:18851/#/agent']);
  assert.equal(result.calls.length,1);
  assert.equal(result.calls[0].options.credentials,'omit');
  assert.equal(result.storage.get('existing-workspace'),'untouched');
  assert(!result.history[0].includes('launch='));
});
test('public click can discover the default local runtime; it never calls analysis APIs',async()=>{
  const result=await run({reply:url=>url.startsWith('http://127.0.0.1:8765/')?healthy:null});
  assert.deepEqual(result.redirects,['http://127.0.0.1:8765/#/agent']);
  assert(result.calls.every(({url})=>new URL(url).pathname==='/api/system/health'));
});
test('a remembered local origin takes priority over aliases',async()=>{
  const result=await run({stored:'http://localhost:8765',reply:()=>healthy});
  assert.deepEqual(result.redirects,['http://localhost:8765/#/agent']);
});
test('unrelated services and hostile remembered URLs cannot redirect users',async()=>{
  const result=await run({stored:'https://example.net/collect',reply:()=>({status:'ok',app:'unrelated-app'}),lang:'zh'});
  assert.deepEqual(result.redirects,[]);
  assert(result.calls.every(({url})=>!url.includes('example.net')));
  assert(result.status.textContent.includes('暂时无法连接'));
});
test('browser denial and HTTP failures keep a usable installation guide',async()=>{
  const result=await run({reply:()=>{throw new TypeError('Local network denied');}});
  assert.deepEqual(result.redirects,[]);
  assert(result.status.textContent.includes('No local workspace'));
});
test('unresponsive local services time out instead of blocking installation',async()=>{
  const result=await run({reply:(_,options)=>new Promise((resolve,reject)=>options.signal.addEventListener('abort',()=>reject(new Error('aborted'))))});
  assert.deepEqual(result.redirects,[]);
  assert(result.status.textContent.includes('Start liquid-agent'));
});
