import assert from "node:assert/strict";
import { mkdtemp, writeFile, readFile, rm } from "node:fs/promises";
import { join, resolve, basename } from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright";
import { createServer } from "vite";

const root = resolve(fileURLToPath(new URL("..", import.meta.url)));
const viewerSource = await readFile(join(root, "src/ImageViewer.tsx"), "utf8");
assert.ok([
  "const regionSupported = !/\\.(svg|pdf)$/i.test(downloadName)",
  "const selection = regionSupported ? region : undefined;",
  "natural.width * natural.height <= 32_000_000",
  "{selection&&<button", "{selecting&&selection&&<FigureRegion",
].every(part => viewerSource.includes(part)), "SVG/PDF remain view/download only; raster regions retain their existing action.");
assert.doesNotMatch(viewerSource, /exportWidth|exportFont|exportDownload|width_mm|font_size|Download export/,
  "Export controls contain only the format, DPI selector and Export button.");
for (const dpi of [300, 600, 900]) assert.ok(viewerSource.includes(`<option value={${dpi}}>${dpi} dpi</option>`));
const exportFlow = viewerSource.slice(viewerSource.indexOf("const exportFigure = async"), viewerSource.indexOf("\n\n  return <div"));
assert.ok(exportFlow.indexOf("await picker.call") >= 0 && exportFlow.indexOf("await picker.call") < exportFlow.indexOf("await publication.create"),
  "Save is opened from the click before generating an export.");
assert.doesNotMatch(exportFlow.slice(0, exportFlow.indexOf("await picker.call")), /\bawait\b/);
assert.ok(exportFlow.includes('if (name === "AbortError") return;') && exportFlow.includes('name !== "SecurityError" && name !== "NotSupportedError"'),
  "Cancelling Save does not generate an export; unsupported pickers retain native download fallback.");
if (process.argv.includes("--static")) { process.stdout.write("Image region format guard passed.\n"); process.exit(0); }
const fixture = await mkdtemp(join(root, ".viewer-test-"));
let server, browser;
try {
  await writeFile(join(fixture, "index.html"), '<html><head></head><body style="margin:0"><div id="root"></div><script type="module" src="./main.tsx"></script></body></html>');
  await writeFile(join(fixture, "main.tsx"), `
    import React, {useState} from "react";
    import {createRoot} from "react-dom/client";
    import {ImageViewer} from "../src/ImageViewer";
    import {FolderPicker} from "../src/FolderPicker";
    import {initializeLanguage} from "../src/i18n";
    initializeLanguage();
    // Region selection uses raster fixtures, matching the PNG/JPEG crop contract.
    const raster = (w,h) => {const canvas=document.createElement('canvas');canvas.width=w;canvas.height=h;const context=canvas.getContext('2d');context.fillStyle='#dce8e1';context.fillRect(0,0,w,h);context.strokeStyle='#234';context.lineWidth=10;context.beginPath();context.moveTo(0,0);context.lineTo(w,h);context.stroke();return canvas.toDataURL('image/png');};
    function Fixture(){const [src,setSrc]=useState(raster(600,2400));const [picker,setPicker]=useState(false);const [chosen,setChosen]=useState('');return <main style={{width:'min(600px,100vw)'}}>
      <button onClick={()=>setPicker(true)}>Choose folder</button><output>{chosen}</output>
      {picker&&<FolderPicker onClose={()=>setPicker(false)} onChoose={p=>{setChosen(p);setPicker(false)}}/>}
      <button onClick={()=>setSrc(raster(1600,900))}>Landscape</button>
      <button onClick={()=>setSrc('/missing-figure.png')}>Missing</button>
      <ImageViewer src={src} alt="Test heatmap" region={{prepare:async(bounds)=>{document.querySelector('#bounds').textContent=JSON.stringify(bounds);return {selection:{mapping_status:'exact',selected_marks:2}}},submit:async(file,question)=>{document.querySelector('#sent').textContent=question||'staged'}}}/><output id="bounds" hidden/><output id="sent" hidden/>
    </main>};
    createRoot(document.getElementById('root')).render(<Fixture/>);
  `);
  server = await createServer({ root, server: { host: "127.0.0.1", port: 0 } });
  await server.listen();
  browser = await chromium.launch({ headless: true });
  const page = await browser.newPage({ viewport: { width: 1100, height: 900 } });
  const errors = [];
  page.on("pageerror", error => errors.push(error.message));
  const url = `${server.resolvedUrls.local[0]}${basename(fixture)}/index.html`;
  await page.route('**/api/system/directories**', route => {
    const path = new URL(route.request().url()).searchParams.get('path') || '/data';
    return route.fulfill({json:{root:'/data',path,parent:path==='/data'?null:'/data',truncated:false,
      entries:path==='/data'?[{name:'GSE123',path:'/data/GSE123'}]:[]}});
  });
  await page.goto(url);
  const viewer = page.locator('.figure-viewer');
  const area = page.locator('.figure-viewer-viewport');
  const geometry = () => area.evaluate(element => {
    const image = element.querySelector('img').getBoundingClientRect();
    return { width: element.clientWidth, height: element.clientHeight, imageWidth: image.width, imageHeight: image.height,
      scrollHeight: element.scrollHeight, scrollTop: element.scrollTop, scrollLeft: element.scrollLeft };
  });
  await page.waitForSelector('.figure-viewer[data-ready="true"]');
  let before = await geometry();
  assert.ok(Math.abs(before.imageHeight - before.height + 32) < 2, 'Portrait overview fills the available height');
  await page.getByRole('button', {name:'Fit to width', exact:true}).click();
  await page.waitForTimeout(400);
  let widthFit = await geometry();
  assert.ok(Math.abs(widthFit.imageWidth - widthFit.width + 32) < 2, 'Width fit fills the available width');
  assert.ok(widthFit.scrollHeight > widthFit.height * 3, 'Tall image becomes vertically scrollable');
  assert.equal(await viewer.getAttribute('data-fit'), 'width');
  await page.getByRole('button', {name:'Zoom in', exact:true}).click();
  await page.waitForTimeout(400);
  assert.ok((await geometry()).imageWidth > widthFit.imageWidth * 1.2, 'Zoom increases the rendered image');
  const box = await area.boundingBox();
  await page.mouse.move(box.x + 170, box.y + 230);
  await page.mouse.down();
  await page.mouse.move(box.x + 100, box.y + 90, {steps:12});
  await page.mouse.up();
  assert.ok((await geometry()).scrollTop > 80, 'Drag pans the enlarged image');
  await page.getByRole('button',{name:'Select region to ask',exact:true}).click();
  const pannedImage=await page.locator('.figure-viewer-stage img').boundingBox();
  const points=[box.x+100,box.y+80,box.x+220,box.y+160];
  await page.mouse.move(points[0],points[1]);await page.mouse.down();await page.mouse.move(points[2],points[3],{steps:12});await page.mouse.up();
  await page.getByRole('button',{name:'Add region to message',exact:true}).waitFor();
  const checkRegionGap = async () => {
    const selected = await page.locator('.figure-region-box').boundingBox();
    const question = await page.locator('.figure-region-popover').boundingBox();
    const card = await viewer.boundingBox();
    assert.ok(question.y - selected.y - selected.height >= 16, 'The question clears the selected region by 16 CSS pixels');
    assert.ok(question.x >= card.x && question.x + question.width <= card.x + card.width + 0.02, 'The whole question fits horizontally');
    assert.ok(question.y + question.height <= card.y + card.height, 'The card includes the complete question');
  };
  await checkRegionGap();
  const pannedBounds=JSON.parse(await page.locator('#bounds').textContent());
  const expectedPanned=[(points[0]-pannedImage.x)/pannedImage.width*600,(points[1]-pannedImage.y)/pannedImage.height*2400,(points[2]-pannedImage.x)/pannedImage.width*600,(points[3]-pannedImage.y)/pannedImage.height*2400];
  expectedPanned.forEach((v,i)=>assert.ok(Math.abs(v-pannedBounds[i])<2,'Panned/zoomed crop maps to native image pixels'));
  await page.getByRole('textbox',{name:'Ask about this region',exact:true}).press('Escape');
  assert.equal(await page.locator('.figure-region-overlay').count(),0);
  await area.focus();
  await page.keyboard.press('0');
  await page.waitForTimeout(400);
  assert.ok(Math.abs((await geometry()).imageWidth - widthFit.imageWidth) < 2, 'Keyboard reset returns to width fit');
  await page.keyboard.press('f');
  await page.waitForTimeout(400);
  assert.equal(await viewer.getAttribute('data-fit'), 'height');
  assert.equal((await geometry()).scrollTop, 0, 'Height fit restores the overview');
  // A fitted image must not trap the reader's wheel inside a report.
  await page.evaluate(()=>{const tail=document.createElement('div');tail.id='report-tail';tail.style.height='1000px';document.body.append(tail)});
  await page.mouse.move(box.x+box.width/2,box.y+box.height/2);
  await page.mouse.wheel(0,250);await page.waitForTimeout(350);
  assert.ok(await page.evaluate(()=>scrollY>100),'Wheel over fitted image continues scrolling the report');
  await page.evaluate(()=>{document.querySelector('#report-tail').remove();scrollTo(0,0)});

  await page.getByRole('button',{name:'Landscape',exact:true}).click();
  await page.waitForTimeout(200);
  assert.equal(await viewer.getAttribute('data-fit'), 'width', 'A new landscape image starts with a complete overview');
  const landscape=await geometry();
  assert.ok(landscape.imageWidth<=landscape.width&&landscape.imageHeight<=landscape.height,'Initial landscape overview is not cropped');
  await page.setViewportSize({width:340,height:720});
  await page.waitForTimeout(400);
  const narrow=await geometry();
  assert.ok(narrow.imageWidth <= narrow.width, 'Landscape can fit a narrow panel without page overflow');
  assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth),340);
  await page.getByRole('button',{name:'Select region to ask',exact:true}).click();
  let im=await page.locator('.figure-viewer-stage img').boundingBox();
  await page.mouse.move(im.x+im.width*.2,im.y+im.height*.2);await page.mouse.down();
  await page.mouse.move(im.x+im.width*.6,im.y+im.height*.7,{steps:10});await page.mouse.up();
  await page.getByRole('button',{name:'Add region to message',exact:true}).waitFor();
  const cropBounds=JSON.parse(await page.locator('#bounds').textContent());
  [320,180,960,630].forEach((v,i)=>assert.ok(Math.abs(cropBounds[i]-v)<2,'Crop retains original pixels at narrow fit'));
  assert.equal(await page.locator('.figure-region-input input').evaluate(el=>getComputedStyle(el).fontSize),'12px');
  await checkRegionGap();
  const narrowArea = await area.boundingBox();
  const narrowQuestion = await page.locator('.figure-region-popover').boundingBox();
  assert.ok(narrowQuestion.y + narrowQuestion.height > narrowArea.y + narrowArea.height,
    'The question can extend below the original plot instead of covering a lower selection');

  await page.getByRole('button',{name:'Add region to message',exact:true}).click();
  assert.equal(await page.locator('#sent').textContent(),'staged');
  assert.equal(await page.locator('.figure-region-overlay').count(),0);
  await page.getByRole('button',{name:'Select region to ask',exact:true}).click();
  await page.mouse.move(im.x+20,im.y+20);await page.mouse.down();await page.mouse.move(im.x+90,im.y+90,{steps:8});await page.mouse.up();
  await page.getByRole('textbox',{name:'Ask about this region',exact:true}).fill('Explain these marks');
  await checkRegionGap();
  await page.getByRole('textbox',{name:'Ask about this region',exact:true}).press('Enter');
  assert.equal(await page.locator('#sent').textContent(),'Explain these marks');
  await page.getByRole('button',{name:'Select region to ask',exact:true}).click();
  await page.locator('.figure-region-overlay').focus();await page.keyboard.press('Escape');
  assert.equal(await page.locator('.figure-region-overlay').count(),0);
  await page.getByRole('button',{name:'Missing',exact:true}).click();
  await page.getByText('Image could not be loaded.').waitFor();
  assert.equal(await page.getByRole('button',{name:'Zoom in',exact:true}).isDisabled(),true);
  await page.emulateMedia({reducedMotion:'reduce'});
  await page.getByRole('button',{name:'Landscape',exact:true}).click();
  await page.waitForSelector('.figure-viewer[data-ready="true"]');
  assert.equal(await viewer.getAttribute('data-fit'),'width','Reloaded landscape retains its complete automatic overview');
  await page.getByRole('button',{name:'Fit to height',exact:true}).click();
  assert.equal(await viewer.getAttribute('data-fit'),'height','Explicit fit mode changes without a motion delay');
  await page.getByRole('button',{name:'Fit to width',exact:true}).click();
  const reduced=await geometry();
  assert.ok(Math.abs(reduced.imageWidth - reduced.width + 32) < 2, 'Reduced-motion mode fits immediately');
  assert.deepEqual(errors,[]);
  await page.getByRole('button',{name:'Choose folder',exact:true}).click();
  await page.getByRole('button',{name:'Browse GSE123',exact:true}).click();
  await page.getByText('No subfolders. Use this folder for its data.').waitFor();
  await page.getByRole('button',{name:'Parent folder',exact:true}).click();
  await page.getByRole('option',{name:'GSE123'}).click();
  await page.getByRole('button',{name:'Use this folder',exact:true}).click();
  assert.equal(await page.locator('output:not([id])').textContent(),'/data/GSE123');
  await page.getByRole('button',{name:'Choose folder',exact:true}).click();
  await page.keyboard.press('Escape');
  assert.equal(await page.getByRole('dialog').count(),0,'Cancel closes the chooser');
  assert.equal(await page.locator('output:not([id])').textContent(),'/data/GSE123','Cancel preserves the current selection');
  console.log('PASS: portrait/landscape fit, zoom, drag, keyboard, image replacement, narrow layout, failure and reduced motion');
  console.log('PASS: native crop coordinates at zoom/pan/narrow fit, 16px region-to-question spacing during typing, stage, Enter-send and Escape cancellation');
  console.log('PASS: folder browsing, parent navigation, explicit Open and cancellation');
} finally {
  await browser?.close();
  await server?.close();
  await rm(fixture, { recursive: true, force: true });
}
