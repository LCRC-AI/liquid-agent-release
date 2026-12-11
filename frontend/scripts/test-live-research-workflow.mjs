// Opt-in browser regression on caller-supplied copies of public research inputs.
import assert from 'node:assert/strict';
import {spawn} from 'node:child_process';
import {createServer} from 'node:net';
import {mkdir,writeFile,readdir} from 'node:fs/promises';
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
 const outputs=async suffix=>(await readdir(join(qa,'state'),{recursive:true})).filter(p=>p.endsWith(suffix));
 await folder('cfRNA');
 await send('01-rna-plan','I am reviewing the attached public cfRNA counts from 73 samples (54 CRC, 19 healthy), restricted to 1200 features for this engineering check. Inspect the declared assay and create a plan containing only QC with PCA and a heatmap. Explain the prerequisites and limits. Do not run it yet.');
 const run=page.getByRole('button',{name:'Run next step',exact:true});
 if(!await run.isVisible())await page.locator('.plan-drawer .drawer-head').click();
 await action('02-rna-qc-button',()=>run.click());
 assert.ok((await outputs('projection.png')).length>0,'QC must produce a real PCA, not just a completed response.');
 await send('03-rna-de','Continue from that QC. Run the supported CRC versus healthy differential analysis once, retain fitting diagnostics and publish a report with the PCA, differential effect figure and numerical summary. Do not treat this feature slice as a biomarker validation cohort.');
 await expect(page.locator('.figure-viewer img').first()).toBeVisible({timeout:30000});
 await action('04-result-ask',()=>page.locator('.artifact-feedback-actions').getByRole('button',{name:'Ask',exact:true}).click());
 await page.reload();await expect(page.locator('.message.agent').last()).toBeVisible();await save('05-reload-results');
 await page.getByRole('button',{name:'New chat',exact:true}).click();await folder('miRNA');
 await send('06-prediction-inspect','Inspect the explicit miRNA prediction contract. Explain the fixed training and holdout sizes, the measurement type and any patient-independence limits. Do not fit yet.');
 await send('07-prediction-run','Run the declared frozen prediction study now. Keep feature selection, scaling and threshold selection within training. Report the selected model, held-out AUROC, Brier score, actual sensitivity and specificity, and counts of false positives and negatives. Publish a report with ROC and calibration figures. Distinguish internal holdout from clinical validation.');
 await expect(page.locator('.result-drawer')).toContainText('Frozen validation ROC');
 await expect(page.locator('.result-drawer')).toContainText('Frozen validation calibration');
 const fitted=await outputs('frozen_training.json');assert.ok(fitted.length>0);
 await send('08-prediction-readback','Reopen the saved prediction summary and check the selected model metrics against your previous answer, especially actual specificity versus its training target. Use the completed files without refitting. Explain any discrepancy and confirm what remains unverified.');
 assert.deepEqual(await outputs('frozen_training.json'),fitted,'Reading the saved summary must not refit');
 await page.getByRole('button',{name:'Select tasks',exact:true}).click();const checks=page.getByRole('checkbox');assert.equal(await checks.count(),2);await checks.nth(0).check();await checks.nth(1).check();
 await page.getByRole('button',{name:'Link selected tasks',exact:true}).click();await expect(page.locator('.linked-context-sources button')).toHaveCount(2,{timeout:30000});await expect(page.getByRole('button',{name:'Send message',exact:true})).toBeVisible({timeout:300000});await save('09-linked-handoff');
 await send('10-linked-review','Using both task handoffs and their verified outputs, write an integrated methods review: compare what the cfRNA association analysis and the miRNA holdout prediction establish, their distinct denominators and limits, and the next validation required for each. They are different studies: do not merge samples, pool accuracy or claim independent replication. Save this substantial review in Results, without repeating the parent computations.');
 await page.getByRole('button',{name:'Portal home',exact:true}).click();await page.getByRole('link',{name:'Try it',exact:true}).first().click();await page.waitForURL('**/#/agent');await page.reload();await expect(page.locator('.linked-context-sources button')).toHaveCount(2);await save('11-restored-linked-task');
 assert.deepEqual(errors,[]);await writeFile(join(qa,'passed.json'),JSON.stringify({passed:true,receipts:receipts.length}));
}finally{
 if(page){await page.screenshot({path:join(qa,'last-state.png')}).catch(()=>{});await writeFile(join(qa,'last-state.txt'),await page.locator('body').innerText().catch(()=>''));}
 await writeFile(join(qa,'receipts.json'),JSON.stringify(receipts,null,2));await browser?.close();server.kill('SIGTERM');await new Promise(r=>server.exitCode!==null?r():server.once('exit',r));await writeFile(join(qa,'server.log'),log);
}
