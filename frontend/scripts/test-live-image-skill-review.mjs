// Opt-in browser regression on caller-supplied copies of public research inputs.
import assert from 'node:assert/strict';
import {spawn} from 'node:child_process';
import {createServer} from 'node:net';
import {mkdir,writeFile,readdir,readFile} from 'node:fs/promises';
import {resolve,join} from 'node:path';
import {chromium,expect} from '@playwright/test';
assert.ok(process.argv.includes('--live-openai'));
const data=process.env.LIQUID_QA_DATA,qa=process.env.LIQUID_QA_OUTPUT;
assert.ok(data&&qa,'Provide isolated LIQUID_QA_DATA and LIQUID_QA_OUTPUT directories.');
await mkdir(qa,{recursive:true});
const root=resolve(import.meta.dirname,'../..'),reserve=createServer();
await new Promise(r=>reserve.listen(0,'127.0.0.1',r));const port=reserve.address().port;await new Promise(r=>reserve.close(r));
const base=`http://127.0.0.1:${port}`,server=spawn(process.env.LIQUID_AGENT_PYTHON||'python',[join(root,'tests/support/live_cloud_ui_server.py'),'--live-openai','--port',String(port),'--data-root',data,'--state-root',join(qa,'state')],{cwd:root,env:{...process.env,PYTHONPATH:join(root,'src')},stdio:['ignore','pipe','pipe']});
let log='',browser,page;const receipts=[],errors=[];server.stdout.on('data',d=>log+=d);server.stderr.on('data',d=>log+=d);
try{
 for(let i=0;i<200;i++){try{if((await fetch(base+'/api/system/health')).ok)break;}catch{}if(i===199)throw Error('QA backend failed to start');await new Promise(r=>setTimeout(r,200));}
 browser=await chromium.launch({headless:true});page=await browser.newPage({viewport:{width:1600,height:1000}});page.on('pageerror',e=>errors.push(e.message));
 await page.goto(base+'/#/agent');
 const input=page.getByRole('textbox',{name:'Message LiquidBiopsy',exact:true});
 async function save(label){await writeFile(join(qa,'browser-storage.json'),await page.evaluate(()=>localStorage.getItem('liquidbiopsy.web.uiState.v1')));await page.screenshot({path:join(qa,label+'.png'),animations:'disabled'});await writeFile(join(qa,'receipts.json'),JSON.stringify(receipts,null,2));console.log(label,flush());}
 function flush(){return new Date().toISOString();}
 async function action(label,perform){const before=await page.locator('.message.agent').count();await perform();await expect.poll(()=>page.locator('.message.agent').count(),{timeout:300000}).toBeGreaterThan(before);await expect(page.getByRole('button',{name:'Send message',exact:true})).toBeVisible({timeout:300000});const answer=await page.locator('.message.agent').last().innerText();receipts.push({label,answer});await save(label);assert.ok(!answer.includes('Turn failed'),answer);return answer;}
 async function send(label,text){receipts.push({label,prompt:text});return action(label,async()=>{await input.fill(text);await page.getByRole('button',{name:'Send message',exact:true}).click();});}
async function folder(name){const start=page.getByRole('dialog',{name:'New chat',exact:true});if(await start.isVisible()){await start.getByRole('button',{name:'Choose folder',exact:true}).click();}else{const panel=page.locator('.source-drawer .drawer-head');if(await panel.getAttribute('aria-expanded')!=='true')await panel.click();await page.getByRole('button',{name:'Choose source folder',exact:true}).click();}const dialog=page.getByRole('dialog',{name:'Choose a dataset folder'});await dialog.getByRole('option').filter({hasText:name}).click();await dialog.getByRole('button',{name:'Use this folder',exact:true}).click();await expect(dialog).toHaveCount(0);await expect(page.locator('.source-card').first()).toBeVisible({timeout:30000});}

 const figures=JSON.parse(await readFile(process.env.LIQUID_QA_FIGURES,'utf8'));
 const chooser=page.waitForEvent('filechooser');await page.getByRole('button',{name:'Attach image or file',exact:true}).click();await (await chooser).setFiles(figures);
 await expect(page.locator('.image-disclosure')).toContainText('2/4 images');await save('01-two-real-figures');
 const answer=await send('02-multimodal-answer','These two figures come from the same public cfRNA engineering subset. Compare what their PCA and differential-expression views can and cannot tell us. Explain why separation or apparent effect size is not clinical validation. Do not infer unseen patient metadata, change skills, or run an analysis.');
 assert.match(answer,/PCA/i);await expect(page.locator('.message.user .chat-image-attachments img')).toHaveCount(2);
 await page.reload();await expect(page.locator('.message.user .chat-image-attachments img')).toHaveCount(2);await save('03-images-after-reload');
 await send('04-skill-draft','For all my future research reports, I prefer three short findings first, then limitations, then methods. Draft this reusable preference as a change to the scientific-reporting skill for my review; do not apply it yet. This is about report structure only, not changing analyses or scientific conclusions.');
 const title=page.locator('.skill-review-title').first();await expect(title).toBeVisible();await title.click();
 const drawer=page.getByRole('dialog',{name:'Review skill changes'});await expect(drawer.locator('.added').first()).toBeVisible();await save('05-review-diff');
 await drawer.getByRole('button',{name:/Accept all changes to/}).click();await expect(drawer.locator('.skill-diff-hunk.pending')).toHaveCount(0);await save('06-accepted-isolated-preference');
 await page.getByRole('button',{name:'Close skill review',exact:true}).click();
 await send('07-followup-after-review','In one sentence, distinguish an exploratory association from a clinically validated predictor. Do not draft more preferences or run analysis.');
 const order=await page.locator('.conversation-scroll').evaluate(el=>[...el.children].map(x=>({text:x.textContent,review:x.matches('.skill-review-cards')})));
 assert.ok(order.findIndex(x=>x.review)<order.findIndex(x=>x.text.includes('In one sentence, distinguish')),'The review card stays with its original turn');
 await page.reload();await expect(page.locator('.message.user .chat-image-attachments img')).toHaveCount(2);assert.deepEqual(errors,[]);
 await writeFile(join(qa,'passed.json'),JSON.stringify({passed:true,real_multimodal:true,review_accepted_in_isolation:true}));
}finally{
 if(page){await page.screenshot({path:join(qa,'last-state.png')}).catch(()=>{});await writeFile(join(qa,'last-state.txt'),await page.locator('body').innerText().catch(()=>''));}
 await writeFile(join(qa,'receipts.json'),JSON.stringify(receipts,null,2));await browser?.close();server.kill('SIGTERM');await new Promise(r=>server.exitCode!==null?r():server.once('exit',r));await writeFile(join(qa,'server.log'),log);
}
