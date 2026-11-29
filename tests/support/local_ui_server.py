"""Isolated real application + synthetic local inference server for browser QA."""
import argparse
import json
import os
import tempfile
import threading
from contextlib import nullcontext
from pathlib import Path

p=argparse.ArgumentParser();p.add_argument('--port',type=int);p.add_argument('--model-port',type=int);args=p.parse_args()
provided_root=os.getenv('LIQUID_LOCAL_UI_ROOT')
temporary_root=nullcontext(provided_root) if provided_root else tempfile.TemporaryDirectory(prefix='liquid-local-ui-')
with temporary_root as temp:
    root=Path(temp)
    os.environ.pop("LIQUID_AGENT_USER_DATA_DIR", None)
    os.environ.pop("LIQUID_AGENT_INSTALLED_USER_DATA", None)
    os.environ["LIQUID_AGENT_DISABLE_PAGE_CLOSE_MONITOR"]="1"
    for name,sub in [('LIQUIDBIOPSY_CONFIG_DIR','config'),('LIQUID_AGENT_USER_MEMORY_ROOT','memory'),('LIQUID_BIOPSY_TASK_STATE_ROOT','state'),('LIQUID_BIOPSY_CONVERSATION_OUTPUT_ROOT','outputs'),('LIQUID_BIOPSY_SKILLS_ROOT','skills')]: os.environ[name]=str(root/sub)
    for key in ['OPENAI_API_KEY','GEMINI_API_KEY','GOOGLE_API_KEY','LIQUIDBIOPSY_LLM_PROVIDER','LIQUIDBIOPSY_LLM_API_KEY','LIQUID_AGENT_INHERITED_OPENAI_API_KEY']: os.environ.pop(key,None)
    from fastapi import FastAPI
    import uvicorn
    mock=FastAPI()
    skills_completed=set()
    qa_receipts={"completion_requests":0,"skills_requests":0,"verified_skills_receipts":0,"summary_requests":0,"verified_summary_receipts":0,"models_seen":[],"image_requests":0}
    @mock.get('/qa/receipts')
    def receipts():
        return qa_receipts
    @mock.post('/v1/chat/completions')
    def complete(body:dict):
        qa_receipts["completion_requests"]+=1
        if body.get('model') not in qa_receipts["models_seen"]:
            qa_receipts["models_seen"].append(body.get('model'))
        if any(isinstance(m.get('content'),list) and any(c.get('type')=='image_url' for c in m['content']) for m in body.get('messages',[])):
            qa_receipts["image_requests"]+=1
        names=[t['function']['name'] for t in body.get('tools',[])]
        messages=body['messages']
        summarizing=not names and messages[0].get('content','').startswith('Summarize task evidence')
        evidence=messages
        if summarizing:
            qa_receipts["summary_requests"]+=1
            text=messages[-1]['content']
            evidence=json.loads(text[text.index('\n[')+1:])
        verified=any(m.get('role')=='tool' and m.get('tool_call_id')=='skills-1'
                     and json.loads(m['content']).get('success') is True for m in evidence)
        if verified:
            skills_completed.add(body.get('model'))
            qa_receipts["verified_skills_receipts"]+=1
            if summarizing: qa_receipts["verified_summary_receipts"]+=1
        if body.get('model')=='qa-prose-only':
            message={'role':'assistant','content':'Synthetic server without a tool parser.'};finish='stop'
        elif 'local_probe' in names:
            message={'role':'assistant','content':None,'tool_calls':[{'id':'probe-1','type':'function','function':{'name':'local_probe','arguments':'{"value":7}'}}]};finish='tool_calls'
        elif summarizing:
            message={'role':'assistant','content':'The user asked which skill guides local inspection without analysis. Completed list_skills returned the privacy guidance catalog; its successful receipt is retained. No analysis was authorized or executed. Answer from this completed evidence rather than repeating the search.'};finish='stop'
        elif 'list_skills' in names and body.get('model') not in skills_completed:
            qa_receipts["skills_requests"]+=1
            message={'role':'assistant','content':None,'tool_calls':[{'id':'skills-1','type':'function','function':{'name':'list_skills','arguments':'{"query":"privacy"}'}}]};finish='tool_calls'
        else:
            message={'role':'assistant','content':'LOCAL_PROBE_OK' if not names and 'local_probe' in json.dumps(body) else 'Synthetic local server: the privacy skill guides local inspection. No scientific analysis was run.'};finish='stop'
        return {'choices':[{'message':message,'finish_reason':finish}]}
    threading.Thread(target=lambda:uvicorn.run(mock,host='127.0.0.1',port=args.model_port,log_level='error'),daemon=True).start()
    if os.getenv('LIQUID_LOCAL_UI_REAL_DOWNLOAD_ELIGIBILITY') == '1':
        # Exercise the production file-acquisition rules without downloading
        # real weights or loading a model. Normal QA keeps its existing fake
        # admission behavior; this opt-in fixture specifically catches the
        # regression where inference memory requirements disabled downloads.
        from liquidbiopsy_agent import local_model_downloads, local_setup
        download_hardware = json.loads(os.getenv('LIQUID_LOCAL_UI_DOWNLOAD_HARDWARE') or json.dumps({
            'system': 'Darwin', 'machine': 'arm64', 'os_version': '14.7',
            'memory_gib': 16.0, 'available_gib': 3.0, 'unified_memory': True,
            'gpus': [], 'runtime_supported': True,
        }))
        download_disk = float(os.getenv('LIQUID_LOCAL_UI_DOWNLOAD_DISK_GIB') or '200')
        if not isinstance(download_hardware, dict):
            raise ValueError('The download eligibility fixture requires a hardware object.')
        manager_type = local_model_downloads.LocalModelDownloadManager

        class RealDownloadEligibilityManager(manager_type):
            def __init__(self):
                super().__init__(test_mode=True)

            def _compatibility(self, spec, *, hardware=None, disk_free_gib=None):
                return self._download_compatibility(
                    spec, hardware=hardware or download_hardware,
                    disk_free_gib=download_disk if disk_free_gib is None else disk_free_gib,
                )

        local_model_downloads.LocalModelDownloadManager = RealDownloadEligibilityManager
        rejected = [local_setup.model_spec(value) for value in [
            'qwen3.5:9b', 'qwen3.8:27b', local_setup.MUSE_MODEL,
        ]]
        qa_receipts['download_eligibility'] = {
            'hardware': download_hardware, 'disk_free_gib': download_disk,
            'inference_plan': local_setup.make_plan(download_hardware, rejected, disk_free_gib=download_disk),
            'worker': 'disposable synthetic bytes; no runtime or model inference',
        }
    from liquidbiopsy_agent.web.app import create_app
    uvicorn.run(create_app(),host='127.0.0.1',port=args.port,log_level='error')
