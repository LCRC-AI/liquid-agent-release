import {spawn,execFileSync} from 'node:child_process';
import {mkdtemp,mkdir,writeFile} from 'node:fs/promises';
import {tmpdir} from 'node:os';
import {join,resolve} from 'node:path';
import {fileURLToPath} from 'node:url';
import assert from 'node:assert/strict';
import {chromium} from 'playwright';
const repo=resolve(fileURLToPath(new URL('../..',import.meta.url)));
const qa=await mkdtemp(join(tmpdir(),'liquid-skill-review-ui-'));
const python=process.env.LIQUID_AGENT_TEST_PYTHON||'/opt/miniconda3/envs/yang_mac/bin/python';
const port=Number(process.env.LIQUID_AGENT_REVIEW_TEST_PORT||18841);
const url=`http://127.0.0.1:${port}`;
const env={...process.env,PYTHONPATH:join(repo,'src'),LIQUIDBIOPSY_CONFIG_DIR:join(qa,'config'),LIQUID_BIOPSY_DATA_ROOT:join(qa,'data'),LIQUID_BIOPSY_TASK_STATE_ROOT:join(qa,'state'),LIQUID_BIOPSY_CONVERSATION_OUTPUT_ROOT:join(qa,'outputs'),LIQUID_BIOPSY_SKILLS_ROOT:join(qa,'skills'),LIQUIDBIOPSY_LLM_PROVIDER:'none',OPENAI_API_KEY:'',GEMINI_API_KEY:'',GOOGLE_API_KEY:'',LIQUIDBIOPSY_LLM_API_KEY:'',LIQUID_AGENT_DISABLE_PAGE_CLOSE_MONITOR:'1'};
await mkdir(env.LIQUID_BIOPSY_DATA_ROOT,{recursive:true});
const seed=`import json
from liquidbiopsy_agent.agent import skill_reviews as sr
from liquidbiopsy_agent.agent.skill_runtime import load_skill
first='default:scientific-visualization'
base=load_skill(first)['skills'][-1]['instructions']
line=next(x for x in base.splitlines() if len(x)>50)
a=sr.propose('review-a',first,[{'before':line,'after':line+' Prefer accessible blue tones.'},{'before':'','after':'Keep exploratory figure titles concise.'}],'Reusable display preference.','Prefer blue plots.','Prefer blue plots.')
b=sr.propose('review-a','default:scientific-reporting',[{'before':'','after':'Start with plain-language findings.'}],'Reusable reporting preference.','Start with findings.','Start with findings.')
print(json.dumps([a,b]))`;
const proposals=JSON.parse(execFileSync(python,['-c',seed],{env,cwd:repo,encoding:'utf8'}));
const server=spawn(python,['-m','uvicorn','liquidbiopsy_agent.web.app:app','--host','127.0.0.1','--port',String(port)],{env,cwd:repo,stdio:['ignore','pipe','pipe']});
let logs='';server.stderr.on('data',c=>logs+=c);server.stdout.on('data',c=>logs+=c);
let browser;
try{
 for(let i=0;i<100;i++){try{if((await fetch(url+'/api/system/health')).ok)break;}catch{}await new Promise(r=>setTimeout(r,200));}
 browser=await chromium.launch({headless:true});
 const context=await browser.newContext({viewport:{width:1600,height:1050},deviceScaleFactor:2});
 const page=await context.newPage();const errors=[];page.on('pageerror',e=>errors.push(String(e)));
 const user=body=>({role:'user',body});const agent=body=>({role:'agent',title:'Liquid Agent',body});
 const messages=[user('Prefer blue plots.'),agent('I drafted a figure preference for review.'),user('Start with findings.'),agent('I drafted a reporting preference for review.'),user('Show me the completed report.'),agent('The completed report follows.\n\n'+Array.from({length:12},(_,i)=>`Finding ${i+1}: review the exploratory evidence and limitations.`).join('\n\n'))];
 await context.addInitScript(({messages})=>{
  if(!localStorage.getItem('liquidbiopsy.web.uiState.v1')) localStorage.setItem('liquidbiopsy.web.uiState.v1',JSON.stringify({conversations:[{id:'review-a',title:'Review timeline',messages,workspaceId:null,runState:null},{id:'review-b',title:'Other conversation',messages:[{role:'user',body:'A separate conversation.'}],workspaceId:null,runState:null}],activeConversationId:'review-a',workspaces:[],trashedConversations:[],sourcesOpen:false}));
 },{messages});
 await page.goto(url+'/#/agent');
 const cards=page.locator('.skill-review-cards');await cards.first().waitFor();
 assert.equal(await cards.count(),2);
 async function assertOrder(){
  const ordered=await page.locator('.conversation-scroll').evaluate(el=>[...el.children].filter(x=>x.matches('.message,.skill-review-cards')).map(x=>x.textContent));
  assert(ordered.findIndex(x=>x.includes('Scientific Figures and Tables'))<ordered.findIndex(x=>x.includes('Start with findings.')));
  assert(ordered.findIndex(x=>x.includes('Liquid-Biopsy Scientific Reporting'))<ordered.findIndex(x=>x.includes('Show me the completed report.')));
 }
 await assertOrder();
 const composer=page.locator('.composer textarea');await composer.fill('/help');await composer.press('Enter');
 await page.waitForFunction(()=>[...document.querySelectorAll('.message.user')].some(x=>x.textContent.includes('/help')));
 await assertOrder();
 const skills=page.locator('.rail-skill-drawer');
 if(await skills.locator('.drawer-head').getAttribute('aria-expanded')!=='true')await skills.locator('.drawer-head').click();
 const pending=skills.locator('[data-pending-review]');await pending.first().waitFor();assert.equal(await pending.count(),2);
 const figureRow=pending.filter({has:page.getByRole('button',{name:proposals[0].title,exact:true})});
 await figureRow.locator('.skill-select').click();
 const drawer=page.getByRole('dialog',{name:'Review skill changes'});await drawer.waitFor();
 assert(await drawer.locator('.removed').count()>0);assert(await drawer.locator('.added').count()>0);
 await drawer.getByRole('button',{name:'Accept change 1',exact:true}).click();
 await page.waitForFunction(()=>document.querySelector('.skill-diff-hunk.accepted'));
 await drawer.getByRole('button',{name:'Close skill review'}).click();
 await figureRow.getByRole('button',{name:`Reject all changes to ${proposals[0].title}`,exact:true}).click();
 await page.waitForFunction(()=>document.querySelectorAll('.skill-tree-row[data-pending-review]').length===1);
 await assertOrder();
 const remaining=pending.first();
 const box=await remaining.locator('.accept').boundingBox();assert(box.width<=26&&box.height<=26);
 const position=await remaining.evaluate(row=>{
  const label=row.querySelector('.skill-select').getBoundingClientRect();
  const actions=row.querySelector('.skill-review-actions').getBoundingClientRect();
  const bounds=row.getBoundingClientRect();
  return {afterLabel:actions.left>=label.right-1,rightGap:bounds.right-actions.right,last:row.lastElementChild.matches('.skill-review-actions')};
 });
 assert(position.afterLabel&&position.last&&position.rightGap>=-1&&position.rightGap<=5,'Review actions must be at the far right of the skill row');
 await remaining.scrollIntoViewIfNeeded();
 const rowBox=await remaining.boundingBox();const headBox=await skills.locator('.drawer-head').boundingBox();
 assert(rowBox.y>=headBox.y+headBox.height-1,'Review controls must clear the sticky Skills header');
 await page.screenshot({path:join(qa,'pending-sidebar.png')});
 await skills.screenshot({path:join(qa,'skills-right-actions.png')});
 await cards.nth(1).screenshot({path:join(qa,'skill-changes-bubble.png')});
 await page.screenshot({path:join(qa,'full-interface-review.png')});
 await remaining.getByRole('button',{name:`Accept all changes to ${proposals[1].title}`,exact:true}).click();
 await page.waitForFunction(()=>!document.querySelector('.skill-tree-row[data-pending-review]'));
 await assertOrder();
 // New input travels through the real composer and local command handler.
 await composer.fill('/help');await composer.press('Enter');
 await page.waitForFunction(()=>[...document.querySelectorAll('.message.user')].filter(x=>x.textContent.includes('/help')).length===2);
 await assertOrder();
 await page.reload();await cards.first().waitFor();await assertOrder();
 assert.equal(await page.locator('.skill-tree-row[data-pending-review]').count(),0);
 // Reviewed cards remain openable in their original position.
 await cards.first().locator('.skill-review-row>button').click();await drawer.waitFor();
 assert.equal(await drawer.locator('.skill-diff-hunk.accepted').count(),1);
 assert.equal(await drawer.locator('.skill-diff-hunk.rejected').count(),1);
 await page.screenshot({path:join(qa,'reviewed-diff.png')});
 await drawer.getByRole('button',{name:'Close skill review'}).click();
 await page.setViewportSize({width:1100,height:850});
 await cards.first().scrollIntoViewIfNeeded();
 const overflow=await cards.first().evaluate(el=>el.scrollWidth>el.clientWidth+1);assert.equal(overflow,false);
 await page.screenshot({path:join(qa,'compact-timeline.png')});
 // Task switching must not leak the other conversation's cards or drawer.
 await page.getByText('Other conversation',{exact:true}).click();
 await page.waitForFunction(()=>!document.querySelector('.skill-review-cards'));
 assert.equal(await page.locator('.skill-review-drawer').count(),0);
 await page.getByText('Review timeline',{exact:true}).click();await cards.first().waitFor();await assertOrder();
 const persisted=await(await fetch(url+'/api/agent/threads/review-a/skill-proposals')).json();
 assert.deepEqual(persisted.proposals[0].hunks.map(h=>h.status),['accepted','rejected']);
 assert(persisted.proposals[1].hunks.every(h=>h.status==='accepted'));
 assert.deepEqual(errors,[]);
 console.log(JSON.stringify({passed:true,qa,checks:['historical placement','later composer input','reload','sidebar pending indicators','drawer red/green diffs','partial acceptance','sidebar rejection','sidebar acceptance','compact controls','right-aligned actions','narrow layout','real API persistence','no browser errors']},null,2));
}catch(e){console.error('Artifacts:',qa);console.error(logs.slice(-2000));throw e;}
finally{await browser?.close();server.kill('SIGTERM');await writeFile(join(qa,'server.log'),logs);}
