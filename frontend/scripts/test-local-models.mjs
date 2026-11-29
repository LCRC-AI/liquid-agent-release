import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import { createServer } from 'node:net';
import { createServer as createHttpServer, get as httpGet } from 'node:http';
import { resolve } from 'node:path';
import { mkdir, mkdtemp, readFile, rm } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { chromium } from 'playwright';
const root=resolve(import.meta.dirname,'../..');
async function port(){const s=createServer();await new Promise(r=>s.listen(0,'127.0.0.1',r));const p=s.address().port;await new Promise(r=>s.close(r));return p;}
const webPort=await port(), modelPort=await port();
const python=process.env.LIQUID_AGENT_PYTHON || 'python';
const qaRoot=await mkdtemp(resolve(tmpdir(),'liquid-local-ui-'));
const env={...process.env,PYTHONPATH:resolve(root,'src'),LIQUID_LOCAL_UI_ROOT:qaRoot,LIQUID_AGENT_LOCAL_MODEL_TEST_MODE:'1',LIQUID_AGENT_LOCAL_MODEL_TEST_BYTES:String(32*1024*1024)};
const server=spawn(python,[resolve(root,'tests/support/local_ui_server.py'),'--port',String(webPort),'--model-port',String(modelPort)],{cwd:root,env,stdio:['ignore','pipe','pipe']});
let logs='';server.stderr.on('data',d=>logs+=d.toString());
const base=`http://127.0.0.1:${webPort}`;
let browser, page;
const foreign=createHttpServer((_,response)=>{response.writeHead(200,{'Content-Type':'text/html'});response.end('<title>Isolated foreign-site security test</title>');});
try{
 for(let i=0;i<160;i++){try{if((await fetch(base+'/api/llm/config')).ok)break;}catch{} await new Promise(r=>setTimeout(r,200));if(i===159)throw Error(logs);}
 browser=await chromium.launch({headless:true});const context=await browser.newContext({viewport:{width:1440,height:1000}});
 await new Promise(r=>foreign.listen(0,'127.0.0.1',r));
 const foreignPage=await context.newPage();await foreignPage.goto(`http://127.0.0.1:${foreign.address().port}`);
 // A real browser can send a simple GET despite CORS. It must not shut down
 // this disposable backend; an API response header alone is not protection.
 await foreignPage.evaluate(async base=>{await fetch(base+'/api/system/force-shutdown',{mode:'no-cors'});},base);
 assert.equal((await fetch(base+'/api/system/health')).status,200);
 assert.equal((await fetch(base+'/api/llm/config',{headers:{Origin:'https://foreign.example'}})).status,403);
 const reboundStatus=await new Promise((resolve,reject)=>httpGet(base+'/api/llm/config',{headers:{Host:'rebound.example'}},response=>{response.resume();resolve(response.statusCode);}).on('error',reject));
 assert.equal(reboundStatus,403);
 await foreignPage.close();
 page=await context.newPage();const errors=[];page.on('pageerror',e=>errors.push(e.message));
 page.on('console',message=>{if(/same key/i.test(message.text()))errors.push(message.text());});
 // A malformed optional catalog must not crash chat or the model dialog.
 await page.route('**/api/llm/local/catalog',route=>route.fulfill({json:{}}));
 await page.goto(base+'/#/agent');
 await page.getByRole('button',{name:'Select LLM',exact:true}).click();
 await page.getByRole('menuitem',{name:'Manage local models'}).click();
 await page.getByRole('dialog',{name:'Local model library'}).getByText('Local request failed.',{exact:true}).waitFor();
 assert.equal(await page.getByRole('textbox',{name:'Message LiquidBiopsy',exact:true}).count(),1);
 assert.deepEqual(errors,[]);
 await page.unroute('**/api/llm/local/catalog');
 await page.reload();
 await page.getByRole('button',{name:'Select LLM',exact:true}).click();await page.getByRole('menuitem',{name:'Manage local models'}).click();
 const dialog=page.getByRole('dialog',{name:'Local model library'});
 // Existing-server configuration remains an API/CLI feature, not a form in
 // the download library. Preserve its backend and model-selection regression.
 assert.equal(await dialog.locator('form,input,select,details').count(),0);
 const profile={id:'synthetic-test',display_name:'Qwen 3.5 4B',model:'synthetic-local',base_url:`http://127.0.0.1:${modelPort}/v1`,runtime:'compatible',context_tokens:32768,vision:true};
 const save=async value=>fetch(base+'/api/llm/local',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(value)});
 assert.equal((await save(profile)).status,200);
 const probe=await(await fetch(base+'/api/llm/local/profile/synthetic-test/probe',{method:'POST'})).json();
 assert.equal(probe.tools_verified,true);
 const config=await (await fetch(base+'/api/llm/config')).json();assert.equal(config.active_provider,'openai','Registration must not switch default');
 assert.equal((await save({...profile,base_url:'http://8.8.8.8/v1'})).status,400);
 for(const width of [1440,390]){await page.setViewportSize({width,height:1000});const b=await dialog.boundingBox();assert.ok(b.x>=0&&b.x+b.width<=width+1);assert.ok(await dialog.evaluate(el=>el.scrollWidth<=el.clientWidth));}
 await page.setViewportSize({width:1440,height:1000});
 if(process.env.LIQUID_LOCAL_SCREENSHOTS){await mkdir(process.env.LIQUID_LOCAL_SCREENSHOTS,{recursive:true});await page.screenshot({path:resolve(process.env.LIQUID_LOCAL_SCREENSHOTS,'local-models-manager.png')});}
 await dialog.getByRole('button',{name:'Close local models'}).click();
 assert.equal((await fetch(base+'/api/llm/local',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({id:'gpt-6-astra',model:'collision-local',base_url:`http://127.0.0.1:${modelPort}/v1`})})).status,200);
 await page.reload();
 if(!await page.getByRole('menu').isVisible())await page.getByRole('button',{name:'Select LLM',exact:true}).click();
 await page.getByRole('menuitem').filter({hasText:'collision-local'}).waitFor();
 const local=page.getByRole('menuitem').filter({hasText:'Qwen 3.5 4B'});assert.ok((await local.innerText()).includes('Local'));assert.ok(!(await local.innerText()).includes('key needed'));assert.ok(!(await local.innerText()).includes('liquid-'));await local.click();
 await page.getByRole('button',{name:'Select LLM',exact:true}).filter({hasText:'Qwen 3.5 4B'}).waitFor();
 const brandCopy=await page.locator('.brand-copy').innerText();assert.equal(brandCopy.includes('liquid-'),false,'Managed aliases must stay hidden from the workspace header');assert.ok(brandCopy.includes('local · Qwen 3.5 4B'));
 const input=page.getByRole('textbox',{name:'Message LiquidBiopsy',exact:true});await input.fill('Which skill can inspect data locally? Do not run an analysis.');await page.getByRole('button',{name:'Send message',exact:true}).click();
 await page.getByText('Synthetic local server: the privacy skill guides local inspection. No scientific analysis was run.',{exact:true}).waitFor({timeout:30000});
 const localReceipts=await(await fetch(`http://127.0.0.1:${modelPort}/qa/receipts`)).json();
 assert.equal(localReceipts.skills_requests,1,'Completed skill discovery must not be repeated after context compaction');
 assert.ok(localReceipts.verified_skills_receipts>=1,'The synthetic model must receive the actual completed controller receipt');
 if(localReceipts.summary_requests)assert.ok(localReceipts.verified_summary_receipts>=1,'Context summarization must include a complete successful tool group');
 console.log('Local controller receipt evidence:',JSON.stringify(localReceipts));
 await page.reload();await page.getByRole('button',{name:'Select LLM',exact:true}).filter({hasText:'Qwen 3.5 4B'}).waitFor();
 assert.equal((await fetch(base+'/api/llm/local/profile/synthetic-test',{method:'DELETE'})).status,200);
 const deleted=await(await fetch(base+'/api/llm/config')).json();assert.equal(deleted.status.provider,'local');assert.equal(deleted.status.enabled,false);
 await page.reload();
 await page.getByRole('button',{name:'Select LLM',exact:true}).filter({hasText:'synthetic-test · Unavailable'}).waitFor({timeout:5000});
 await page.locator('.language-picker select').selectOption('zh-CN');
 await page.setViewportSize({width:320,height:900});
 const zh=JSON.parse(await readFile(resolve(root,'frontend/src/locales/zh-CN.json'),'utf8'));
 await page.getByRole('button',{name:zh['Select LLM'],exact:true}).click();
 await page.getByRole('menuitem',{name:'管理本地模型'}).click();
 const chinese=page.getByRole('dialog',{name:'本地模型库'});
 assert.equal(await chinese.locator('form,input,select,details').count(),0);
 await chinese.getByRole('button',{name:'安装 Qwen 3.5 4B'}).waitFor();
 assert.ok(await chinese.evaluate(el=>el.scrollWidth<=el.clientWidth));
 if(process.env.LIQUID_LOCAL_SCREENSHOTS)await page.screenshot({path:resolve(process.env.LIQUID_LOCAL_SCREENSHOTS,'local-models-chinese-mobile.png')});
 await chinese.getByRole('button',{name:'关闭本地模型管理'}).click();
 await page.locator('.language-picker select').selectOption('en');
 await page.setViewportSize({width:1440,height:1000});

 // Reviewed-model installation lifecycle in the actual Web UI. The backend
 // writes disposable bytes into its TemporaryDirectory; no model is loaded.
 if(!await page.getByRole('menu').isVisible())await page.getByRole('button',{name:'Select LLM',exact:true}).click();
 await page.getByRole('menuitem',{name:'Manage local models'}).click();
 const library=page.getByRole('dialog',{name:'Local model library'});
 await library.getByRole('button',{name:'Install Qwen 3.5 4B'}).click();
 await library.getByRole('button',{name:'Install Qwen 3.8 27B'}).click();
 await library.getByRole('button',{name:'Pause Qwen 3.5 4B'}).click();
 await library.getByRole('button',{name:'Continue Qwen 3.5 4B'}).waitFor();
 await library.getByRole('button',{name:'Close local models'}).click();
 const menu=page.getByRole('menu');assert.ok(await menu.isVisible(),'Model menu should stay open when the manager closes');
 const q4=page.locator('.llm-local-progress-row').filter({hasText:'Qwen 3.5 4B'});
 const q27=page.locator('.llm-local-progress-row').filter({hasText:'Qwen 3.8 27B'});
 await q4.getByRole('button',{name:'Continue Qwen 3.5 4B'}).click();
 await q4.getByRole('button',{name:'Pause Qwen 3.5 4B'}).waitFor();
 await page.waitForTimeout(250);
 await q4.getByRole('button',{name:'Pause Qwen 3.5 4B'}).click();
 await q4.getByRole('button',{name:'Abandon Qwen 3.5 4B'}).click();
 await q4.waitFor({state:'detached'});
 await q27.getByLabel('Installation complete').waitFor({timeout:20000});
 await q27.locator('.llm-local-select').click();
 await page.getByRole('button',{name:'Select LLM',exact:true}).filter({hasText:'Qwen 3.8 27B'}).waitFor();
 await page.getByRole('button',{name:'Select LLM',exact:true}).click();
 const acknowledged=page.locator('.llm-local-progress-row').filter({hasText:'Qwen 3.8 27B'});
 assert.equal(await acknowledged.getByLabel('Installation complete').count(),0,'Selecting an installed model should clear its completion mark');
 await page.getByRole('menuitem',{name:'Manage local models'}).click();
 assert.equal(await library.locator('.local-model-complete').count(),0,'Acknowledgement must clear the library check as well');
 assert.ok(await library.getByRole('button',{name:'Use Qwen 3.8 27B',exact:true}).isEnabled());
 await library.getByRole('button',{name:'Use Qwen 3.8 27B',exact:true}).click();
 await library.waitFor({state:'hidden'});
 assert.deepEqual(errors,[]);console.log('Real Web/API reviewed installs, pause/resume/abandon, completion acknowledgement, local profile CRUD, tool turn, reload, deletion, foreign-browser shutdown rejection and Host protection passed (synthetic weights/inference).');
}catch(error){
 console.error('Local QA backend:',logs.slice(-2000));
 if(page)console.error('Local QA state:',await page.locator('body').innerText().catch(()=>''));
 throw error;
}finally{
 await browser?.close();foreign.close();server.kill('SIGTERM');
 await Promise.race([new Promise(resolveExit=>server.once('exit',resolveExit)),new Promise(resolveWait=>setTimeout(resolveWait,3000))]);
 await rm(qaRoot,{recursive:true,force:true});
}
