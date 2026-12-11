"""Native OS smoke checks; exercised by the installation CI matrix."""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT=Path(__file__).resolve().parents[1]


def test_python_cli_local_model_commands(tmp_path):
    env={**os.environ,"PYTHONPATH":str(ROOT/'src')}
    result=subprocess.run([sys.executable,'-m','liquidbiopsy_agent.cli','local-models','hardware'],env=env,capture_output=True,text=True,timeout=30)
    assert result.returncode==0,result.stderr
    assert json.loads(result.stdout)['system'] in {'Darwin','Linux','Windows'}
    result=subprocess.run([sys.executable,'-m','liquidbiopsy_agent.cli','local-models','setup','--models-dir',str(tmp_path/'weights'),'--dry-run'],env=env,capture_output=True,text=True,timeout=30)
    assert result.returncode==0,result.stderr
    assert not (tmp_path/'weights').exists()


def test_node_launcher_passthrough_and_local_plan(tmp_path):
    node=shutil.which('node')
    if not node: pytest.skip('Node.js not installed')
    result=subprocess.run([node,str(ROOT/'frontend/bin/liquid-agent.mjs'),'local-models','list'],env={**os.environ,'LIQUID_AGENT_PYTHON':sys.executable,'LIQUID_AGENT_NO_BANNER':'1','LIQUID_AGENT_ALREADY_IN_ENV':'1'},capture_output=True,text=True,timeout=30)
    assert result.returncode==0,result.stderr
    assert json.loads(result.stdout)['profiles']==[]


def test_native_installer_without_dependency_changes(tmp_path):
    if os.name=='nt':
        shell=shutil.which('pwsh') or shutil.which('powershell')
        if not shell: pytest.skip('PowerShell unavailable')
        args=[shell,'-NoProfile','-ExecutionPolicy','Bypass','-File',str(ROOT/'scripts/install_liquid_agent_cli.ps1'),'-UserDataDir',str(tmp_path/'user-data'),'-SkipDependencies','-Python',sys.executable]
        env={**os.environ,'LIQUID_AGENT_GLOBAL_BIN':str(tmp_path/'commands')}
    else:
        args=['bash',str(ROOT/'scripts/install_liquid_agent_cli.sh'),'--user-data-dir',str(tmp_path/'user-data')]
        env={**os.environ,'LIQUID_AGENT_SKIP_DEPENDENCY_INSTALL':'1','LIQUID_AGENT_GLOBAL_BIN':str(tmp_path/'commands'),'LIQUID_AGENT_PYTHON':sys.executable}
    result=subprocess.run(args,env=env,stdin=subprocess.DEVNULL,capture_output=True,text=True,timeout=30)
    assert result.returncode==0,result.stdout+result.stderr
    receipt=json.loads((tmp_path/'commands'/'.liquid-agent-install.json').read_text())
    assert receipt['user_data_dir']==str(tmp_path/'user-data')
    assert receipt['model_dirs']==[{'path':str(tmp_path/'user-data'/'models'),'owned':True,
                                   'owner_repo_root':str(ROOT),'owner_python':sys.executable}]
    if os.name!='nt':
        for name in ['liquid-agent','liquid-agt','liq']:
            target=tmp_path/'commands'/name
            assert target.exists() and os.access(target,os.X_OK)
            assert subprocess.run(['bash','-n',str(target)]).returncode==0


def test_shell_local_selection_keeps_cloud_pin():
    from liquidbiopsy_agent.agent import local_models as lm,llm
    from liquidbiopsy_agent.shell import ShellState,_set_llm,_save_llm_state
    llm.save_llm_settings({'provider':'openai','model':'gpt-test','api_key':'synthetic-cloud'})
    lm.save_profile({'id':'test','model':'my-local','base_url':'http://localhost:11435/v1'})
    state=ShellState(llm_provider='openai',llm_api_key='synthetic-cloud')
    _set_llm(state,'local','test')
    assert state.llm_api_key is None and state.llm_client().enabled
    _save_llm_state(state)
    assert llm.get_saved_provider_settings('openai')['model']=='gpt-test'
    assert llm.get_saved_provider_settings('local')['model']=='test'


@pytest.mark.skipif(os.name=='nt',reason='POSIX opt-in path; PowerShell has a separate native CI check')
def test_posix_optional_local_install_plan_preserves_storage(tmp_path):
    destination=tmp_path/'user data with spaces'/'models'
    env={**os.environ,'LIQUID_AGENT_SKIP_DEPENDENCY_INSTALL':'1','LIQUID_AGENT_GLOBAL_BIN':str(tmp_path/'commands'),'LIQUID_AGENT_PYTHON':sys.executable}
    result=subprocess.run(['bash',str(ROOT/'scripts/install_liquid_agent_cli.sh'),'--user-data-dir',str(destination.parent),'--with-local-models','--dry-run'],env=env,stdin=subprocess.DEVNULL,capture_output=True,text=True,timeout=40)
    assert result.returncode==0,result.stdout+result.stderr
    assert 'estimated_only' in result.stdout and destination.is_dir()
    assert not (destination/'blobs').exists()
