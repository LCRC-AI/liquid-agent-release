import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import test from 'node:test';
import ts from 'typescript';
const source=await readFile(new URL('../src/uploadedAttachments.ts',import.meta.url),'utf8');
const code=ts.transpileModule(source,{compilerOptions:{module:ts.ModuleKind.ES2022,target:ts.ScriptTarget.ES2022}}).outputText;
const {validatedUploadResponse:validate}=await import('data:text/javascript;base64,'+Buffer.from(code).toString('base64'));
const file={attachment_id:'upload:'+'a'.repeat(32),name:'variants.csv',path:'/private/tmp/owned/variants.csv',size_bytes:293,mime:'text/csv'};
test('accepts the exact opaque file receipt and unchanged explicit image metadata',()=>{
 assert.deepEqual(validate({files:[file]},1),[file]);
 const image={name:'plot.png',path:'/private/tmp/owned/plot.png',size_bytes:100,mime:'image/png'};
 assert.deepEqual(validate({files:[image]},1),[image]);
 assert.deepEqual(validate({files:[{...file,path:'C:\\owned\\variants.csv'}]},1),[{...file,path:'C:\\owned\\variants.csv'}]);
});
test('rejects malformed/missing/extra fields and reconstructed file authority',()=>{
 for(const payload of [null,[],{}, {files:null},{files:[null]},{files:[{...file,attachment_id:undefined}]},
  {files:[{...file,attachment_id:'/private/tmp/raw.csv'}]},{files:[{...file,permission:true}]},
  {files:[{...file,name:'../escape.csv'}]},{files:[{...file,path:'relative.csv'}]},
  {files:[{...file,size_bytes:-1}]},{files:[{...file,size_bytes:1.2}]},{files:[{...file,size_bytes:50*1024*1024+1}]},
  {files:[{...file,mime:3}]},{files:[{...file,path:'/owned/\0file.csv'}]}])assert.deepEqual(validate(payload,1),[]);
 assert.deepEqual(validate({files:[file]},2),[]);
 assert.deepEqual(validate({files:[file,file]},2),[]);
});
test('checks total message bound, distinct selected IDs and the maximum file count',()=>{
 const many=Array.from({length:3},(_,i)=>({...file,attachment_id:'upload:'+String(i).repeat(32),size_bytes:40*1024*1024}));
 assert.deepEqual(validate({files:many},3),[]);
 assert.deepEqual(validate({files:Array.from({length:17},(_,i)=>({...file,attachment_id:'upload:'+i.toString(16).padStart(32,'0')}))},17),[]);
 const second={...file,attachment_id:'upload:'+'b'.repeat(32)};
 assert.deepEqual(validate({files:[file,second]},2),[file,second]);
});
