"""Opt-in live API smoke server. Credentials are read-only; task state is disposable."""
import argparse
import os
import tempfile
from contextlib import nullcontext
from pathlib import Path

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--port', type=int, required=True)
    parser.add_argument('--live-openai', action='store_true', required=True)
    parser.add_argument('--data-root', type=Path)
    parser.add_argument('--state-root', type=Path)
    parser.add_argument('--resume-state', action='store_true', help='Resume only a marked disposable QA directory.')
    args = parser.parse_args()

    from liquidbiopsy_agent.agent.llm import LLMClient
    client = LLMClient(provider='openai', model='auto')
    if not client.enabled:
        raise SystemExit('An existing configured OpenAI key is required for this opt-in test.')
    key, model = client.api_key, client.model
    if args.resume_state and not args.state_root:
        parser.error('--resume-state requires --state-root')
    if args.state_root:
        marker = args.state_root / '.liquid-live-qa'
        if args.resume_state:
            if not marker.is_file() or marker.read_text() != 'disposable-live-qa-v1\n':
                parser.error('Only a marked disposable QA directory can be resumed.')
        else:
            args.state_root.mkdir(parents=True, exist_ok=False)
            marker.write_text('disposable-live-qa-v1\n')
    with (nullcontext(str(args.state_root)) if args.state_root else tempfile.TemporaryDirectory(prefix='liquid-live-cloud-security-')) as temp:
        for name in ('LIQUIDBIOPSY_CONFIG_DIR', 'LIQUID_AGENT_USER_MEMORY_ROOT', 'LIQUID_BIOPSY_DATA_ROOT',
                     'LIQUID_BIOPSY_TASK_STATE_ROOT', 'LIQUID_BIOPSY_CONVERSATION_OUTPUT_ROOT', 'LIQUID_BIOPSY_SKILLS_ROOT'):
            os.environ[name] = str(Path(temp) / name)
        if args.data_root:
            os.environ['LIQUID_BIOPSY_DATA_ROOT'] = str(args.data_root.resolve())
        for name in ('OPENAI_API_KEY', 'LIQUID_AGENT_INHERITED_OPENAI_API_KEY', 'GEMINI_API_KEY',
                     'GOOGLE_API_KEY', 'LIQUIDBIOPSY_LLM_API_KEY', 'LIQUIDBIOPSY_LLM_PROVIDER'):
            os.environ.pop(name, None)
        os.environ.update(OPENAI_API_KEY=key, LIQUIDBIOPSY_LLM_MODEL=model,
                          LIQUID_AGENT_DISABLE_PAGE_CLOSE_MONITOR='1')
        import uvicorn
        from liquidbiopsy_agent.web.app import create_app
        uvicorn.run(create_app(), host='127.0.0.1', port=args.port, log_level='warning')


if __name__ == "__main__":
    main()
