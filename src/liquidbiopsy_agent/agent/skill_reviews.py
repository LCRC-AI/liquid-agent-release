"""User-reviewed, private skill overlays. Model proposals never apply themselves."""
from __future__ import annotations
import difflib
import hashlib
import json
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

_LOCK = threading.RLock()
_LOCAL = threading.local()


@contextmanager
def _locked():
    """Serialize CLI/Web revisions, including separate server processes."""
    with _LOCK:
        if getattr(_LOCAL, 'held', False):
            yield
            return
        with (root() / 'review.lock').open('a+b') as handle:
            import os
            if os.name == 'nt':
                import msvcrt
                handle.write(b'0'); handle.flush(); handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
            else:
                import fcntl
                fcntl.flock(handle, fcntl.LOCK_EX)
            _LOCAL.held = True
            try:
                yield
            finally:
                _LOCAL.held = False
                if os.name == 'nt':
                    handle.seek(0)
                    msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    fcntl.flock(handle, fcntl.LOCK_UN)


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def root():
    from .skills import ensure_user_skill_root
    path = ensure_user_skill_root() / '.reviews'
    path.mkdir(parents=True, exist_ok=True)
    return path


def _write(path, data):
    temp = path.with_suffix('.' + uuid4().hex + '.tmp')
    temp.write_text(json.dumps(data, ensure_ascii=False, indent=2))
    temp.replace(path)


def _overlay(key):
    return root() / ('overlay-' + digest(key) + '.json')


def effective_body(key, original):
    path = _overlay(key)
    if not path.exists():
        return original
    data = json.loads(path.read_text())
    # A maintained skill update must never silently inherit a stale patch.
    return data['body'] if data['base_hash'] == digest(original) else original


def proposals(thread_id):
    with _locked():
        return sorted((json.loads(p.read_text()) for p in root().glob('proposal-*.json')
                       if not p.name.startswith('._')), key=lambda x: x['created_at']) if thread_id is None else [
            d for d in proposals(None) if d['thread_id'] == thread_id]


def propose(thread_id, key, edits, reason, evidence, user_message):
    from .skill_runtime import _documents, _resolve
    with _locked():
        key, doc = _resolve(key, _documents())
        if not evidence.strip() or evidence not in user_message:
            raise ValueError('Quote the current user instruction as evidence for this preference.')
        if not reason.strip() or len(reason) > 1000:
            raise ValueError('Provide a concise reason for a reusable preference.')
        base = effective_body(key, doc.body)
        proposed = base
        for edit in edits:
            before, after = edit['before'], edit['after']
            if not before and after.strip():
                proposed += '\n\n' + after.strip() + '\n'
            elif before and proposed.count(before) == 1:
                proposed = proposed.replace(before, after, 1)
            else:
                raise ValueError('Each replacement must match one exact passage; use an empty before for an addition.')
        if len(proposed.encode()) > 20000 or proposed == base:
            raise ValueError('Proposed skill must change content and stay within 20 KB.')
        for old in proposals(thread_id):
            if old['key'] == key and old['proposed'] == proposed and any(h['status']=='pending' for h in old['hunks']):
                return old
        a, b = base.splitlines(keepends=True), proposed.splitlines(keepends=True)
        hunks = []
        for tag, i, j, x, y in difflib.SequenceMatcher(a=a, b=b, autojunk=False).get_opcodes():
            if tag != 'equal':
                hunks.append({'id': str(len(hunks)), 'start': i, 'end': j,
                              'before': ''.join(a[i:j]), 'after': ''.join(b[x:y]), 'status': 'pending'})
        item = {'id':uuid4().hex,'thread_id':thread_id,'key':key,'title':doc.title,'reason':reason,
                'evidence':evidence,'created_at':datetime.now(timezone.utc).isoformat(),
                'base':base,'original_hash':digest(doc.body),'expected_hash':digest(base),'proposed':proposed,'hunks':hunks}
        _write(root()/('proposal-'+item['id']+'.json'),item)
        return item


def review(thread_id, proposal_id, decision, hunk_id=None):
    from .skill_runtime import _documents, _resolve
    if decision not in {'accept','reject'}:
        raise ValueError('Decision must be accept or reject.')
    if len(proposal_id)!=32 or any(c not in '0123456789abcdef' for c in proposal_id):
        raise ValueError('Invalid proposal identifier.')
    with _locked():
        path=root()/('proposal-'+proposal_id+'.json')
        if not path.exists():raise ValueError('Proposal not found.')
        item=json.loads(path.read_text())
        if item['thread_id']!=thread_id:raise ValueError('Proposal belongs to another conversation.')
        if hunk_id is not None and not any(h['id']==hunk_id for h in item['hunks']):
            raise ValueError('Change not found in this proposal.')
        pending=[h for h in item['hunks'] if h['status']=='pending' and (hunk_id is None or h['id']==hunk_id)]
        if not pending:return item
        key,doc=_resolve(item['key'],_documents())
        if decision=='accept' and (digest(doc.body)!=item['original_hash'] or digest(effective_body(key,doc.body))!=item['expected_hash']):
            raise ValueError('Skill changed since this draft. Reject it and request a fresh proposal.')
        for h in pending:h['status']='accepted' if decision=='accept' else 'rejected'
        if decision=='accept':
            lines=item['base'].splitlines(keepends=True)
            for h in reversed(item['hunks']):
                if h['status']=='accepted':lines[h['start']:h['end']]=[h['after']]
            body=''.join(lines)
            _write(_overlay(key),{'key':key,'base_hash':item['original_hash'],'body':body,'proposal_id':proposal_id})
            item['expected_hash']=digest(body)
        _write(path,item)
        return item
