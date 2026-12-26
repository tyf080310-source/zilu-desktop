const Icons = window.Icons;

const input = document.getElementById('search-input');
const drawer = document.getElementById('results-drawer');
const list = document.getElementById('results-list');
const hint = document.getElementById('hint-text');
const clearBtn = document.getElementById('clear-btn');

document.getElementById('search-icon').innerHTML = Icons.search;

let items = [];
let activeIdx = 0;
let seq = 0;

const hasBridge = () => Boolean(window.pywebview && window.pywebview.api);
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

function iconFor(kind) {
  if (kind === '网站') return { cls: 'site', svg: Icons.globe };
  if (kind === '窗口') return { cls: 'window', svg: Icons.window };
  return { cls: 'app', svg: Icons.app };
}

function renderList() {
  if (!input.value.trim()) {
    drawer.classList.add('hidden');
    clearBtn.classList.add('hidden');
    return;
  }
  clearBtn.classList.remove('hidden');
  drawer.classList.remove('hidden');
  if (!items.length) {
    list.innerHTML = `<div class="empty-row">${esc(hint.textContent || '未找到匹配项')}</div>`;
    return;
  }
  list.innerHTML = items.map((it, i) => {
    const ic = iconFor(it.kind);
    return `
      <div class="result-row ${i === activeIdx ? 'active' : ''}" data-idx="${i}">
        <div class="result-icon ${ic.cls}">${ic.svg}</div>
        <div class="result-meta">
          <div class="result-title">${esc(it.title)}</div>
          <div class="result-sub">${esc(it.subtitle || '')}</div>
        </div>
        <span class="result-kind">${esc(it.kind)}</span>
      </div>`;
  }).join('');
  list.querySelectorAll('.result-row').forEach((row) => {
    row.addEventListener('mouseenter', () => {
      activeIdx = Number(row.dataset.idx);
      list.querySelectorAll('.result-row').forEach((r, idx) => r.classList.toggle('active', idx === activeIdx));
    });
    row.addEventListener('click', () => launch(items[Number(row.dataset.idx)]));
  });
}

async function doSearch() {
  const q = input.value.trim();
  const id = ++seq;
  if (!q) {
    items = [];
    renderList();
    return;
  }
  if (!hasBridge()) {
    // Graceful mock for standalone browser preview
    items = [
      { title: 'B 站', subtitle: 'bilibili.com', kind: '网站', value: 'https://bilibili.com' },
      { title: 'VS Code', subtitle: 'code.exe', kind: '应用', value: 'code.exe' },
      { title: '记事本', subtitle: '无标题 - 记事本', kind: '窗口', value: [0, 0] },
    ].filter((x) => (x.title + x.subtitle).toLowerCase().includes(q.toLowerCase()));
    activeIdx = 0;
    hint.textContent = items.length ? '↑ ↓ 选择 · ↵ 打开' : '未找到匹配项';
    renderList();
    return;
  }
  const res = await window.pywebview.api.search(q);
  if (id !== seq) return;
  if(res.loading)setTimeout(()=>{if(id===seq && input.value.trim()===q)doSearch()},300);
  items = res.items || [];
  activeIdx = 0;
  hint.textContent = res.hint || '';
  renderList();
}

async function launch(item) {
  if (!item) return;
  if (!hasBridge()) {
    hint.textContent = `预览模式：将打开「${item.title}」`;
    return;
  }
  const res = await window.pywebview.api.launch(item);
  if (res && res.pending) hint.textContent = res.message || '正在打开…';
  else if (res && !res.ok && res.error) hint.textContent = res.error;
}

async function exitCurtain() {
  if (hasBridge()) await window.pywebview.api.close();
  else window.close();
}

async function updateClock() {
  const clockEl = document.getElementById('hero-clock');
  const dateEl = document.getElementById('hero-date');
  const statusEl = document.getElementById('status-text');
  if (hasBridge()) {
    try {
      const st = await window.pywebview.api.clock_state();
      document.getElementById('curtain-ai').textContent=st.ai?'停止 AI 协作':'启动 AI 协作';
      clockEl.textContent = st.running && st.countdown ? st.countdown : st.time;
      dateEl.textContent = st.running && st.countdown ? `专注倒计时 · ${st.policy}` : `${st.date} · ${st.weekday}`;
      statusEl.textContent = st.policy || '安静搜索';
      return;
    } catch {}
  }
  const now = new Date();
  clockEl.textContent = `${String(now.getHours()).padStart(2, '0')}:${String(now.getMinutes()).padStart(2, '0')}`;
  dateEl.textContent = `${now.getMonth() + 1}月${now.getDate()}日 · 周${'日一二三四五六'[now.getDay()]}`;
}

window.__resetSearch = () => {
  input.value = '';
  items = [];
  activeIdx = 0;
  renderList();
  input.focus();
  updateClock();
};

window.__curtainNote = (msg) => {
  hint.textContent = msg;
};

input.addEventListener('input', doSearch);
clearBtn.addEventListener('click', () => { input.value = ''; items = []; renderList(); input.focus(); });
document.getElementById('exit-btn').addEventListener('click', exitCurtain);

window.addEventListener('keydown', (e) => {
  if (e.key === 'Escape') {
    exitCurtain();
    return;
  }
  if (!items.length) return;
  if (e.key === 'ArrowDown') {
    e.preventDefault();
    activeIdx = (activeIdx + 1) % items.length;
    renderList();
  } else if (e.key === 'ArrowUp') {
    e.preventDefault();
    activeIdx = (activeIdx - 1 + items.length) % items.length;
    renderList();
  } else if (e.key === 'Enter') {
    e.preventDefault();
    launch(items[activeIdx]);
  }
});

updateClock();
setInterval(updateClock, 1000);
setTimeout(() => input.focus(), 60);

document.getElementById('curtain-ai').onclick=async()=>{
 if(!hasBridge())return;
 const r=await window.pywebview.api.toggle_ai();
 if(r.error)hint.textContent=r.error;
 updateClock();
};
