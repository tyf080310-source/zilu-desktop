const Icons = window.Icons;

const input = document.getElementById('search-input');
const drawer = document.getElementById('results-drawer');
const list = document.getElementById('results-list');
const hint = document.getElementById('hint-text');
const clearBtn = document.getElementById('clear-btn');
const corner = document.querySelector('.corner');

document.getElementById('search-icon').innerHTML = Icons.search;

let items = [];
let activeIdx = 0;
let seq = 0;
let required = null;

const hasBridge = () => Boolean(window.pywebview && window.pywebview.api);
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

function iconFor(kind) {
  if (kind === '网站') return { cls: 'site', svg: Icons.globe };
  if (kind === '窗口') return { cls: 'window', svg: Icons.window };
  return { cls: 'app', svg: Icons.app };
}

function renderList() {
  list.inert = false;
  if (!input.value.trim()) {
    list.replaceChildren();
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
    const pin = required === false
      ? `<button class="pin-result" title="${it.kind==='窗口'?'仅加入本次标签栏':'不立即打开，下次仍保留'}">${it.kind==='窗口'?'＋ 添加':'＋ 固定'}</button>`
      : '';
    return `
      <div class="result-row ${i === activeIdx ? 'active' : ''}" data-idx="${i}">
        <div class="result-icon ${ic.cls}">${ic.svg}</div>
        <div class="result-meta">
          <div class="result-title">${esc(it.title)}</div>
          <div class="result-sub">${esc(it.subtitle || '')}</div>
        </div>
        <span class="result-kind">${esc(it.kind)}</span>
        ${pin}
      </div>`;
  }).join('');
  list.querySelectorAll('.result-row').forEach((row) => {
    row.addEventListener('mouseenter', () => {
      activeIdx = Number(row.dataset.idx);
      list.querySelectorAll('.result-row').forEach((r, idx) => r.classList.toggle('active', idx === activeIdx));
    });
    row.querySelector('.pin-result')?.addEventListener('click', async e=>{
      e.stopPropagation();
      if(!hasBridge() || required !== false)return;
      const request = seq;
      const r=await window.pywebview.api.add(items[Number(row.dataset.idx)]);
      if (request !== seq || required !== false) return;
      hint.textContent=r.message||r.error;
      if(r.ok)e.target.textContent='已添加';
      input.focus();
    });
    row.addEventListener('click', () => launch(items[Number(row.dataset.idx)]));
  });
}

async function doSearch(retry = false) {
  const q = input.value.trim();
  const id = ++seq;
  if (!q || !hasBridge()) {
    items = [];
    list.replaceChildren();
    drawer.classList.add('hidden');
    clearBtn.classList.toggle('hidden', !q);
    return;
  }
  if (!retry) {
    // Keep the search field still while the next results load. Old rows cannot launch.
    items = [];
    activeIdx = 0;
    list.inert = true;
    clearBtn.classList.remove('hidden');
  }
  let res;
  try {
    res = await window.pywebview.api.search(q);
  } catch {
    res = {hint: '搜索暂不可用，请重试'};
  }
  if (id !== seq) return;
  if(res.loading)setTimeout(()=>{if(id===seq && input.value.trim()===q)doSearch(true)},300);
  items = res.items || [];
  activeIdx = 0;
  hint.textContent = res.hint || '';
  renderList();
}

async function launch(item) {
  if (!item || !hasBridge()) return;
  const request = seq;
  const res = await window.pywebview.api.launch(item);
  if (request !== seq) return;
  if (res && res.pending) hint.textContent = res.message || '正在打开…';
  else if (res && !res.ok && res.error) hint.textContent = res.error;
}

async function exitCurtain() {
  if (hasBridge()) await window.pywebview.api.close();
  else window.close();
}

let reset=0, clockRequest=0, appliedClock=0;
async function updateClock() {
  const clockEl = document.getElementById('hero-clock');
  const dateEl = document.getElementById('hero-date');
  const statusEl = document.getElementById('status-text');
  if (hasBridge()) {
    const id = ++clockRequest;
    try {
      const st = await window.pywebview.api.clock_state();
      if (id < appliedClock) return;
      appliedClock = id;
      const wasRequired = required;
      required = !!st.required;
      corner.hidden = required;
      document.body.classList.toggle('workspace',!st.searching);
      if (st.reset !== reset || (required && wasRequired === false)) {
        reset = st.reset;
        window.__resetSearch();
      } else if (wasRequired !== required && items.length) {
        renderList();
      }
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
  ++seq;
  input.focus();
};

window.__curtainNote = (msg) => {
  hint.textContent = msg;
};

input.addEventListener('input',()=>{
  if(hasBridge() && input.value)window.pywebview.api.typing();
  doSearch();
});
clearBtn.addEventListener('click', window.__resetSearch);
document.getElementById('exit-btn').addEventListener('click', exitCurtain);

window.addEventListener('keydown', async (e) => {
  if (e.isComposing) return;
  if (e.key === 'Escape') {
    e.preventDefault();
    if (e.repeat) return;
    if (!hasBridge()) return window.__resetSearch();
    try {
      // A scheduled session can start between polls. Never request exit on a stale mode.
      const st = await window.pywebview.api.clock_state();
      if (required === false && !st.required) return exitCurtain();
      window.__resetSearch();
      if (!st.searching) await window.pywebview.api.show_search();
    } catch {
      window.__resetSearch();
    }
    return;
  }
  if (!items.length || e.target!==input) return;
  if (e.key === 'ArrowDown') {
    e.preventDefault();
    activeIdx = (activeIdx + 1) % items.length;
    renderList();list.children[activeIdx]?.scrollIntoView({block:'nearest'});
  } else if (e.key === 'ArrowUp') {
    e.preventDefault();
    activeIdx = (activeIdx - 1 + items.length) % items.length;
    renderList();list.children[activeIdx]?.scrollIntoView({block:'nearest'});
  } else if (e.key === 'Enter') {
    e.preventDefault();
    launch(items[activeIdx]);
  }
});

window.addEventListener('pywebviewready', () => {
  updateClock();
  if (input.value.trim()) doSearch();
}, {once: true});
updateClock();
setInterval(updateClock, 350);
setTimeout(() => input.focus(), 60);

