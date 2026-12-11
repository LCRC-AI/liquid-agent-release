// Actual local upload/server + browser payload/reload/reselection, no LLM calls.
import assert from 'node:assert/strict';
import {spawn} from 'node:child_process';
import {mkdtemp,writeFile,rm,mkdir,readFile} from 'node:fs/promises';
import {tmpdir} from 'node:os';
import {join,resolve} from 'node:path';
import {fileURLToPath} from 'node:url';
import {createServer} from 'node:net';
import {chromium,expect} from '@playwright/test';
const repo=resolve(fileURLToPath(new URL('../..',import.meta.url)));
const root=await mkdtemp(join(tmpdir(),'liquid-upload-attachment-ui-'));
await mkdir(join(root,'data'));
const reserve=createServer();await new Promise(r=>reserve.listen(0,'127.0.0.1',r));
const port=reserve.address().port;await new Promise(r=>reserve.close(r));
assert.notEqual(port,8765);
const url=`http://127.0.0.1:${port}`,owner='explicit-upload-browser-fixture';
const env={...process.env,LIQUIDBIOPSY_CONFIG_DIR:join(root,'config'),LIQUID_BIOPSY_DATA_ROOT:join(root,'data'),
 LIQUID_BIOPSY_TASK_STATE_ROOT:join(root,'state'),LIQUID_BIOPSY_CONVERSATION_OUTPUT_ROOT:join(root,'outputs'),
 LIQUID_BIOPSY_SKILLS_ROOT:join(root,'skills'),LIQUID_BIOPSY_USER_INFO_ROOT:join(root,'user-info'),
 LIQUIDBIOPSY_LLM_PROVIDER:'none',OPENAI_API_KEY:'',GEMINI_API_KEY:'',GOOGLE_API_KEY:'',LIQUIDBIOPSY_LLM_API_KEY:'',
 PYTHONDONTWRITEBYTECODE:'1',LIQUID_AGENT_DISABLE_PAGE_CLOSE_MONITOR:'1'};
delete env.LIQUID_AGENT_USER_DATA_DIR;
const csv='sample_id,patient_id,gene,chrom,pos,ref,alt,vaf\nS1,P1,GENE1,chr1,123,A,C,0.12\nS2,P1,GENE2,chr1,234,G,T,0.23\n';
const filename='invented-private-upload.csv';await writeFile(join(root,filename),csv);
const python=process.env.LIQUID_AGENT_PYTHON||'python';
let browser,context,server,log='',failure;
const api=async(path,method='GET',body)=>{
 const result=await fetch(url+path,{method,headers:{'Content-Type':'application/json'},body:body===undefined?undefined:JSON.stringify(body)});
 assert.equal(result.status,200,await result.clone().text());return result.json();
};
try{
 server=spawn(python,['-B','-m','uvicorn','liquidbiopsy_agent.web.app:app','--host','127.0.0.1','--port',String(port)],{cwd:repo,env,stdio:['ignore','pipe','pipe']});
 server.stdout.on('data',d=>log+=d);server.stderr.on('data',d=>log+=d);
 for(let i=0;i<100;i++){try{await api('/api/system/health');break;}catch(error){if(i===99)throw error;await new Promise(r=>setTimeout(r,100));}}
 browser=await chromium.launch({headless:true});context=await browser.newContext({viewport:{width:1440,height:950}});
 await context.addInitScript(owner=>{if(!localStorage.getItem('liquidbiopsy.web.uiState.v1'))localStorage.setItem('liquidbiopsy.web.uiState.v1',JSON.stringify({
  conversations:[{id:owner,title:'Explicit file upload',workspaceId:null,messages:[],runState:null}],activeConversationId:owner,
  workspaces:[],trashedConversations:[],activeWorkspaceId:null}));},owner);
 const page=await context.newPage(),errors=[],requests=[],requestSessions=[];
 page.on('pageerror',e=>errors.push(e.message));
 page.on('console',message=>{if(message.type()==='error')errors.push(message.text());});
 let next=0;
 await page.route('**/message/job',route=>{
  requests.push(route.request().postDataJSON());next++;
  requestSessions.push(new URL(route.request().url()).pathname.split('/')[3]);
  return route.fulfill({json:{job_id:`upload-wire-${next}`,status:'queued'}});
 });
 await page.route('**/api/jobs/upload-wire-*',route=>route.fulfill({json:{status:'completed',result:{runtime:'codex',route:'chat',reply:'The explicitly selected uploaded table was structurally reviewed. No analysis started.'}}}));
 await page.route('**/api/jobs/upload-wire-*/events',async route=>{
  if(route.request().url().includes('upload-wire-2/'))await new Promise(resolve=>setTimeout(resolve,500));
  await route.fulfill({contentType:'text/event-stream',body:'data: {"kind":"agent_turn_started"}\n\ndata: {"kind":"done"}\n\n'});
 });
 await page.goto(url+'/#/agent');
 const loaded=await page.locator('script[type="module"]').evaluateAll(elements=>elements.map(e=>e.getAttribute('src')));
 console.log('Loaded frontend bundles:',JSON.stringify(loaded));
 const choose=page.waitForEvent('filechooser');await page.getByRole('button',{name:'Attach image or file',exact:true}).click();await (await choose).setFiles(join(root,filename));
 await expect(page.getByRole('button',{name:`Remove ${filename}`,exact:true})).toBeVisible();
 const prompt='Inspect only the current uploaded CSV. Do not analyze, plan or read other files.';
 await page.getByRole('textbox',{name:'Message LiquidBiopsy',exact:true}).fill(prompt);
 await page.getByRole('button',{name:'Send message',exact:true}).click();
 await expect(page.getByRole('button',{name:`Review attachment: ${filename}`,exact:true})).toBeVisible();
 await expect(page.locator('.agent-live-preview')).toHaveCount(0);
 const chip=page.getByRole('button',{name:`Review attachment: ${filename}`,exact:true});
 await expect(chip).toHaveCSS('appearance','none');
 await expect(chip).toHaveCSS('border-radius','9px');
 await expect(chip).toHaveCSS('white-space','normal');
 const font=await chip.evaluate(button=>parseFloat(getComputedStyle(button).fontSize));
 assert.ok(font>=10&&font<=12);
 const resting=await chip.evaluate(button=>getComputedStyle(button).backgroundColor);
 await chip.hover();await expect.poll(()=>chip.evaluate(button=>getComputedStyle(button).backgroundColor)).not.toBe(resting);
 await page.mouse.move(0,0);await chip.focus();
 await page.keyboard.press('Tab');await page.keyboard.press('Shift+Tab');
 await expect(chip).toBeFocused();
 await expect(chip).toHaveCSS('outline-style','solid');await expect(chip).toHaveCSS('outline-width','2px');
 assert.equal(requests.length,1);assert.equal(requests[0].message,prompt);
 assert.equal(requests[0].thread_id,owner);assert.equal(requests[0].attachment_ids.length,1);
 const id=requests[0].attachment_ids[0];assert.match(id,/^upload:[0-9a-f]{32}$/);
 assert.deepEqual(requests[0].image_paths,[]);
 assert.ok(!JSON.stringify(requests[0]).includes(filename)&&!JSON.stringify(requests[0]).includes(root));
 const ui=await page.evaluate(()=>JSON.parse(localStorage.getItem('liquidbiopsy.web.uiState.v1')));
 const receipt=ui.conversations.find(c=>c.id===owner).messages.find(m=>m.files?.length).files[0];
 assert.equal(receipt.attachment_id,id);assert.equal(await readFile(receipt.path,'utf8'),csv);
 const before=await readFile(receipt.path);
 const sourceState=await api(`/api/session/${requestSessions[0]}`);
 assert.equal(sourceState.active_path,null);assert.deepEqual(sourceState.data_sources,[]);
 const sessions=await page.evaluate(()=>JSON.parse(localStorage.getItem('liquidbiopsy.web.uiState.v1')));
 assert.equal(sessions.conversations.find(c=>c.id===owner).workspaceId,null);
 await page.reload();
 await expect(page.getByRole('button',{name:`Review attachment: ${filename}`,exact:true})).toBeVisible();
 await page.getByRole('button',{name:`Review attachment: ${filename}`,exact:true}).click();
 await expect.poll(()=>requests.length).toBe(2);
 await expect(page.locator('.chat-file-attachment').first()).toBeDisabled();
 await expect(page.locator('.chat-file-attachment').first()).toHaveCSS('opacity','0.5');
 assert.deepEqual(requests[1].attachment_ids,[id]);
 assert.ok(!JSON.stringify(requests[1]).includes(filename)&&!JSON.stringify(requests[1]).includes(root));
 await expect(page.locator('.agent-live-preview')).toHaveCount(0);
 assert.deepEqual(await readFile(receipt.path),before);
 const afterState=await api(`/api/session/${requestSessions[1]}`);
 assert.equal(afterState.active_path,null);assert.deepEqual(afterState.data_sources,[]);
 await page.setViewportSize({width:390,height:850});
 assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth),390);
 const boxes=await page.locator('.chat-file-attachments button').evaluateAll(buttons=>buttons.map(button=>button.getBoundingClientRect().right));
 assert.ok(boxes.every(right=>right<=390.5));
 // A long local display name wraps inside the message instead of hiding its action.
 await page.locator('.chat-file-attachment').first().evaluate(button=>button.textContent='Review attachment: '+('a-very-long-local-research-file-name-'.repeat(5))+'.csv');
 const long=await page.locator('.chat-file-attachment').first().boundingBox();
 assert.ok(long.x+long.width<=390.5&&long.height>28);
 // Malformed receipt must restore the draft and never submit another turn.
 await page.route('**/uploads',route=>route.fulfill({json:{files:[{name:filename,path:'/private/tmp/untrusted.csv',mime:'text/csv',size_bytes:csv.length}]}}));
 const badChoose=page.waitForEvent('filechooser');await page.getByRole('button',{name:'Attach image or file',exact:true}).click();await (await badChoose).setFiles(join(root,filename));
 await page.getByRole('textbox',{name:'Message LiquidBiopsy',exact:true}).fill('Inspect this explicit file.');
 await page.getByRole('button',{name:'Send message',exact:true}).click();
 await expect(page.getByRole('textbox',{name:'Message LiquidBiopsy',exact:true})).toHaveValue('Inspect this explicit file.');
 await expect(page.getByRole('button',{name:`Remove ${filename}`,exact:true})).toBeVisible();
 assert.equal(requests.length,2);assert.deepEqual(errors,[]);
 console.log('PASS: genuine upload receipt, opaque current-message payload, no source registration, reload/explicit single-file reselection, unchanged uploaded file, 390px layout, malformed-response draft restoration; mock job only, no LLM or scientific execution.');
}catch(error){failure=error;console.error(log);throw error;}
finally{
 await context?.close();await browser?.close();
 if(server&&server.exitCode===null){server.kill('SIGTERM');await new Promise(resolve=>{server.once('exit',resolve);const timer=setTimeout(()=>{if(server.exitCode===null)server.kill('SIGKILL');},5000);timer.unref();});}
 await rm(root,{recursive:true,force:true});
 console.log('Cleanup: owned preview/API process and scratch removed; reserved port 8765 was not used.');
}
