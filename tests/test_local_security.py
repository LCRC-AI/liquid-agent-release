"""Security regressions use real loopback HTTP, with synthetic content only."""
import asyncio
import json
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import httpx
import pytest
from fastapi.testclient import TestClient

from liquidbiopsy_agent.agent import llm, local_models as lm
from liquidbiopsy_agent.agent.local_http import LocalHTTPTransport, AsyncLocalHTTPTransport
from liquidbiopsy_agent.web.app import create_app


@pytest.fixture
def recorder():
    servers = []
    def start(reply=None):
        received = []
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass
            def do_POST(self):
                body = self.rfile.read(int(self.headers.get('content-length', '0')))
                received.append({'path': self.path, 'host': self.headers.get('host'),
                                 'authorization': self.headers.get('authorization'), 'body': json.loads(body)})
                if reply:
                    return reply(self)
                tool_result = any(m.get('role') == 'tool' for m in received[-1]['body'].get('messages', []))
                message = ({'role': 'assistant', 'content': 'LOCAL_PROBE_OK'} if tool_result else
                           {'role': 'assistant', 'tool_calls': [{'id': 'probe-1', 'type': 'function',
                            'function': {'name': 'local_probe', 'arguments': '{"value":7}'}}]})
                self.send_response(200)
                self.send_header('Content-Type', 'application/json')
                self.end_headers()
                self.wfile.write(json.dumps({'choices': [{'message': message, 'finish_reason': 'stop' if tool_result else 'tool_calls'}]}).encode())
        server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        servers.append((server, thread))
        return f'http://127.0.0.1:{server.server_port}', received
    yield start
    for server, thread in servers:
        server.shutdown()
        server.server_close()
        thread.join(2)


def test_real_probe_ignores_proxies_and_cloud_keys(recorder, monkeypatch):
    url, seen = recorder()
    proxy, proxy_seen = recorder()
    for name in ('HTTP_PROXY', 'HTTPS_PROXY', 'ALL_PROXY', 'http_proxy', 'https_proxy', 'all_proxy'):
        monkeypatch.setenv(name, proxy)
    monkeypatch.setenv('NO_PROXY', '')
    monkeypatch.setenv('OPENAI_API_KEY', 'synthetic-cloud-key')
    lm.save_profile({'id': 'private', 'model': 'test', 'base_url': url + '/v1', 'api_key': 'synthetic-local-key'})
    assert lm.probe_profile('private')['tools_verified']
    assert len(seen) == 2 and not proxy_seen
    assert all(r['authorization'] == 'Bearer synthetic-local-key' for r in seen)
    assert 'synthetic-cloud-key' not in json.dumps(seen)


def test_real_redirect_does_not_forward_prompt_or_key(recorder):
    target, leaked = recorder()
    def redirect(handler):
        handler.send_response(307)
        handler.send_header('Location', target + '/v1/chat/completions')
        handler.end_headers()
    url, seen = recorder(redirect)
    lm.save_profile({'id': 'redirect', 'model': 'test', 'base_url': url + '/v1', 'api_key': 'synthetic-local-key'})
    with pytest.raises(ValueError, match='HTTP 307') as exc:
        lm.probe_profile('redirect')
    assert len(seen) == 1 and not leaked
    assert 'synthetic-local-key' not in str(exc.value)


@pytest.mark.parametrize('asynchronous', [False, True])
def test_dns_is_pinned_before_real_socket_connection(recorder, monkeypatch, asynchronous):
    url, seen = recorder()
    port = int(url.rsplit(':', 1)[1])
    original = socket.getaddrinfo
    lookups = []
    def rebinding(host, port, *args, **kwargs):
        if host in {'model.local', b'model.local'}:
            lookups.append(host)
            return original('127.0.0.1' if len(lookups) == 1 else '8.8.8.8', port, *args, **kwargs)
        return original(host, port, *args, **kwargs)
    monkeypatch.setattr(socket, 'getaddrinfo', rebinding)
    endpoint = f'http://model.local:{port}/v1/chat/completions'
    async def run():
        async with httpx.AsyncClient(transport=AsyncLocalHTTPTransport(), trust_env=False) as client:
            return await client.post(endpoint, json={'messages': []})
    if asynchronous:
        response = asyncio.run(run())
    else:
        with httpx.Client(transport=LocalHTTPTransport(), trust_env=False) as client:
            response = client.post(endpoint, json={'messages': []})
    assert response.status_code == 200 and len(lookups) == 1
    assert seen[0]['host'] == f'model.local:{port}'
    with pytest.raises(ValueError, match='outside'):
        with httpx.Client(transport=LocalHTTPTransport(), trust_env=False) as client:
            client.post(endpoint, json={'messages': []})
    assert len(seen) == 1


def test_pinned_https_keeps_sni_and_host(monkeypatch):
    from liquidbiopsy_agent.agent.local_http import pinned_request
    monkeypatch.setattr(socket, 'getaddrinfo', lambda *a, **k: [(None, None, None, None, ('10.1.2.3', 443))])
    pinned = pinned_request(httpx.Request('POST', 'https://model.local/v1/chat/completions', json={}))
    assert pinned.url.host == '10.1.2.3'
    assert pinned.headers['host'] == pinned.extensions['sni_hostname'] == 'model.local'


def test_cross_site_mutations_and_dns_rebinding_blocked(monkeypatch):
    monkeypatch.setenv('LIQUID_AGENT_DISABLE_HARD_EXIT', '1')
    monkeypatch.setenv('LIQUID_AGENT_DISABLE_PAGE_CLOSE_MONITOR', '1')
    client = TestClient(create_app(), base_url='http://127.0.0.1:8765')
    for endpoint in ('/api/session', '/api/llm/local', '/api/llm/config', '/api/system/page-close'):
        response = client.post(endpoint, json={}, headers={'Origin': 'https://attacker.example'})
        assert response.status_code == 403
    for path in ('/api/llm/config', '/api/system/force-shutdown', '/api/system/page-close'):
        assert client.get(path, headers={'Sec-Fetch-Site': 'cross-site'}).status_code == 403
        assert client.get(path, headers={'Host': 'attacker.example'}).status_code == 403
        assert client.get(path, headers={'Origin': 'null'}).status_code == 403
    assert not lm.config_path().exists()
    assert client.get('/api/system/health', headers={'Origin': 'https://portal.example'}).status_code == 200
    for origin in ('http://127.0.0.1:8765', 'http://localhost:5173'):
        assert client.post('/api/session', json={}, headers={'Origin': origin}).status_code == 200
    assert client.get('/api/llm/config').status_code == 200


@pytest.mark.parametrize('broken', ['{broken', '{"version":1,"profiles":{"bad":null}}',
                                  '{"version":1,"profiles":{"bad":{"id":"bad","model":"x","runtime":[]}}}'])
def test_broken_optional_local_registry_does_not_break_cloud_ui(broken, monkeypatch):
    monkeypatch.delenv('LIQUIDBIOPSY_LLM_PROVIDER')
    llm.save_llm_settings({'provider': 'openai', 'model': 'auto', 'api_key': 'synthetic-saved-key'})
    before = llm.get_saved_llm_config_path().read_bytes()
    lm.config_path().write_text(broken)
    client = TestClient(create_app(), raise_server_exceptions=False)
    config = client.get('/api/llm/config')
    assert config.status_code == 200
    assert config.json()['status']['provider'] == 'openai'
    assert {c['provider'] for c in config.json()['model_choices']} == {'openai', 'gemini'}
    assert client.get('/api/llm/local').status_code == 400
    assert llm.get_saved_llm_config_path().read_bytes() == before
    assert 'synthetic-saved-key' not in config.text
    assert not llm.LLMClient(provider='local', model='bad').enabled
