import assert from 'node:assert/strict';
import {test} from 'node:test';
import {readFileSync} from 'node:fs';
import {runInNewContext} from 'node:vm';
import ts from 'typescript';
const exports = {};
runInNewContext(ts.transpileModule(readFileSync(new URL('../src/taskActivityState.ts', import.meta.url), 'utf8'), {compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2020}}).outputText, {exports});
const {emptyActivityReceipt, observeActivity, parseActivity, readTask} = exports;
const active = {conversation_id:'A',job_id:'job-a',status:'running',source_paths:['/data/A']};
const done = {...active,status:'completed',finished_at:new Date(2000).toISOString()};
const plain = value => JSON.parse(JSON.stringify(value));
const watched = () => observeActivity(emptyActivityReceipt(),[active],[],'B');

test('incomplete or malformed activity is rejected before React state updates',()=>{
 for(const payload of [null,{},[],{tasks:null,completed:[]},{tasks:[null],completed:[]},
   {tasks:[{...active,source_paths:null}],completed:[]},{tasks:[],completed:[null]},
   {tasks:[],completed:[{...done,finished_at:'invalid'}]}]) assert.throws(()=>parseActivity(payload));
 assert.deepEqual(plain(parseActivity({tasks:[active],completed:[done]})),{tasks:[active],completed:[done]});
});

test('background completion becomes unread and opening it clears the dot',()=>{
 const finished=observeActivity(watched(),[],[done],'B');
 assert.deepEqual(plain(finished.unread),['A']);
 const opened=readTask(finished,'A',3000);
 assert.deepEqual(plain(observeActivity(opened,[],[done],'B').unread),[]);
});
test('completion in the visible conversation never creates unread activity',()=>{
 const receipt=observeActivity(watched(),[],[done],'A');
 assert.deepEqual(plain(observeActivity(receipt,[],[done],'B').unread),[]);
});
test('late status delivery after reading or leaving the completed task stays read',()=>{
 const read=readTask(watched(),'A',2500);
 assert.deepEqual(plain(observeActivity(read,[],[done],'B').unread),[]);
});
test('leaving before the task finishes still produces a dot',()=>{
 const left=readTask(watched(),'A',1500);
 assert.deepEqual(plain(observeActivity(left,[],[done],'B').unread),['A']);
});
test('persisted running receipts recover completions after a page reload',()=>{
 const restored=JSON.parse(JSON.stringify(watched()));
 assert.deepEqual(plain(observeActivity(restored,[],[done],'B').unread),['A']);
});
test('missing jobs and historical completions are not proof of newly unread work',()=>{
 assert.deepEqual(plain(observeActivity(watched(),[],[],'B').unread),[]);
 assert.deepEqual(plain(observeActivity(emptyActivityReceipt(),[],[done],'B').unread),[]);
});
test('failure and cancellation also end background work without duplicate notifications',()=>{
 for(const status of ['failed','cancelled','completed_with_skips','blocked']){
  const result=observeActivity(watched(),[],[{...done,status}],'B');
  assert.deepEqual(plain(observeActivity(result,[],[{...done,status}],'B').unread),['A']);
 }
});
