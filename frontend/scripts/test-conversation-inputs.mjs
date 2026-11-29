import assert from 'node:assert/strict';
import {spawn} from 'node:child_process';
import {mkdtemp,writeFile,rm,mkdir} from 'node:fs/promises';
import {tmpdir} from 'node:os';
import {join,resolve} from 'node:path';
import {fileURLToPath} from 'node:url';
import {createServer} from 'node:net';
import {chromium,expect} from '@playwright/test';
const repo=resolve(fileURLToPath(new URL('../..',import.meta.url)));
const root=await mkdtemp(join(tmpdir(),'liquid-input-review-'));
await mkdir(join(root,'data'));
const reserve=createServer();await new Promise(r=>reserve.listen(0,'127.0.0.1',r));
const port=reserve.address().port;await new Promise(r=>reserve.close(r));
const url=`http://127.0.0.1:${port}`,id='input-review-fixture';
const env={...process.env,LIQUIDBIOPSY_CONFIG_DIR:join(root,'config'),LIQUID_BIOPSY_DATA_ROOT:join(root,'data'),
 LIQUID_BIOPSY_TASK_STATE_ROOT:join(root,'state'),LIQUID_BIOPSY_CONVERSATION_OUTPUT_ROOT:join(root,'outputs'),
 LIQUID_BIOPSY_SKILLS_ROOT:join(root,'skills'),LIQUIDBIOPSY_LLM_PROVIDER:'none',OPENAI_API_KEY:'',GEMINI_API_KEY:'',GOOGLE_API_KEY:'',LIQUIDBIOPSY_LLM_API_KEY:'',LIQUID_AGENT_DISABLE_PAGE_CLOSE_MONITOR:'1'};
const python=process.env.LIQUID_AGENT_PYTHON||'python';
const runPython=script=>new Promise((resolve,reject)=>{const p=spawn(python,['-c',script],{cwd:repo,env,stdio:['ignore','pipe','pipe']});let out='';p.stdout.on('data',d=>out+=d);p.stderr.on('data',d=>out+=d);p.on('exit',code=>code?reject(Error(out)):resolve(out));});
const png=Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAFAAAAAyCAIAAABET8urAAAAjElEQVR4nO3aoQ2AMBBAUUpYhkkQaMZBMQ4awSSMcxg0CBpI/v1nm7T3U9WkJSKaTNq/B/iawXTpgru/B7j0w1Zrq2Mfb1bT3bDBdAbTGUxnMJ3BdAbTpQt+eB6WZa11UsxTra3eSHfDBtMZTGcwncF0BtMZTGcwncF0BtMZTGcwXbrg4udSOIPp0gWfb0UMYfXg0loAAAAASUVORK5CYII=','base64');
await writeFile(join(root,'fixture.png'),png);
let browser,log='';
const server=spawn(python,['-m','uvicorn','liquidbiopsy_agent.web.app:app','--host','127.0.0.1','--port',String(port)],{cwd:repo,env,stdio:['ignore','pipe','pipe']});
server.stdout.on('data',d=>log+=d);server.stderr.on('data',d=>log+=d);
const api=async(path,method='GET',body)=>{const r=await fetch(url+path,{method,headers:{'Content-Type':'application/json'},body:body===undefined?undefined:JSON.stringify(body)});assert.equal(r.status,200,await r.clone().text());return r.json();};
try{
 for(let i=0;i<100;i++){try{await api('/api/system/health');break;}catch(e){if(i===99)throw e;await new Promise(r=>setTimeout(r,100));}}
 const session=await api('/api/session','POST',{conversation_id:id});
 const upload=await api(`/api/session/${session.session_id}/uploads`,'POST',{files:[{name:'history.png',type:'image/png',content_base64:png.toString('base64')}]});
 const image=upload.files[0];
 await runPython(`from liquidbiopsy_agent.agent.skill_runtime import load_skill
from liquidbiopsy_agent.agent.skill_reviews import propose
key='default:scientific-visualization'
body=load_skill(key)['skills'][-1]['instructions']
line=next(l for l in body.splitlines() if len(l)>50)
propose('${id}',key,[{'before':line,'after':line+' Use concise labels.'},{'before':'','after':'## Display preference\\nUse a blue palette.'}],'Reusable presentation preference.','Prefer concise labels and blue plots.','Prefer concise labels and blue plots.')`);
 browser=await chromium.launch({headless:true});const context=await browser.newContext({viewport:{width:1440,height:950}});
 await context.addInitScript(({id,image})=>localStorage.setItem('liquidbiopsy.web.uiState.v1',JSON.stringify({
  conversations:[{id,title:'Inputs and review fixture',workspaceId:null,messages:[{role:'user',body:'Describe this image.',images:[image]},
    {role:'assistant',body:'1. Preserve *all* samples.\n2. Report sensitivity:\n   - effect-size range;\n   - rank stability;\n   - sign reversals.\n3. Retain warnings.'}],runState:null}],
  activeConversationId:id,workspaces:[],trashedConversations:[],activeWorkspaceId:null,
 })),{id,image});
 const page=await context.newPage(),errors=[];page.on('pageerror',e=>errors.push(e.message));
 await page.goto(url+'/#/agent');
 await expect(page.locator('.skill-review-cards')).toBeVisible();
 await expect(page.locator('.conversation-scroll ol > li')).toHaveCount(3);
 await expect(page.locator('.conversation-scroll em')).toHaveText('all');
 await expect(page.locator('.conversation-scroll ol > li ul > li')).toHaveText(['effect-size range;','rank stability;','sign reversals.']);
 const assertCentered=async()=>{
   const box=await page.locator('.send-button').evaluate(button=>{
     const icon=button.querySelector('svg'),b=button.getBoundingClientRect(),i=icon.getBoundingClientRect();
     return {dx:Math.abs(b.x+b.width/2-i.x-i.width/2),dy:Math.abs(b.y+b.height/2-i.y-i.height/2),bw:b.width,iw:i.width};
   });
   assert.ok(box.dx<=.5 && box.dy<=.5,JSON.stringify(box));
   assert.ok(box.iw<box.bw);
 };
 await assertCentered();
 const title=page.locator('.skill-review-title');
 assert.equal(await title.evaluate(e=>getComputedStyle(e).fontWeight),'400');
 assert.equal(await title.evaluate(e=>getComputedStyle(e).fontSize),'12px');
 await title.hover();await expect(title).toHaveCSS('color','rgb(17, 17, 17)');
 // The accepted compact design uses 24px targets; keyboard review remains tested below.
 const reviewWidth=(await page.locator('.skill-review-actions button').first().boundingBox()).width;
 assert.ok(reviewWidth>=24 && reviewWidth<=28);
 await page.getByRole('button',{name:/Scientific Figures and Tables 2 pending/}).click();
 await expect(page.locator('.skill-diff .removed')).toHaveCount(2);
 await expect(page.locator('.skill-diff .added')).toHaveCount(2);
 await page.getByRole('button',{name:'Accept change 1',exact:true}).focus();
 await page.keyboard.press('Enter');
 await expect(page.locator('.skill-diff-hunk.accepted')).toHaveCount(1);
 await expect(page.getByRole('button',{name:'Reject change 2',exact:true})).toBeEnabled();
 await page.getByRole('button',{name:'Reject change 2',exact:true}).focus();await page.keyboard.press('Enter');
 await expect(page.locator('.skill-diff-hunk.accepted')).toHaveCount(1);
 await expect(page.locator('.skill-diff-hunk.rejected')).toHaveCount(1);
 await page.keyboard.press('Escape');
 await expect(page.getByRole('dialog',{name:'Review skill changes'})).toHaveCount(0);
 const reviewed=await api(`/api/agent/threads/${id}/skill-proposals`);
 assert.deepEqual(reviewed.proposals[0].hunks.map(h=>h.status),['accepted','rejected']);
 const loaded=await api('/api/skills/default:scientific-visualization/load');
 assert.ok(loaded.skills.at(-1).instructions.includes('Use concise labels.'));
 assert.ok(!loaded.skills.at(-1).instructions.includes('## Display preference'));
 // Exercise the actual composer with a File-bearing drop, rather than text/URL drag.
 const transfer=await page.evaluateHandle(bytes=>{const dt=new DataTransfer();dt.items.add(new File([new Uint8Array(bytes)],'dropped.png',{type:'image/png'}));return dt;},[...png]);
 await page.locator('.composer').dispatchEvent('drop',{dataTransfer:transfer});
 await expect(page.getByRole('button',{name:'Remove dropped.png',exact:true})).toBeVisible();
 const chooserEvent=page.waitForEvent('filechooser');await page.getByRole('button',{name:'Attach image or file',exact:true}).click();await (await chooserEvent).setFiles(join(root,'fixture.png'));
 await expect(page.getByRole('button',{name:'Remove fixture.png',exact:true})).toBeVisible();
 await page.locator('.composer').evaluate((element,bytes)=>{const data=new DataTransfer();data.items.add(new File([new Uint8Array(bytes)],'pasted.png',{type:'image/png'}));element.dispatchEvent(new ClipboardEvent('paste',{clipboardData:data,bubbles:true,cancelable:true}));},[...png]);
 await expect(page.getByRole('button',{name:'Remove pasted.png',exact:true})).toBeVisible();
 // Limits stay visible beside the composer, including rapid concurrent file reads.
 await expect(page.locator('.image-disclosure')).toContainText('3/4 images');
 const longName='a-very-long-research-figure-name-'.repeat(7)+'.png';
 await page.locator('.composer').evaluate((element,{bytes,longName})=>{
   for(const name of [longName,'fifth.png']){
     const dt=new DataTransfer();dt.items.add(new File([new Uint8Array(bytes)],name,{type:'image/png'}));
     element.dispatchEvent(new DragEvent('drop',{dataTransfer:dt,bubbles:true,cancelable:true}));
   }
 },{bytes:[...png],longName});
 await expect(page.locator('.image-disclosure')).toContainText('4/4 images');
 await expect(page.locator('.attachment-error')).toContainText('Image limit reached');
 await expect(page.getByRole('button',{name:'Remove fifth.png',exact:true})).toHaveCount(0);
 const removeLong=page.getByRole('button',{name:'Remove '+longName,exact:true});
 await expect(removeLong).toBeVisible();assert.ok((await removeLong.boundingBox()).width>=28);
 const chip=await removeLong.evaluate(el=>({b:el.getBoundingClientRect().right,p:el.parentElement.getBoundingClientRect().right}));
 assert.ok(chip.b<=chip.p,'Long filename does not hide the remove button');
 await removeLong.click();await expect(page.locator('.attachment-error')).toHaveCount(0);
 await page.getByRole('button',{name:'Remove dropped.png',exact:true}).click();await expect(page.getByRole('button',{name:'Remove dropped.png',exact:true})).toHaveCount(0);
 await page.getByRole('button',{name:'New chat',exact:true}).click();
 await page.getByRole('button',{name:'Later',exact:true}).click();
 await expect(page.getByRole('button',{name:'Remove pasted.png',exact:true})).toHaveCount(0);
 await page.getByRole('button',{name:'Inputs and review fixture Chat',exact:true}).click();
 await page.reload();await expect(page.locator('.chat-image-attachments img')).toBeVisible();
 await expect.poll(()=>page.locator('.chat-image-attachments img').evaluate(e=>e.naturalWidth)).toBe(80);
 await expect(page.getByRole('button',{name:/Scientific Figures and Tables 0 pending/})).toBeVisible();
 await page.setViewportSize({width:390,height:800});
 assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth),390);
 await page.getByRole('button',{name:/Scientific Figures and Tables 0 pending/}).click();await expect(page.getByRole('button',{name:'Close skill review'})).toBeVisible();
 await expect.poll(()=>page.locator('.skill-review-drawer h2').evaluate(el=>{
   const r=el.getBoundingClientRect();return el.contains(document.elementFromPoint(r.left+4,r.top+r.height/2));
 })).toBe(true);
 // A refresh rejoins the running job; it must not submit the prompt twice.
 await page.keyboard.press('Escape');
 let starts=0,finished=false;
 await page.route('**/message/job',route=>{starts++;return route.fulfill({json:{job_id:'reconnect-test'}});});
 await page.route('**/api/jobs/reconnect-test',route=>route.fulfill({json:{status:finished?'completed':'running',result:finished?{runtime:'codex',reply:'Retained job completed once.'}:null}}));
 await page.route('**/api/jobs/reconnect-test/events',route=>route.fulfill({contentType:'text/event-stream',body:
   'data: {"kind":"agent_turn_started"}\n\ndata: {"kind":"progress","payload":{"message":"Measured progress: 2 of 10 samples"}}\n\n'+(finished?'data: {"kind":"done"}\n\n':'')}));
 await page.getByRole('textbox',{name:'Message LiquidBiopsy',exact:true}).fill('Check refresh recovery.');
 await page.getByRole('button',{name:'Send message',exact:true}).click();
 await expect(page.locator('.agent-live-preview')).toContainText('2 of 10',{timeout:12000});
 await expect(page.locator('.task-running-spinner')).toHaveCount(1);
 await page.reload();await expect(page.locator('.agent-live-preview')).toContainText('2 of 10',{timeout:12000});
 assert.equal(starts,1,'Refresh reconnects without creating another billable turn');
 await expect(page.getByRole('button',{name:'Stop current operation',exact:true})).toBeVisible();
 await assertCentered();
 await page.setViewportSize({width:1440,height:950});await assertCentered();
 await page.setViewportSize({width:390,height:800});
 finished=true;
 await expect(page.locator('.message.agent').last()).toContainText('Retained job completed once.',{timeout:12000});
 await expect(page.locator('.pending-message')).toHaveCount(0);
 assert.equal(await page.getByText('Retained job completed once.',{exact:true}).count(),1);
 await page.reload();await expect(page.locator('.pending-message')).toHaveCount(0);assert.equal(starts,1);
 let cancels=0;
 await page.route('**/api/jobs/reconnect-test/cancel*',route=>{cancels++;return route.fulfill({json:{status:'cancelled'}});});
 finished=false;
 await page.getByRole('textbox',{name:'Message LiquidBiopsy',exact:true}).fill('Stop this review.');
 await page.getByRole('button',{name:'Send message',exact:true}).click();
 await expect(page.locator('.agent-live-preview')).toContainText('2 of 10',{timeout:12000});
 await page.getByRole('button',{name:'Stop current operation',exact:true}).click();
 await expect(page.getByRole('heading',{name:'Stop requested',exact:true})).toBeVisible();
 await expect.poll(()=>cancels).toBe(1);
 await page.reload();await expect(page.locator('.pending-message')).toHaveCount(0);assert.equal(starts,2);
 // Scientific tools may finish before the model's final response fails. Read
 // retained outputs immediately; do not rerun analysis or erase the failure.
 await page.setViewportSize({width:1440,height:950});
 const retainedReport={path:'/analysis/assistant/reports/autopilot_report_retained.md',name:'autopilot_report_retained.md',mime:'text/markdown',size_bytes:80,modified_time:1792224000};
 const retainedPayload={conversation_id:id,data_root:'/analysis',dataset_resolved:'/analysis',source_paths:[],analysis_root:'/analysis',visualisation_root:'/analysis/visualisation',preprocessing_root:'/analysis/preprocessing',experiments_root:'/analysis/experiments',models_root:'/analysis/models',artifacts:[retainedReport]};
 let refreshMode='retained',refreshCount=0,releaseRefresh;
 const unintendedRuns=[];
 page.on('request',request=>{if(request.method()==='POST' && /\/(scan|autopilot|tasks\/[^/]+\/job)(\?|$)/.test(request.url()))unintendedRuns.push(request.url());});
 await page.route('**/api/session/*/results',async route=>{
   refreshCount++;
   if(refreshMode==='delayed')await new Promise(resolve=>{releaseRefresh=resolve;});
   if(refreshMode==='unavailable')return route.fulfill({status:503,json:{detail:'Results snapshot temporarily unavailable.'}});
   return route.fulfill({json:{...retainedPayload,artifacts:refreshMode==='empty'?[]:retainedPayload.artifacts}});
 });
 await page.route('**/api/session/*/file?*',route=>route.fulfill({json:{path:retainedReport.path,content:route.request().url().includes('followup')?'# Follow-up scientific QC':'# Retained scientific QC\n\nThe registered numeric outputs are preserved.',truncated:false}}));
 await page.route('**/api/jobs/reconnect-test',route=>route.fulfill({json:{status:'failed',error:'Final provider response was incomplete; scientific outputs were saved.'}}));
 await page.route('**/api/jobs/reconnect-test/events',route=>route.fulfill({contentType:'text/event-stream',body:'data: {"kind":"agent_turn_started"}\n\ndata: {"kind":"task_completed","message":"Scientific QC outputs saved."}\n\ndata: {"kind":"done"}\n\n'}));
 const failAfterTools=async message=>{
   await page.getByRole('textbox',{name:'Message LiquidBiopsy',exact:true}).fill(message);
   await page.getByRole('button',{name:'Send message',exact:true}).click();
   await expect(page.locator('.message.agent:not(.pending-message)').last()).toContainText('Final provider response was incomplete');
 };
 await failAfterTools('Read the retained scientific QC.');
 await expect(page.locator('.results-pane')).toContainText('Retained scientific QC');
 await expect(page.locator('.notice')).toContainText('Final provider response was incomplete');
 await expect(page.locator('.results-history-row')).toHaveCount(1);
 assert.equal(starts,3,'Failed model response does not resubmit its turn');
 assert.equal(refreshCount,1,'One read-only Results refresh after a failed turn');
 await expect(page.locator('.pending-message')).toHaveCount(0);
 // Preserve an explicitly selected historical report while registering the new
 // output snapshot alongside it.
 await page.locator('.results-history-open').first().click();
 retainedPayload.artifacts=[{...retainedReport,path:'/analysis/assistant/reports/autopilot_report_followup.md',name:'autopilot_report_followup.md',modified_time:1792224100},retainedReport];
 await failAfterTools('Read the next scientific QC without replacing my selected report.');
 await expect(page.locator('.pending-message')).toHaveCount(0);
 await expect(page.locator('.results-history-row')).toHaveCount(2);
 await expect(page.locator('.results-pane')).toContainText('Retained scientific QC');
 await expect(page.locator('.results-pane')).not.toContainText('Follow-up scientific QC');
 // Empty/unavailable snapshots cannot discard the last readable report, and
 // their failures cannot replace the original provider error.
 for(const mode of ['empty','unavailable']){
   refreshMode=mode;
   await failAfterTools('Check the '+mode+' Results snapshot.');
   await expect(page.locator('.pending-message')).toHaveCount(0);
   await expect(page.locator('.results-pane')).toContainText('Retained scientific QC');
   await expect(page.locator('.results-history-row')).toHaveCount(2);
   await expect(page.locator('.notice')).toContainText('Final provider response was incomplete');
 }
 // A late snapshot belongs to its original conversation, never to a new chat.
 refreshMode='delayed';
 await failAfterTools('Check a delayed Results refresh.');
 await expect.poll(()=>typeof releaseRefresh).toBe('function');
 await page.getByRole('button',{name:'New chat',exact:true}).click();
 await page.getByRole('button',{name:'Later',exact:true}).click();
 const lateSnapshot=page.waitForResponse(response=>response.url().endsWith('/results'));
 releaseRefresh();
 await (await lateSnapshot).finished();
 await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));
 await expect(page.locator('.results-history-row')).toHaveCount(0);
 await expect(page.locator('.results-pane')).not.toContainText('Retained scientific QC');
 await expect(page.locator('.pending-message')).toHaveCount(0);
 assert.equal(starts,7,'Recovery never starts an extra turn');
 assert.deepEqual(unintendedRuns,[],'Recovery only reads registered results; it never scans, replans or reruns tools');
 refreshMode='retained';
 await page.getByRole('button',{name:'Inputs and review fixture Chat',exact:true}).click();
 // An incomplete service response must not crash the whole conversation.
 await page.route('**/skill-proposals',route=>route.fulfill({json:{}}));
 await page.reload();await expect(page.getByRole('alert')).toContainText('Could not load skill reviews');
 await expect(page.getByRole('textbox',{name:'Message LiquidBiopsy',exact:true})).toBeVisible();
 await page.unroute('**/skill-proposals');
 await expect(page.locator('.skill-review-cards')).toBeVisible({timeout:8000});
 await expect(page.getByRole('alert')).toHaveCount(0);
 assert.deepEqual(errors,[]);
 console.log('PASS: compact review, keyboard accept/reject, persistence, input attachments and narrow layout; failed model turns retain readable scientific outputs, original errors and history without reruns or cross-conversation snapshot leaks.');
}catch(e){console.error(log.slice(-3000));throw e;}finally{await browser?.close();server.kill('SIGTERM');await new Promise(r=>server.once('exit',r));await rm(root,{recursive:true,force:true});}
