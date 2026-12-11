import assert from 'node:assert/strict';
import {test} from 'node:test';
import {readFileSync} from 'node:fs';
import {runInNewContext} from 'node:vm';
import ts from 'typescript';
const exports={};
runInNewContext(ts.transpileModule(readFileSync(new URL('../src/skillReviewTimeline.ts',import.meta.url),'utf8'),{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2020}}).outputText,{exports});
const {anchorProposal,reviewMessageIndex}=exports;
const user=body=>({role:'user',body}),agent=body=>({role:'agent',body});
const proposal={id:'p',evidence:'Start with findings'};
test('a pending draft follows its reply, and stays before the next turn regardless of review status',()=>{
 const messages=[user('Start with findings')];
 const anchor=anchorProposal(proposal,messages);
 assert.equal(reviewMessageIndex(anchor,messages),0);
 messages.push(agent('Draft ready'));assert.equal(reviewMessageIndex(anchor,messages),1);
 messages.push(user('Generate the final report'),agent('Report complete'));
 assert.equal(reviewMessageIndex(anchor,messages),1);
 for(const status of ['pending','accepted','rejected'])assert.equal(reviewMessageIndex(anchorProposal({...proposal,status},messages,anchor),messages),1);
});
test('reload and repeated identical instructions do not move an existing card to the bottom',()=>{
 const messages=[user('Start with findings'),agent('First draft')];
 const saved=JSON.parse(JSON.stringify(anchorProposal(proposal,messages)));
 messages.push(user('Start with findings'),agent('Another answer'));
 assert.equal(reviewMessageIndex(anchorProposal(proposal,messages,saved),messages),1);
 assert.equal(reviewMessageIndex(anchorProposal({...proposal,id:'new'},messages),messages),3);
});
test('different preferences attach to their own turns in restored history',()=>{
 const messages=[user('Start with findings'),agent('Draft'),user('Use accessible colours'),agent('Second draft'),user('Report'),agent('Done')];
 assert.equal(reviewMessageIndex(anchorProposal(proposal,messages),messages),1);
 assert.equal(reviewMessageIndex(anchorProposal({id:'q',evidence:'accessible colours'},messages),messages),3);
});
test('legacy proposals without matching evidence get a stable one-time fallback',()=>{
 const messages=[agent('Older history')];
 const anchor=anchorProposal(proposal,messages);
 messages.push(user('New question'),agent('New response'));
 assert.equal(reviewMessageIndex(anchorProposal(proposal,messages,anchor),messages),0);
});
test('invalid persisted indexes recover and empty history does not crash',()=>{
 assert.equal(reviewMessageIndex(anchorProposal(proposal,[]),[]),-1);
 const messages=[user('Start with findings'),agent('Draft')];
 assert.equal(reviewMessageIndex(anchorProposal(proposal,messages,{index:99,kind:'turn'}),messages),1);
});
