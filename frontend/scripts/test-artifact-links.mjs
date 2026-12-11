import assert from 'node:assert/strict';
import {mkdtemp,writeFile,rm} from 'node:fs/promises';
import {join,resolve} from 'node:path';
import {fileURLToPath} from 'node:url';
import {chromium,expect} from '@playwright/test';
import {createServer} from 'vite';

const root=resolve(fileURLToPath(new URL('..',import.meta.url)));
const fixture=await mkdtemp(join(root,'.artifact-link-test-'));
const tick=String.fromCharCode(96);
const scalarText=[
  '* **Blank:** 2,200 features ($n = 1$ injection)',
  '* **Pooled QC:** 5,794.33 features per injection ($n = 3$ injections)',
  'For dataset '+tick+'local:example'+tick+', exactly **2,200 features** were detected in the extraction blank at peak area > 1, compared to a mean of **5,794.33 features** detected per pooled plasma QC injection across the three control runs (yield CV: 4.45%; raw TIC pairwise Pearson $r$ span: 0.7–1.0).',
  'A signed estimate $x = -0.125$ costs $7.50 to $10.',
  'Literal '+tick+'$n = 1$'+tick+' and unsupported $a = b + c$, $$n = 3$$, \\$n = 1$.',
  tick.repeat(3), '$n = 3$', tick.repeat(3),
].join('\n');
const featureTable=[
  '| Feature | Missing | Variance | Notes |',
  '| --- | ---: | ---: | --- |',
  String.raw`| ${tick}VIM\|chr10:17270000-17272000\|+${tick} | 0 | 1.25 | **Stable** |`,
  String.raw`| terminal\| | 2 | 3.5 | ${tick}C:\reference${tick} |`,
  String.raw`| prefix\\| 7 | 8.5 | plain |`,
  String.raw`| ${tick}tripled\\\|feature${tick} | 0 | 7 | ${tick}escaped\|code${tick} |`,
  '| line breaks | 0 | 5 | alpha<br>beta<br/>gamma<br />delta |',
  `| literal tags | 0 | 1 | ${tick}<br>${tick} <em>literal</em> <img src=x onerror=alert(1)> |`,
].join('\n');
const unframedTable=[
  'Feature | Missing | Variance | Notes',
  '--- | ---: | ---: | ---',
  String.raw`unframed\|feature | 3 | 4 | last\|`,
].join('\n');
const headingLevels=[
  '# Report',
  '## Main results',
  '### Model checks',
  'The time-course response has a preceding paragraph.',
  '#### Staged Contract Specifications',
  'Explicit feature, subject and time fields.',
  '##### Evidence boundary',
  '###### Reminder',
  '####### literal text',
].join('\n');
let server,browser;
try{
  await writeFile(join(fixture,'index.html'),'<div id="root"></div><script type="module" src="./main.tsx"></script>');
  await writeFile(join(fixture,'main.tsx'),`
import React,{useState} from 'react';
import {createRoot} from 'react-dom/client';
import {MarkdownText} from '../src/App';
import '../src/styles.css';
const handle='artifact:0b42f7644eba10c0';
const text='Open the [research report](local report '+String.fromCharCode(96)+handle+String.fromCharCode(96)+').\\n\\n[Canonical report]('+handle+')\\n\\n[Unknown](artifact:1111111111111111) [Unsafe](javascript:alert(1)) [Traversal](artifact:../../private)\\n\\n[Reference](https://example.org/research)\\n\\n'+String.fromCharCode(96)+'[Code](artifact:0b42f7644eba10c0)'+String.fromCharCode(96);
const featureTable=${JSON.stringify(featureTable)},unframedTable=${JSON.stringify(unframedTable)},headingLevels=${JSON.stringify(headingLevels)};
const codeBlock=String.fromCharCode(96).repeat(3)+'\\n'+String.raw\`a\\|b | untouched\`+'\\n#### Code heading\\n'+String.fromCharCode(96).repeat(3);
function Fixture(){const [opened,setOpened]=useState(0);return <main style={{maxWidth:640,padding:20}}><MarkdownText text={text} resolveArtifact={id=>id===handle?()=>setOpened(n=>n+1):undefined}/><output aria-label="Opened results">{opened}</output><section aria-label="Unregistered history"><MarkdownText text={'[Historical](artifact:0b42f7644eba10c0)'}/></section><section aria-label="Feature QC table"><MarkdownText text={featureTable}/></section><section aria-label="Unframed table"><MarkdownText text={unframedTable}/></section><section aria-label="Literal code"><MarkdownText text={codeBlock}/></section><section aria-label="Heading levels"><MarkdownText text={headingLevels}/></section></main>}
createRoot(document.getElementById('root')).render(<><Fixture/><section aria-label="Scalar results"><MarkdownText text={${JSON.stringify(scalarText)}}/></section></>);
`);
  server=await createServer({root,configFile:join(root,'vite.config.ts'),server:{host:'127.0.0.1',port:0,strictPort:true}});
  await server.listen();
  browser=await chromium.launch({headless:true});
  const page=await browser.newPage({viewport:{width:1440,height:900}}),errors=[];
  page.on('pageerror',e=>errors.push(e.message));
  const url=`http://127.0.0.1:${server.httpServer.address().port}/${fixture.split('/').at(-1)}/`;
  await page.goto(url);
  const report=page.getByRole('link',{name:'research report',exact:true});
  await expect(report).toBeVisible();
  assert.equal(await page.locator('a').count(),3);
  await expect(page.getByLabel('Opened results')).toHaveText('0');
  await report.click();
  await expect(page.getByLabel('Opened results')).toHaveText('1');
  assert.equal(page.url(),url,'Click opens a registered local result without navigating');
  await page.getByRole('link',{name:'Canonical report',exact:true}).focus();
  await page.keyboard.press('Enter');
  await expect(page.getByLabel('Opened results')).toHaveText('2');
  for(const label of ['Unknown','Unsafe','Traversal','Historical','Code'])assert.equal(await page.getByRole('link',{name:label,exact:true}).count(),0);
  assert.equal(await page.getByRole('link',{name:'Reference',exact:true}).getAttribute('href'),'https://example.org/research');
  const qc=page.getByRole('region',{name:'Feature QC table'});
  await expect(qc.getByRole('columnheader')).toHaveText(['Feature','Missing','Variance','Notes']);
  assert.deepEqual(await qc.locator('tbody tr').evaluateAll(rows=>rows.map(row=>[...row.cells].map(cell=>cell.textContent))),[
    ['VIM|chr10:17270000-17272000|+','0','1.25','Stable'],
    ['terminal|','2','3.5',String.raw`C:\reference`],
    [String.raw`prefix\\`,'7','8.5','plain'],
    [String.raw`tripled\\|feature`,'0','7','escaped|code'],
    ['line breaks','0','5','alphabetagammadelta'],
    ['literal tags','0','1','<br> <em>literal</em> <img src=x onerror=alert(1)>'],
  ],'Escaped feature pipes retain complete IDs without shifting numeric columns; even backslashes leave a separator');
  await expect(qc.locator('tbody tr').first().locator('td code')).toHaveText('VIM|chr10:17270000-17272000|+');
  await expect(qc.locator('strong')).toHaveText('Stable');
  const multiline=qc.locator('tbody tr').nth(4).locator('td').last();
  assert.equal(await multiline.locator('br').count(),3,'Only simple line-break tokens become React line breaks');
  assert.equal(await multiline.innerText(),'alpha\nbeta\ngamma\ndelta');
  const literalTags=qc.locator('tbody tr').nth(5).locator('td').last();
  await expect(literalTags.locator('code')).toHaveText('<br>');
  assert.equal(await literalTags.locator('br,em,img').count(),0,'Inline code stays literal and other HTML is never executed');
  await expect(page.getByRole('region',{name:'Unframed table'}).locator('tbody td')).toHaveText(['unframed|feature','3','4','last|']);
  await expect(page.getByRole('region',{name:'Literal code'}).locator('pre code')).toHaveText(String.raw`a\|b | untouched`+'\n#### Code heading');
  const headings=page.getByRole('region',{name:'Heading levels'});
  await expect(headings.getByRole('heading')).toHaveText(['Report','Main results','Model checks','Staged Contract Specifications','Evidence boundary','Reminder']);
  assert.deepEqual(await headings.getByRole('heading').evaluateAll(nodes=>nodes.map(node=>node.tagName)),['H2','H3','H4','H4','H4','H4'],'Deep Markdown headings reuse the compact existing workbench heading style');
  await expect(headings.locator('p').last()).toHaveText('####### literal text');
  const scalars=page.getByRole('region',{name:'Scalar results'});
  await expect(scalars.locator('li')).toHaveText(['Blank: 2,200 features (n = 1 injection)','Pooled QC: 5,794.33 features per injection (n = 3 injections)']);
  assert.ok((await scalars.innerText()).includes('raw TIC pairwise Pearson r span: 0.7–1.0).'));
  await expect(scalars.locator('p')).toHaveText(/A signed estimate x = -0\.125 costs \$7\.50 to \$10\./);
  assert.ok((await scalars.innerText()).includes('Literal $n = 1$ and unsupported $a = b + c$, $$n = 3$$, \\$n = 1$.'));
  await expect(scalars.locator('code')).toHaveText(['local:example','$n = 1$','$n = 3$']);
  await page.setViewportSize({width:390,height:800});
  assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth),390);
  await expect(report).toBeVisible();
  assert.deepEqual(errors,[]);
  console.log('Registered artifact references and Markdown tables: safe result links, escaped feature IDs, numeric-column alignment, escape parity, safe line breaks, literal HTML/inline/fenced code and narrow layout passed.');
}finally{
  if(browser)await browser.close();
  if(server)await server.close();
  await rm(fixture,{recursive:true,force:true});
}
