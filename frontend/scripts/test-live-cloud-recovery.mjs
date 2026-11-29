// Explicit --live-openai opt-in; small real model calls with no research files.
import assert from 'node:assert/strict';
import {spawn} from 'node:child_process';
import {createServer} from 'node:net';
import {mkdtemp,writeFile} from 'node:fs/promises';
import {tmpdir} from 'node:os';
import {resolve,join} from 'node:path';
import {chromium,expect} from '@playwright/test';
assert.ok(process.argv.includes('--live-openai'),'This paid test requires explicit --live-openai.');
const root=resolve(import.meta.dirname,'../..'),qa=await mkdtemp(join(tmpdir(),'liquid-live-recovery-'));
const reserve=createServer();await new Promise(r=>reserve.listen(0,'127.0.0.1',r));const port=reserve.address().port;await new Promise(r=>reserve.close(r));
const base=`http://127.0.0.1:${port}`;
const server=spawn(process.env.LIQUID_AGENT_PYTHON||'python',[resolve(root,'tests/support/live_cloud_ui_server.py'),'--port',String(port),'--live-openai'],{cwd:root,env:{...process.env,PYTHONPATH:resolve(root,'src')},stdio:['ignore','pipe','pipe']});
let log='',browser;server.stdout.on('data',d=>log+=d);server.stderr.on('data',d=>log+=d);
const receipts=[];
try{
 for(let i=0;i<150;i++){try{if((await fetch(base+'/api/system/health')).ok)break;}catch{}if(i===149)throw Error('Live QA service failed to start');await new Promise(r=>setTimeout(r,200));}
 browser=await chromium.launch({headless:true});const page=await browser.newPage({viewport:{width:1440,height:1000}});const errors=[];page.on('pageerror',e=>errors.push(e.message));
 await page.goto(base+'/#/agent');
 const config=await(await fetch(base+'/api/llm/config')).json();assert.equal(config.status.provider,'openai');
 const model=config.status.model;
 const choice=config.model_choices.find(item=>item.provider==='openai' && (item.resolved_model===model || item.model===model));
 assert.ok(choice?.label,'Configured OpenAI model must be selectable by its display name');
 const input=page.getByRole('textbox',{name:'Message LiquidBiopsy',exact:true});
 async function send(text,failed=false){
   const before=await page.locator('.message.agent').count();await input.fill(text);await page.getByRole('button',{name:'Send message',exact:true}).click();
   await expect(page.locator('.message.agent')).toHaveCount(before+1,{timeout:180000});
   await expect(page.getByRole('button',{name:'Send message',exact:true})).toBeVisible({timeout:180000});
   const body=await page.locator('.message.agent').last().innerText();
   assert.equal(body.includes('Turn failed'),failed,body);receipts.push({prompt:text,response:body});return body;
 }
 const first=await send('For this cfRNA QC discussion, remember the study code ORCHID-27. Explain zero counts versus missing measurements in fewer than 90 words. Do not run analyses or change skills.');
 assert.match(first.toLowerCase(),/zero/);assert.match(first.toLowerCase(),/missing/);
 await page.screenshot({path:join(qa,'01-real-openai-answer.png')});
 const reserveOffline=createServer();await new Promise(r=>reserveOffline.listen(0,'127.0.0.1',r));const offlinePort=reserveOffline.address().port;await new Promise(r=>reserveOffline.close(r));
 assert.equal((await fetch(base+'/api/llm/local',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({id:'offline-safety-test',model:'unavailable-local-test',base_url:`http://127.0.0.1:${offlinePort}/v1`})})).status,200);
 await page.reload();await page.getByRole('button',{name:'Select LLM',exact:true}).click();await page.getByRole('menuitem').filter({hasText:'unavailable-local-test'}).click();
 const failure=await send('Explain the same QC distinction in one sentence. Do not run tools or change skills.',true);assert.match(failure,/No.*fallback/i);
 assert.equal((await(await fetch(base+'/api/llm/config')).json()).active_provider,'local');
 await page.screenshot({path:join(qa,'02-local-offline-no-fallback.png')});
 await page.getByRole('button',{name:'Select LLM',exact:true}).click();await page.getByRole('menuitem').filter({has:page.getByText(choice.label,{exact:true})}).first().click();
 const resumed=await send('What study code did I give you in my first message? Repeat it exactly, then give one reason not to replace missing measurements with zeros. Keep the answer under 60 words. Do not run analyses or change skills.');
 assert.match(resumed,/ORCHID-27/);await page.screenshot({path:join(qa,'03-cloud-context-restored.png')});
 await page.getByRole('button',{name:'Portal home',exact:true}).click();await page.getByRole('link',{name:'Try it',exact:true}).first().click();
 await page.waitForURL('**/#/agent',{timeout:20000});await expect(page.locator('.message.agent').last()).toContainText('ORCHID-27');
 await page.reload();await expect(page.locator('.message.agent').last()).toContainText('ORCHID-27');
 assert.deepEqual(errors,[]);console.log(JSON.stringify({passed:true,qa,model,real_cloud_turns:2,unavailable_local_turns:1}));
}finally{
 await writeFile(join(qa,'receipts.json'),JSON.stringify(receipts,null,2));await browser?.close();server.kill('SIGTERM');
 await new Promise(r=>server.exitCode!==null?r():server.once('exit',r));await writeFile(join(qa,'server.log'),log);
 console.log('QA artifacts:',qa);
}
