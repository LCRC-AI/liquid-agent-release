import assert from 'node:assert/strict';
import {chromium} from 'playwright';
import {preview} from 'vite';
import {resolve} from 'node:path';
const root=resolve(import.meta.dirname,'..');
const server=await preview({root,preview:{host:'127.0.0.1',port:0}});
const url=`http://127.0.0.1:${server.httpServer.address().port}/#/agent`;
const browser=await chromium.launch({headless:true});
const key='liquidbiopsy.web.uiState.v1';
try {
 const context=await browser.newContext({viewport:{width:1440,height:950}});
 await context.route('**/api/**',r=>r.fulfill({json:new URL(r.request().url()).pathname==='/api/skills'?{skills:[],notes:[],catalog:[]}:new URL(r.request().url()).pathname==='/api/activity'?{tasks:[],completed:[]}:{}}));
 const page=await context.newPage();const errors=[];page.on('pageerror',e=>errors.push(e.message));
 await page.addInitScript(()=>{
  window.layoutPaints=[];
  const track=()=>{const shell=document.querySelector('.app-shell');if(shell){const s=shell.style;window.layoutPaints.push([s.getPropertyValue('--left'),s.getPropertyValue('--right')]);}requestAnimationFrame(track)};
  requestAnimationFrame(track);
 });
 const widths=()=>page.locator('.app-shell').evaluate(el=>({left:parseFloat(el.style.getPropertyValue('--left')),right:parseFloat(el.style.getPropertyValue('--right')),center:el.querySelector('.conversation-pane').getBoundingClientRect().width}));
 const load=async()=>{await page.goto(url);await page.locator('.app-shell').waitFor();await page.waitForTimeout(400)};
 const reload=async()=>{await page.reload();await page.locator('.app-shell').waitFor();await page.waitForTimeout(400)};
 await load();const defaults=await widths();await reload();assert.deepEqual(await widths(),defaults,'Fresh default widths survive reload');
 const seed=async value=>{await page.evaluate(({key,value})=>localStorage.setItem(key,JSON.stringify({conversations:[],workspaces:[],...value})),{key,value});await reload()};
 const brandToggle=page.getByTestId('workspace-rail-brand-toggle');
 assert.equal(await page.locator('.brand-logo').isVisible(),true,'Expanded rail shows the product logo');
 assert.equal(await page.locator('.panel-icon').isVisible(),false,'Expanded rail hides the expand-panel icon');
 assert.equal(Math.round((await page.locator('.brand-logo').boundingBox()).width),32,'Sidebar logo stays compact');
 if(process.env.LIQUID_LAYOUT_SCREENSHOT)await page.screenshot({path:process.env.LIQUID_LAYOUT_SCREENSHOT});
 await brandToggle.click();await page.waitForTimeout(180);
 assert.equal(await page.locator('.brand-logo').isVisible(),false,'Collapsed rail hides the product logo');
 assert.equal(await page.locator('.panel-icon').isVisible(),true,'Collapsed rail shows the expand-panel icon');
 assert.equal(await brandToggle.getAttribute('aria-label'),'Expand workspace panel');
 await reload();
 assert.equal(await page.locator('.brand-logo').isVisible(),false,'Collapsed icon state survives reload');
 assert.equal(await page.locator('.panel-icon').isVisible(),true,'Reload keeps the expand-panel icon visible');
 if(process.env.LIQUID_COLLAPSED_SCREENSHOT)await page.screenshot({path:process.env.LIQUID_COLLAPSED_SCREENSHOT});
 await brandToggle.click();await page.waitForTimeout(180);
 assert.equal(await page.locator('.brand-logo').isVisible(),true,'Expanding the rail restores the product logo');
 assert.equal(await page.locator('.panel-icon').isVisible(),false,'Expanding the rail hides the expand-panel icon again');
 const headerAligned=async()=>{
  const identity=await page.locator('.brand-identity').boundingBox();
  const controls=await page.locator('.workspace-appearance-actions').boundingBox();
  assert.ok(Math.abs(identity.y-controls.y)<2,'Appearance controls align beside the brand');
  assert.ok(controls.x>=identity.x+identity.width,'Brand and controls do not overlap');
  assert.ok(await page.locator('.brand-lockup').evaluate(el=>el.scrollWidth<=el.clientWidth),'Header stays inside the rail');
 };
 for(const width of [1024,1280,1440,1920]){
  await page.setViewportSize({width,height:950});await seed({});
  for(const language of ['zh-CN','en']){await page.locator('.language-picker select').selectOption(language);await headerAligned();}
  const before=await widths();await reload();assert.deepEqual(await widths(),before);await headerAligned();
 }
 await page.setViewportSize({width:1440,height:950});await seed({});
 // Previously saved defaults still fit; keep intentional narrow widths intact.
 await seed({leftWidth:304,rightWidth:420});
 await page.locator('.rail-main').evaluate(el=>{el.style.scrollbarGutter='stable';el.style.overflowY='scroll';});
 await headerAligned();
 await seed({layoutVersion:3,layoutViewportWidth:1440,leftWidth:250,rightWidth:360});
 assert.ok((await page.locator('.workspace-appearance-actions').boundingBox()).y>(await page.locator('.brand-identity').boundingBox()).y,'Manually narrowed rails wrap the controls');
 assert.equal((await widths()).left,250,'Reload must preserve a manually narrowed left rail');assert.equal((await widths()).right,360,'Reload must preserve a manually narrowed right rail');
 assert.ok(await page.evaluate(()=>layoutPaints.every(([left,right])=>left==='250px'&&right==='360px')),'First rendered frame already has saved widths');
 for(let i=0;i<3;i++){const before=await widths();await reload();assert.deepEqual(await widths(),before,'Repeated reload does not drift')}
 const drag=async(name,dx)=>{const handle=page.getByRole('separator',{name,exact:true});const b=await handle.boundingBox();await page.mouse.move(b.x+b.width/2,b.y+b.height/2);await page.mouse.down();await page.mouse.move(b.x+b.width/2+dx,b.y+b.height/2,{steps:12});await page.mouse.up();await page.waitForTimeout(400)};
 await drag('Resize workspace panel',-25);await drag('Resize results panel',-64);const dragged=await widths();assert.equal(dragged.left,225);assert.equal(dragged.right,424);await reload();assert.deepEqual(await widths(),dragged,'Real pointer drags persist');
 await page.setViewportSize({width:1920,height:1000});await page.waitForTimeout(400);const wide=await widths();assert.equal(wide.left,225);assert.equal(wide.right,424);await reload();assert.deepEqual(await widths(),wide,'Viewport changes do not rescale saved rail widths during reload');
 await seed({layoutVersion:1,layoutViewportWidth:1440,leftWidth:240,rightWidth:370});assert.equal((await widths()).left,240);assert.equal((await widths()).right,370);
 await seed({layoutVersion:3,leftWidth:380,rightWidth:820});await page.setViewportSize({width:1280,height:950});await page.waitForTimeout(400);const fitted=await widths();await reload();assert.deepEqual(await widths(),fitted,'Fitted rails remain stable');await page.setViewportSize({width:1920,height:1000});await page.waitForTimeout(400);assert.equal((await widths()).right,820,'Temporary fitting preserves saved preference');
 await page.setViewportSize({width:390,height:844});await reload();assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth+1),false);await page.setViewportSize({width:1920,height:1000});await reload();assert.equal((await widths()).right,820);
 await seed({leftWidth:'bad',rightWidth:null});assert.ok(Number.isFinite((await widths()).left));assert.ok(Number.isFinite((await widths()).right));
 assert.deepEqual(errors,[]);await context.close();console.log('PASS: stable default, narrow and dragged rails; first paint, repeated reload, legacy state, viewport fitting and mobile round trip.');
}finally{await browser.close();await new Promise(r=>server.httpServer.close(r))}
