from html.parser import HTMLParser
import importlib.util
import json
from pathlib import Path
from urllib.parse import unquote, urlsplit

import pytest

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / 'frontend/dist/docs'
spec = importlib.util.spec_from_file_location('build_docs', ROOT / 'scripts/build_docs.py')
builder = importlib.util.module_from_spec(spec)
spec.loader.exec_module(builder)


class Page(HTMLParser):
    def __init__(self, path):
        super().__init__()
        self.links, self.ids = [], set()
        self.feed(path.read_text())

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if 'id' in attrs:
            self.ids.add(attrs['id'])
        for attribute in ('src', 'href'):
            if attrs.get(attribute):
                self.links.append(attrs[attribute])


def test_language_split_rejects_missing_translation():
    with pytest.raises(ValueError):
        builder.split_document('# English only')


def test_all_published_pages_have_separate_language_content():
    assert SITE.is_dir(), 'Run npm run build before this site acceptance test'
    config = builder.yaml.safe_load((ROOT / 'mkdocs.yml').read_text(encoding='utf-8'))
    for path in (ROOT / 'docs').rglob('*.md'):
        rel = path.relative_to(ROOT / 'docs')
        if builder.document_is_excluded(rel, config):
            continue
        en, zh = builder.split_document(path.read_text())
        assert '#english' not in en and '#chinese' not in zh
        for language, content in [('en', en), ('zh', zh)]:
            target = SITE / language / (rel.parent if rel.name == 'index.md' else rel.with_suffix('')) / 'index.html'
            assert target.is_file(), target
            html = target.read_text()
            assert 'BEGIN CHINESE TRANSLATION' not in html
            assert f'<html lang="{language}"' in html
            assert content.splitlines()[0].removeprefix('# ') in html


def test_internal_upgrade_evidence_is_excluded_from_publication(tmp_path):
    config = builder.yaml.safe_load((ROOT / 'mkdocs.yml').read_text(encoding='utf-8'))
    source = tmp_path / 'docs'
    staging = tmp_path / 'staging'
    excluded = {
        'development/upgrade-2026-10-03/requirements.md',
        'development/upgrade-2026-10-03/source-audit/receipt.json',
        'deployment/private-asset.png',
        'guides/codex-runtime.md',
        'reference/web-workbench-consistency-audit.md',
    }
    public = {'getting-started/quickstart.md', 'reference/bibliography.bib', 'releases/v0.2.md'}
    for name in sorted(excluded | public):
        path = source / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(name)
    builder.copy_public_docs(source, staging, config)
    assert {p.relative_to(staging).as_posix() for p in staging.rglob('*') if p.is_file()} == public
    for language in ('en', 'zh'):
        site = SITE / language
        assert not (site / 'development').exists()
        assert not (site / 'deployment').exists()
        pages = json.loads((site / 'search/search_index.json').read_text())['docs']
        locations = {page['location'].split('#')[0] for page in pages}
        for name in excluded:
            if name.endswith('.md'):
                assert name.removesuffix('.md') + '/' not in locations
        assert {'releases/v0.2/', 'guides/behavior-learning/', 'getting-started/installation/'} <= locations


def test_site_links_images_and_language_switches_resolve():
    failures = []
    pages = {path.resolve(): Page(path) for path in SITE.rglob('*.html')}
    for path in SITE.rglob('*.html'):
        for link in pages[path.resolve()].links:
            parsed = urlsplit(link)
            if parsed.scheme or parsed.netloc:
                continue
            target = (path.parent / unquote(parsed.path)).resolve() if parsed.path else path.resolve()
            if target.is_dir():
                target /= 'index.html'
            if not target.is_file():
                failures.append(f'{path.relative_to(SITE)} -> {link}')
            elif parsed.fragment and not parsed.fragment.startswith('/') and target.suffix == '.html':
                if target not in pages:
                    pages[target] = Page(target)
                if unquote(parsed.fragment) not in pages[target].ids:
                    failures.append(f'{path.relative_to(SITE)} -> missing anchor {link}')
    assert not failures, '\n'.join(failures[:40])


@pytest.mark.parametrize('language', ['en', 'zh'])
def test_search_index_contains_guides_and_not_other_language(language):
    data = json.loads((SITE / language / 'search/search_index.json').read_text())
    assert len(data['docs']) > 35
    text = ' '.join(item['text'] for item in data['docs'])
    assert 'BEGIN CHINESE TRANSLATION' not in text
    assert '下载与安装' in text if language == 'zh' else 'Download and install' in text


def test_local_service_serves_docs_not_spa():
    from fastapi.testclient import TestClient
    from liquidbiopsy_agent.web.app import create_app
    with TestClient(create_app()) as client:
        en = client.get('/docs/en/getting-started/installation/')
        zh = client.get('/docs/zh/getting-started/installation/')
        assert en.status_code == zh.status_code == 200
        assert 'Download and install' in en.text
        assert '下载与安装' in zh.text
        for page in (en, zh):
            assert 'github.com/LCRC-AI/liquid-agent-release/archive/refs/heads/main.zip' in page.text
            assert 'huggingface.co/datasets/LCRC-AI/liquid-agent' not in page.text
            for name in ('install_liquid_agent.command', 'install_liquid_agent_windows.cmd',
                         'install_liquid_agent_linux.sh', 'start_liquid_web.command',
                         'start_liquid_web_windows.cmd'):
                assert name in page.text and (ROOT / name).is_file()
        assert 'English documentation' in client.get('/docs').text
        assert 'swagger-ui' in client.get('/api/docs').text
        assert client.get('/docs/missing-page/').status_code == 404
        assert client.get('/api/system/health').status_code == 200
