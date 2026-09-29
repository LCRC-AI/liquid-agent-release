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
    @mock.post('/v1/chat/completions')
    def complete(body:dict):
        names=[t['function']['name'] for t in body.get('tools',[])]
        if 'local_probe' in names:
            message={'role':'assistant','content':None,'tool_calls':[{'id':'probe-1','type':'function','function':{'name':'local_probe','arguments':'{"value":7}'}}]};finish='tool_calls'
        elif 'list_skills' in names and not any(m.get('role')=='tool' for m in body['messages']):
            message={'role':'assistant','content':None,'tool_calls':[{'id':'skills-1','type':'function','function':{'name':'list_skills','arguments':'{"query":"privacy"}'}}]};finish='tool_calls'
        else:
            message={'role':'assistant','content':'LOCAL_PROBE_OK' if not names and 'local_probe' in json.dumps(body) else 'Synthetic local server: the privacy skill guides local inspection. No scientific analysis was run.'};finish='stop'
        return {'choices':[{'message':message,'finish_reason':finish}]}
    threading.Thread(target=lambda:uvicorn.run(mock,host='127.0.0.1',port=args.model_port,log_level='error'),daemon=True).start()
    from liquidbiopsy_agent.web.app import create_app
    uvicorn.run(create_app(),host='127.0.0.1',port=args.port,log_level='error')
