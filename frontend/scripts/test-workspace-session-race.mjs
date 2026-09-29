import assert from 'node:assert/strict';
import {spawn} from 'node:child_process';
import {mkdtemp,mkdir,writeFile,rm,realpath} from 'node:fs/promises';
import {tmpdir} from 'node:os';
import {join,resolve} from 'node:path';
import {createServer} from 'node:net';
import {chromium,expect} from '@playwright/test';
const repo=resolve(import.meta.dirname,'../..');
const root=await realpath(await mkdtemp(join(tmpdir(),'liquid-session-race-')));
const a=join(root,'data','a'),b=join(root,'data','b');
for(const path of [a,b]){await mkdir(path,{recursive:true});await writeFile(join(path,'README.txt'),'Disposable dataset folder for navigation regression.');}
const reserve=createServer();await new Promise(r=>reserve.listen(0,'127.0.0.1',r));const port=reserve.address().port;await new Promise(r=>reserve.close(r));
const url=`http://127.0.0.1:${port}`;
const server=spawn(process.env.LIQUID_AGENT_PYTHON||'python',['-m','uvicorn','liquidbiopsy_agent.web.app:app','--host','127.0.0.1','--port',String(port)],{cwd:repo,env:{...process.env,PYTHONPATH:join(repo,'src'),LIQUIDBIOPSY_CONFIG_DIR:join(root,'config'),LIQUID_BIOPSY_DATA_ROOT:join(root,'data'),LIQUID_BIOPSY_TASK_STATE_ROOT:join(root,'state'),LIQUID_BIOPSY_CONVERSATION_OUTPUT_ROOT:join(root,'outputs'),LIQUID_AGENT_USER_MEMORY_ROOT:join(root,'memory'),LIQUID_BIOPSY_SKILLS_ROOT:join(root,'skills'),LIQUIDBIOPSY_LLM_PROVIDER:'none',OPENAI_API_KEY:'',LIQUIDBIOPSY_LLM_API_KEY:'',GEMINI_API_KEY:'',GOOGLE_API_KEY:'',LIQUID_AGENT_DISABLE_PAGE_CLOSE_MONITOR:'1'},stdio:['ignore','pipe','pipe']});
let log='',browser,release;server.stdout.on('data',d=>log+=d);server.stderr.on('data',d=>log+=d);
try{
 for(let i=0;i<150;i++){try{if((await fetch(url+'/api/system/health')).ok)break;}catch{}if(i===149)throw Error('Startup failed');await new Promise(r=>setTimeout(r,100));}
 browser=await chromium.launch({headless:true});const context=await browser.newContext({viewport:{width:1440,height:1000}});
 const artifact={name:'autopilot_report_restored.md',path:join(b,'autopilot_report_restored.md'),mime:'text/markdown',size_bytes:25};
 await writeFile(artifact.path,'# Restored report\n\nEvidence.');
 const results={conversation_id:'race-b',dataset_resolved:b,artifacts:[artifact]};
 const history={id:'restored-result',createdAt:new Date().toISOString(),label:'Restored report',artifactCount:1,signature:'restored',sessionId:'expired-preview-session',selectedArtifactPath:artifact.path,payload:results};
 await context.addInitScript(({a,b,artifact,results,history})=>localStorage.setItem('liquidbiopsy.web.uiState.v1',JSON.stringify({conversations:[{id:'race-a',title:'Task A',workspaceId:a,messages:[],runState:{sourcePaths:[a]}},{id:'race-b',title:'Task B',workspaceId:b,messages:[],runState:{sourcePaths:[b],results,resultsSessionId:'expired-preview-session',resultsHistory:[history],activeResultsSnapshotId:history.id,selectedArtifact:artifact,rightPanelMode:'results',resultsOpen:true}}],workspaces:[{id:a,path:a,name:'a'},{id:b,path:b,name:'b'}],activeConversationId:'race-a',activeWorkspaceId:a,trashedConversations:[]})),{a,b,artifact,results,history});
 const page=await context.newPage();const expiredPreviewRequests=[];page.on('request',request=>{if(request.url().includes('/expired-preview-session/'))expiredPreviewRequests.push(request.url());});let notify;const started=new Promise(r=>notify=r);const gate=new Promise(r=>release=r);
 await page.route('**/api/session',async route=>{if(route.request().method()==='POST'&&route.request().postDataJSON()?.conversation_id==='race-a'){notify();await gate;}await route.continue();});
 await page.goto(url+'/#/agent');await started;
 await page.locator('.conversation-main').filter({hasText:'Task B'}).click();
 await expect(page.locator('.source-card').filter({hasText:b})).toBeVisible({timeout:10000});
 const lateSession=page.waitForResponse(r=>r.url().endsWith('/api/session')&&r.request().method()==='POST'&&r.request().postDataJSON()?.conversation_id==='race-a',{timeout:10000});
 release();await lateSession;await expect(page.locator('.conversation-row.active')).toContainText('Task B');
 await expect.poll(async()=>{const s=JSON.parse(await page.evaluate(()=>localStorage.getItem('liquidbiopsy.web.uiState.v1')));return s.conversations.find(c=>c.id==='race-b')?.runState?.sourcePaths;}).toEqual([b]);
 await expect(page.locator('.source-card')).toHaveCount(1);await expect(page.locator('.source-card')).toContainText(b);
 assert.deepEqual(expiredPreviewRequests,[], 'restored reports must wait for a current session instead of fetching with expired snapshot session IDs');
 console.log('PASS: switching tasks during pending session creation restores the new source; late responses cannot replace it; restored report previews never use expired session IDs.');
}finally{release?.();await browser?.close();server.kill('SIGTERM');await new Promise(r=>server.exitCode!==null?r():server.once('exit',r));await rm(root,{recursive:true,force:true});if(log.includes('Traceback'))console.error(log.slice(-2000));}
