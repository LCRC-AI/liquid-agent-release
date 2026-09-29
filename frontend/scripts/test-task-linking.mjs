// UI regression uses real local storage/API with no provider. Scientific live
// acceptance is separately documented with real GSE174302 tasks and GPT calls.
import assert from 'node:assert/strict';
import {spawn} from 'node:child_process';
import {mkdtemp,rm,realpath,mkdir} from 'node:fs/promises';
import {tmpdir} from 'node:os';
import {join,resolve} from 'node:path';
import {fileURLToPath} from 'node:url';
import {createServer} from 'node:net';
import {chromium,expect} from '@playwright/test';
const repo=resolve(fileURLToPath(new URL('../..',import.meta.url)));
const root=await realpath(await mkdtemp(join(tmpdir(),'liquid-link-regression-')));
const reserve=createServer();await new Promise(r=>reserve.listen(0,'127.0.0.1',r));
const port=reserve.address().port;await new Promise(r=>reserve.close(r));const base=`http://127.0.0.1:${port}`;
const env={...process.env,LIQUIDBIOPSY_CONFIG_DIR:join(root,'config'),LIQUID_BIOPSY_DATA_ROOT:join(root,'data'),LIQUID_BIOPSY_TASK_STATE_ROOT:join(root,'state'),LIQUID_BIOPSY_CONVERSATION_OUTPUT_ROOT:join(root,'outputs'),LIQUID_AGENT_USER_MEMORY_ROOT:join(root,'memory'),LIQUID_BIOPSY_SKILLS_ROOT:join(root,'skills'),LIQUIDBIOPSY_LLM_PROVIDER:'none',OPENAI_API_KEY:'',GEMINI_API_KEY:'',GOOGLE_API_KEY:'',LIQUIDBIOPSY_LLM_API_KEY:'',LIQUID_AGENT_DISABLE_PAGE_CLOSE_MONITOR:'1'};
let log='',browser;
const server=spawn(process.env.LIQUID_AGENT_PYTHON||'python',['-m','uvicorn','liquidbiopsy_agent.web.app:app','--host','127.0.0.1','--port',String(port)],{cwd:repo,env,stdio:['ignore','pipe','pipe']});
server.stdout.on('data',d=>log+=d);server.stderr.on('data',d=>log+=d);
const api=async(path,method='GET',body)=>{const r=await fetch(base+path,{method,headers:{'Content-Type':'application/json'},body:body===undefined?undefined:JSON.stringify(body)});assert.equal(r.status,200,await r.clone().text());return r.json();};
try{
 for(let i=0;i<100;i++){try{await api('/api/system/health');break;}catch(e){if(i===99)throw e;await new Promise(r=>setTimeout(r,100));}}
 for(const id of ['a','b','c']){
  const session=await api('/api/session','POST',{conversation_id:id});
  if(id!=='c'){const path=join(root,'data',id);await mkdir(path,{recursive:true});await api(`/api/session/${session.session_id}/sources`,'POST',{path});}
 }
 browser=await chromium.launch({headless:true});const context=await browser.newContext({viewport:{width:1440,height:960}});
 await context.addInitScript(()=>{if(!localStorage.getItem('liquidbiopsy.web.uiState.v1'))localStorage.setItem('liquidbiopsy.web.uiState.v1',JSON.stringify({conversations:['a','b','c'].map(id=>({id,title:'Task '+id,workspaceId:null,messages:[],runState:null})),activeConversationId:'a',workspaces:[],trashedConversations:[],activeWorkspaceId:null}));});
 const page=await context.newPage(),errors=[];page.on('pageerror',e=>errors.push(e.message));
 await page.route('**/api/activity',r=>r.fulfill({json:{tasks:[{conversation_id:'c',job_id:'running-c',status:'running',source_paths:[]}],completed:[]}}));
 await page.goto(base+'/#/agent');
 await page.getByRole('button',{name:'Select tasks',exact:true}).click();
 await expect(page.getByRole('checkbox')).toHaveCount(3);
 await expect(page.getByRole('checkbox',{name:'Select Task c'})).toBeDisabled();
 await page.getByRole('checkbox',{name:'Select Task a'}).check();
 await expect(page.getByRole('button',{name:'Link selected tasks',exact:true})).toHaveCount(0);
 await page.getByRole('button',{name:'Cancel task selection'}).click();await expect(page.getByRole('checkbox')).toHaveCount(0);
 await page.getByRole('button',{name:'Select tasks',exact:true}).click();
 await page.getByRole('checkbox',{name:'Select Task a'}).focus();await page.keyboard.press('Space');
 await page.getByRole('checkbox',{name:'Select Task b'}).check();
 await page.route('**/api/conversations/link',r=>r.fulfill({status:409,json:{detail:'Selected task became unavailable; refresh and retry.'}}));
 await page.getByRole('button',{name:'Link selected tasks'}).click();
 await expect(page.locator('.notice')).toContainText('unavailable');await expect(page.getByRole('checkbox',{name:'Select Task a'})).toBeChecked();
 await page.unroute('**/api/conversations/link');
 await page.getByRole('button',{name:'Link selected tasks'}).click();
 await expect(page.getByRole('checkbox')).toHaveCount(0);
 await expect(page.locator('.linked-context-sources button')).toHaveCount(2);
 await expect(page.locator('.message.agent').last()).toContainText('did not complete',{timeout:20000});
 const state=await page.evaluate(()=>JSON.parse(localStorage.getItem('liquidbiopsy.web.uiState.v1')));
 assert.equal((await api(`/api/conversations/${state.activeConversationId}/memory`)).link_status,'preparing');
 await page.reload();await expect(page.locator('.linked-context-sources button')).toHaveCount(2);
 await page.locator('.linked-context-sources button').first().click();await expect(page.locator('.conversation-row.active')).toContainText('Task a');
 // A linked task may use the same dataset as its parents. Trashing it must
 // retain both parent rows and their workspace grouping, including on reload.
 const shared=join(root,'data');await mkdir(shared,{recursive:true});
 await page.evaluate(({shared,linked})=>{
   const key='liquidbiopsy.web.uiState.v1',s=JSON.parse(localStorage.getItem(key));
   s.conversations=s.conversations.map(c=>['a','b',linked].includes(c.id)?{...c,workspaceId:shared,runState:null}:c);
   s.workspaces=[{id:shared,path:shared,name:'Shared dataset'}];s.activeConversationId=linked;s.activeWorkspaceId=shared;
   localStorage.setItem(key,JSON.stringify(s));
 },{shared,linked:state.activeConversationId});
 await page.reload();await expect(page.getByRole('button',{name:'Delete Linked tasks',exact:true})).toBeVisible();
 await expect(page.locator('.source-card')).toHaveCount(2);
 await expect.poll(async()=>{const s=await page.evaluate(()=>JSON.parse(localStorage.getItem('liquidbiopsy.web.uiState.v1')));return s.conversations.find(c=>c.id===s.activeConversationId)?.runState?.sourcePaths;}).toEqual([join(root,'data','a'),join(root,'data','b')]);
 await page.reload();await expect(page.locator('.source-card')).toHaveCount(2);
 await page.getByRole('button',{name:'Delete Linked tasks',exact:true}).click();
 await expect(page.getByRole('button',{name:'Delete Linked tasks',exact:true})).toHaveCount(0);
 for(const id of ['a','b'])await expect(page.getByRole('button',{name:`Delete Task ${id}`,exact:true})).toBeVisible();
 await page.reload();
 for(const id of ['a','b'])await expect(page.getByRole('button',{name:`Delete Task ${id}`,exact:true})).toBeVisible();
 const parentStatus=await api('/api/conversations/status','POST',{ids:['a','b']});
 assert.ok(parentStatus.conversations.every(c=>c.status==='active'));
 // Repair old cached states whose active conversation group was lost.
 await page.evaluate(()=>{const k='liquidbiopsy.web.uiState.v1',s=JSON.parse(localStorage.getItem(k));s.workspaces=[];localStorage.setItem(k,JSON.stringify(s));});
 await page.reload();
 for(const id of ['a','b'])await expect(page.getByRole('button',{name:`Delete Task ${id}`,exact:true})).toBeVisible();
 for(const width of [800,390]){await page.setViewportSize({width,height:900});assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth),width);}
 assert.deepEqual(errors,[]);
 console.log('PASS: two-task threshold, cancel, keyboard, running-task exclusion, recoverable 409, new-task navigation, honest no-key failure, snapshot persistence, parent navigation and responsive layout.');
}catch(e){console.error(log.slice(-1500));throw e;}finally{await browser?.close();server.kill('SIGTERM');await new Promise(r=>server.once('exit',r));await rm(root,{recursive:true,force:true});}
