import assert from 'node:assert/strict';
import {spawn} from 'node:child_process';
import {mkdtemp,readFile,access,rm,realpath} from 'node:fs/promises';
import {tmpdir} from 'node:os';
import {join,resolve} from 'node:path';
import {fileURLToPath} from 'node:url';
import {createServer} from 'node:net';
import {chromium,expect} from '@playwright/test';
const repo=resolve(fileURLToPath(new URL('../..',import.meta.url)));
const root=await realpath(await mkdtemp(join(tmpdir(),'liquid-trash-regression-')));
const reserve=createServer();await new Promise(r=>reserve.listen(0,'127.0.0.1',r));
const port=reserve.address().port;await new Promise(r=>reserve.close(r));
const url=`http://127.0.0.1:${port}`;
const env={...process.env,LIQUIDBIOPSY_CONFIG_DIR:join(root,'config'),LIQUID_BIOPSY_DATA_ROOT:join(root,'data'),
 LIQUID_BIOPSY_TASK_STATE_ROOT:join(root,'state'),LIQUID_BIOPSY_CONVERSATION_OUTPUT_ROOT:join(root,'outputs'),
 LIQUID_BIOPSY_SKILLS_ROOT:join(root,'skills'),LIQUIDBIOPSY_LLM_PROVIDER:'none',OPENAI_API_KEY:'',GEMINI_API_KEY:'',GOOGLE_API_KEY:'',LIQUIDBIOPSY_LLM_API_KEY:'',LIQUID_AGENT_EXIT_ON_PAGE_CLOSE:'0'};
let log='',browser;
const server=spawn(process.env.LIQUID_AGENT_PYTHON||'python',['-m','uvicorn','liquidbiopsy_agent.web.app:app','--host','127.0.0.1','--port',String(port)],{cwd:repo,env,stdio:['ignore','pipe','pipe']});
server.stdout.on('data',d=>log+=d);server.stderr.on('data',d=>log+=d);
const api=async(path,method='GET',body)=>{const r=await fetch(url+path,{method,headers:{'Content-Type':'application/json'},body:body===undefined?undefined:JSON.stringify(body)});assert.equal(r.status,200,await r.clone().text());return r.json();};
const exists=async p=>{try{await access(p);return true;}catch{return false;}};
try{
 for(let i=0;i<100;i++){try{await api('/api/system/health');break;}catch(e){if(i===99)throw e;await new Promise(r=>setTimeout(r,100));}}
 const id='trash-browser-fixture';
 const session=await api('/api/session','POST',{conversation_id:id});
 const uploaded=await api(`/api/session/${session.session_id}/uploads`,'POST',{files:[{name:'notes.txt',content_base64:Buffer.from('fixture upload').toString('base64')}]});
 const originalFile=uploaded.files[0].path;assert.ok(originalFile.startsWith(root));
 browser=await chromium.launch({headless:true});
 const context=await browser.newContext({viewport:{width:1365,height:860}});
 await context.addInitScript(({id})=>localStorage.setItem('liquidbiopsy.web.uiState.v1',JSON.stringify({
  conversations:[{id,title:'Trash lifecycle fixture',workspaceId:null,messages:[{role:'agent',body:'Saved fixture transcript'}],runState:null}],
  activeConversationId:id,workspaces:[],trashedConversations:[],activeWorkspaceId:null,
 })),{id});
 const page=await context.newPage();const errors=[];page.on('pageerror',e=>errors.push(e.message));
 await page.goto(url+'/#/agent');
 await page.getByRole('button',{name:'Delete Trash lifecycle fixture',exact:true}).click();
 await expect(page.getByRole('button',{name:'Delete Trash lifecycle fixture',exact:true})).toHaveCount(0);
 const trash=(await api('/api/conversations/trash')).conversations.find(r=>r.id===id);
 assert.ok(trash.trash_output_root.startsWith(root));
 const moved=join(trash.trash_output_root,originalFile.slice(trash.output_root.length+1));
 assert.equal(await exists(originalFile),false);assert.equal(await readFile(moved,'utf8'),'fixture upload');
 await page.getByRole('button',{name:'Trash',exact:true}).click();
 await page.getByRole('button',{name:'Restore',exact:true}).click();
 await expect(page.getByRole('button',{name:'Delete Trash lifecycle fixture',exact:true})).toBeVisible();
 assert.equal(await readFile(originalFile,'utf8'),'fixture upload');assert.equal(await exists(moved),false);
 await page.getByRole('button',{name:'Delete Trash lifecycle fixture',exact:true}).click();
 await expect(page.getByRole('button',{name:'Delete Trash lifecycle fixture',exact:true})).toHaveCount(0);
 await page.getByRole('button',{name:'Trash',exact:true}).click();
 page.once('dialog',d=>d.accept());
 await page.getByRole('button',{name:'Delete permanently',exact:true}).click();
 await expect(page.getByText('Trash is empty.',{exact:true})).toBeVisible();
 assert.equal(await exists(moved),false);assert.equal(await exists(originalFile),false);
 // Deliberately restore the pre-deletion cache; disk tombstones must win.
 await page.reload();
 await expect(page.getByRole('button',{name:'Delete Trash lifecycle fixture',exact:true})).toHaveCount(0);
 await expect(page.getByText('Saved fixture transcript',{exact:true})).toHaveCount(0);
 await expect(page.getByRole('heading',{name:'Start with a dataset folder, or ask a question first.',exact:true})).toBeVisible();
 const saved=await page.evaluate(()=>JSON.parse(localStorage.getItem('liquidbiopsy.web.uiState.v1')));
 assert.equal(saved.conversations.length,0);assert.deepEqual(errors,[]);
 console.log('PASS: UI trash/restore/purge moves uploads, removes disk files, and rejects resurrected browser cache.');
 const offlineContext=await browser.newContext();
 const offlinePlan={id:'offline-plan',createdAt:'2026-09-11',label:'Cached offline plan',stepCount:1,markdown:'# Cached offline plan',payload:{tasks:[]}};
 await offlineContext.addInitScript(({plan})=>localStorage.setItem('liquidbiopsy.web.uiState.v1',JSON.stringify({
  conversations:[{id:'offline-fixture',title:'Offline fixture',workspaceId:'/offline-disk/source',messages:[],runState:{planSnapshot:plan,rightPanelMode:'plan'}}],
  workspaces:[{id:'/offline-disk/source',path:'/offline-disk/source',name:'Offline source'}],activeConversationId:'offline-fixture',activeWorkspaceId:'/offline-disk/source',
 })),{plan:offlinePlan});
 const offlinePage=await offlineContext.newPage();
 await offlinePage.route('**/api/session',route=>route.fulfill({status:503,json:{detail:'The task data disk is unavailable. Reconnect it and retry.',code:'storage_unavailable'}}));
 await offlinePage.goto(url+'/#/agent');
 await expect(offlinePage.getByText('The task data disk is unavailable. Reconnect it and retry.',{exact:true})).toBeVisible();
 await expect(offlinePage.getByRole('button',{name:/Cached offline plan/})).toHaveCount(0);
 const offlineSaved=await offlinePage.evaluate(()=>JSON.parse(localStorage.getItem('liquidbiopsy.web.uiState.v1')));
 assert.equal(offlineSaved.conversations[0].runState.planSnapshot.id,'offline-plan','Offline UI must preserve the restorable cache');
 console.log('PASS: offline storage shows a retryable error, hides stale plans, and preserves the saved history.');

}catch(e){console.error(log.slice(-7000));throw e;}
finally{await browser?.close();server.kill('SIGTERM');await new Promise(r=>server.exitCode!==null?r():server.once('exit',r));await rm(root,{recursive:true,force:true});}
