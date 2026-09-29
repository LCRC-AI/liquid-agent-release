// Run only after an explicit Try it navigation. Ordinary documentation reading
// never discovers local services, and detection never calls an analysis API.
(async () => {
  const url = new URL(location.href);
  if (url.searchParams.get('launch') !== '1') return;
  // Back/reload must not trap someone in an automatic redirect loop.
  url.searchParams.delete('launch');
  history.replaceState(history.state, '', url);
  const home = document.querySelector('.docs-home');
  const article = document.querySelector('article');
  if (!home || !article) return;

  const chinese = document.documentElement.lang === 'zh';
  const status = document.createElement('p');
  status.setAttribute('role', 'status');
  status.className = 'workspace-handoff-status';
  status.textContent = chinese ? '正在查找已运行的本地工作台…' : 'Checking for a running local workspace…';
  article.prepend(status);

  const isLocal = value => {
    try {
      const candidate = new URL(value);
      return ['http:', 'https:'].includes(candidate.protocol)
        && ['localhost', '127.0.0.1', '[::1]'].includes(candidate.hostname)
        && !candidate.username && !candidate.password;
    } catch { return false; }
  };
  const probe = async origin => {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 1500);
    try {
      const response = await fetch(new URL('/api/system/health', origin), {
        signal: controller.signal, credentials: 'omit', cache: 'no-store',
      });
      if (!response.ok) return null;
      const health = await response.json();
      return health?.status === 'ok' && health?.app === 'liquidbiopsy-agent-web' ? origin : null;
    } catch { return null; }
    finally { clearTimeout(timer); }
  };

  // The current origin preserves its port and browser storage namespace. Do
  // not replace localhost with 127.0.0.1 when returning to an existing session.
  const current = new URL(home.href).origin;
  let runtime = isLocal(current) ? await probe(current) : null;
  if (!runtime) {
    let remembered;
    try { remembered = localStorage.getItem('liquid-agent.last-local-origin'); } catch {}
    const candidates = [...new Set([
      ...(remembered && isLocal(remembered) ? [new URL(remembered).origin] : []),
      'http://127.0.0.1:8765', 'http://localhost:8765',
    ])].filter(origin => origin !== current);
    // Keep deterministic priority even when requests finish out of order.
    const found = await Promise.all(candidates.map(probe));
    runtime = found.find(Boolean);
  }
  if (runtime) {
    try { localStorage.setItem('liquid-agent.last-local-origin', runtime); } catch {}
    status.textContent = chinese ? '已找到本地工作台，正在恢复…' : 'Local workspace found. Resuming…';
    location.replace(new URL('/#/agent', runtime));
  } else {
    status.textContent = chinese
      ? '暂时无法连接本地工作台。请按下方步骤启动 liquid-agent，或打开已运行服务的地址。'
      : 'No local workspace could be reached. Start liquid-agent using the steps below, or open the address of your running service.';
  }
})();
