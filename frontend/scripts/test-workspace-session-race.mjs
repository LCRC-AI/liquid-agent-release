import assert from 'node:assert/strict';
import {spawn} from 'node:child_process';
import {mkdtemp,mkdir,writeFile,rm,realpath,readdir} from 'node:fs/promises';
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
 // Observe storage writes during hydration. A reload between two writes must retain task history.
 await context.addInitScript(() => {
   window.emptyHistoryWrites = 0;
   const setItem = Storage.prototype.setItem;
   Storage.prototype.setItem = function(key, value) {
     if (key === 'liquidbiopsy.web.uiState.v1' && this.getItem(key)) {
       const previous = JSON.parse(this.getItem(key));
       if (previous.conversations?.length && JSON.parse(value).conversations?.length === 0) window.emptyHistoryWrites++;
     }
     return setItem.call(this, key, value);
   };
 });
 const page=await context.newPage();
 const unverifiedPreviews=[];
 page.on('request', request => {
   const url = new URL(request.url());
   if (url.searchParams.get('path') === artifact.path && /\/(file|artifact)$/.test(url.pathname)) unverifiedPreviews.push(url.pathname);
 });
 const expiredPreviewRequests=[];page.on('request',request=>{if(request.url().includes('/expired-preview-session/'))expiredPreviewRequests.push(request.url());});let notify;const started=new Promise(r=>notify=r);const gate=new Promise(r=>release=r);
 await page.route('**/api/session',async route=>{if(route.request().method()==='POST'&&route.request().postDataJSON()?.conversation_id==='race-a'){notify();await gate;}await route.continue();});
 await page.goto(url+'/#/agent');await started;
 await page.locator('.conversation-main').filter({hasText:'Task B'}).click();
 await expect(page.locator('.source-card').filter({hasText:b})).toBeVisible({timeout:10000});
 const lateSession=page.waitForResponse(r=>r.url().endsWith('/api/session')&&r.request().method()==='POST'&&r.request().postDataJSON()?.conversation_id==='race-a',{timeout:10000});
 release();await lateSession;await expect(page.locator('.conversation-row.active')).toContainText('Task B');
 await expect.poll(async()=>{const s=JSON.parse(await page.evaluate(()=>localStorage.getItem('liquidbiopsy.web.uiState.v1')));return s.conversations.find(c=>c.id==='race-b')?.runState?.sourcePaths;}).toEqual([b]);
 await expect(page.locator('.source-card')).toHaveCount(1);await expect(page.locator('.source-card')).toContainText(b);
 assert.equal(await page.evaluate(() => window.emptyHistoryWrites), 0, 'mounting cannot overwrite a saved task list with the initial empty render');
 assert.deepEqual(unverifiedPreviews, [], 'a restored snapshot may preview files only after the new session returns registered results');
 assert.deepEqual(expiredPreviewRequests,[], 'restored reports must wait for a current session instead of fetching with expired snapshot session IDs');
 console.log('PASS: switching tasks during pending session creation restores the new source; late responses cannot replace it; restored report previews never use expired session IDs.');
 await context.close();
 const inputContext=await browser.newContext();
 const inputPage=await inputContext.newPage();
 await inputPage.goto(url+'/#/agent');
 const newChat=inputPage.getByRole('button',{name:'New chat',exact:true}).first();
 await newChat.click();
 await expect(inputPage.getByRole('button',{name:'Close new chat dialog'})).toBeFocused();
 await inputPage.keyboard.press('Tab');
 assert.ok(await inputPage.evaluate(()=>Boolean(document.activeElement?.closest('dialog[open]'))));
 await inputPage.keyboard.press('Escape');
 await expect(inputPage.getByRole('dialog')).toHaveCount(0);
 await expect(newChat).toBeFocused();
 const pathInput=inputPage.getByRole('textbox',{name:'Add data source path'});
 const addPath=inputPage.getByRole('button',{name:'Add pasted source path'});
 const activeDirectory=join(root,'state','conversation-index','active');
 const activeBefore=await readdir(activeDirectory);
 await pathInput.fill(join(root,'does-not-exist'));
 await addPath.click();
 await expect(inputPage.getByRole('alert')).toContainText('does not exist');
 assert.deepEqual((await readdir(activeDirectory)).sort(),activeBefore.sort(),'Rejected source must not register an orphan task on disk.');
 await expect(inputPage.locator('.conversation-row')).toHaveCount(0);
 await inputPage.reload();
 await expect(inputPage.locator('.conversation-row')).toHaveCount(0);
 // Hold first-source discovery while the user writes and presses Enter in the composer.
 // A DOM requestSubmit() from the keyboard does not honor a disabled submit button.
 let markAttachmentStarted;
 const attachmentStarted = new Promise(resolve => { markAttachmentStarted = resolve; });
 const resumeAttachment = new Promise(resolve => { release = resolve; });
 const sessionOwners = [];
 await inputPage.route('**/api/session', async route => {
   if (route.request().method() === 'POST') {
     sessionOwners.push(route.request().postDataJSON().conversation_id);
     if (sessionOwners.length === 1) {
       markAttachmentStarted();
       await resumeAttachment;
     }
   }
   await route.continue();
 });
 await pathInput.fill(a);
 await pathInput.press('Enter');
 await attachmentStarted;
 const composer = inputPage.getByRole('textbox', { name: 'Message LiquidBiopsy' });
 const prompt = 'What can we learn from this attached source?';
 await composer.fill(prompt);
 await expect(inputPage.getByRole('button', { name: 'Send message' })).toBeDisabled();
 await composer.press('Enter');
 await expect(composer).toHaveValue(prompt);
 assert.equal(sessionOwners.length, 1, 'A pending source attachment must retain the first question draft.');
 release();
 await expect(inputPage.locator('.source-card')).toContainText(a);
 await expect(inputPage.locator('.conversation-row')).toHaveCount(1);
 const send = inputPage.getByRole('button', { name: 'Send message' });
 await expect(send).toBeEnabled();
 const submitted = inputPage.waitForRequest(r => r.method() === 'POST' &&
   /\/api\/session\/[^/]+\/message\/job$/.test(new URL(r.url()).pathname));
 await composer.press('Enter');
 const request = await submitted;
 const submittedSession = new URL(request.url()).pathname.split('/')[3];
 const sessionInfo = await (await inputPage.request.get(url+'/api/session/'+submittedSession)).json();
 assert.equal(sessionInfo.conversation_id, sessionOwners[0]);
 assert.equal(sessionInfo.active_path, a);
 assert.equal(sessionOwners.length, 1);
 await expect(inputPage.locator('.conversation-row')).toHaveCount(1);
 await inputContext.close();
 console.log('PASS: Enter retains the draft during first-source attachment, then submits it to the bound session.');
 console.log('PASS: new chat is keyboard modal; rejected sources never enter history; a valid retry creates one bound task.');
 const recoveryContext=await browser.newContext({viewport:{width:1440,height:1000}});
 const recoveryId='expired-turn-conversation';
 const pendingKey=`liquidbiopsy.web.pending-turn.${recoveryId}`;
 await recoveryContext.addInitScript(({b,recoveryId,pendingKey})=>{
  localStorage.setItem('liquidbiopsy.web.uiState.v1',JSON.stringify({conversations:[{id:recoveryId,title:'Interrupted research conversation',workspaceId:b,messages:[{role:'user',body:'Keep this research question for later.'}],runState:{sourcePaths:[b]}}],workspaces:[{id:b,path:b,name:'b'}],activeConversationId:recoveryId,activeWorkspaceId:b,trashedConversations:[]}));
  localStorage.setItem(pendingKey,JSON.stringify({jobId:'expired-turn-job',sessionId:'expired-turn-session',message:'Keep this research question for later.'}));
 },{b,recoveryId,pendingKey});
 const recoveryPage=await recoveryContext.newPage();
 const restartedMessages=[];
 recoveryPage.on('request',request=>{if(request.method()==='POST'&&/\/api\/session\/[^/]+\/message\/job$/.test(new URL(request.url()).pathname))restartedMessages.push(request.url());});
 await recoveryPage.goto(url+'/#/agent');
 await expect(recoveryPage.locator('.message.agent')).toContainText('The local service restarted before this turn could reconnect.');
 await expect.poll(()=>recoveryPage.evaluate(key=>localStorage.getItem(key),pendingKey)).toBeNull();
 await expect(recoveryPage.locator('.source-drawer .source-status')).toContainText('1 source · single',{timeout:8000});
 await expect(recoveryPage.locator('.source-card')).toHaveCount(1);
 await expect(recoveryPage.locator('.source-card')).toContainText(b);
 assert.deepEqual(restartedMessages,[], 'an expired pending turn must restore its sources without automatically rerunning the user message');
 console.log('PASS: a pending turn from a stopped service is cleared; saved sources reconnect without resubmitting the interrupted message.');
 await recoveryContext.close();
}finally{release?.();await browser?.close();server.kill('SIGTERM');await new Promise(r=>server.exitCode!==null?r():server.once('exit',r));await rm(root,{recursive:true,force:true});if(log.includes('Traceback'))console.error(log.slice(-2000));}
