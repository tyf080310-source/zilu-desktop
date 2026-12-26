const Icons = window.Icons;

const WEEKDAYS = ['一', '二', '三', '四', '五', '六', '日'];
const NAV_ITEMS = [
  { key: 'home', label: '专注', icon: 'target' },
  { key: 'schemes', label: '方案', icon: 'layers' },
  { key: 'study', label: '专注桌面', icon: 'monitor' },
];

const RING_RADIUS = 108;
const RING_CIRCUM = 2 * Math.PI * RING_RADIUS;

// Browser fallback state so UI is always inspectable even without pywebview
const fallbackState = {
  theme: 'light', hasPassword: false, running: false, armed: false, curtainOpen: false,
  durationMinutes: 45, remainingSeconds: 2700, endLabel: '',
  manualPolicy: '只计时', muteEnabled: false, muteCount: 0, muteItems: [], popItems: [],
  planMode: '只计时', daily: 0, stretch: 50, pause: 10,
  todayActive: '0 分 00 秒', todayFocus: '0 分 00 秒', todayRounds: 0,
  schemes: [
    { name: '只计时', kind: '计时', count: 0, builtin: true },
  ],
  profiles: [],
  schedules: [],
  pendingSchedules: 0, nextScheduleTip: '尚未启用定时时段',
  presetSites: [
    { host: 'bilibili.com', name: 'B 站' }, { host: 'x.com', name: '推特 X' }, { host: 'douyin.com', name: '抖音' },
    { host: 'youtube.com', name: 'YouTube' }, { host: 'zhihu.com', name: '知乎' }, { host: 'xiaohongshu.com', name: '小红书' },
    { host: 'weibo.com', name: '微博' }, { host: 'taobao.com', name: '淘宝' },
  ],
  aiActive: false,
  aiTargets: [
    { id: 'hermes', name: 'Hermes', kind: '桌面', enabled: false, custom: false },
    { id: 'deepseek', name: 'DeepSeek', kind: '桌面', enabled: false, custom: false },
    { id: 'harness', name: 'Harness', kind: '桌面', enabled: false, custom: false },
    { id: 'chatgpt', name: 'ChatGPT', kind: '桌面', enabled: false, custom: false },
    { id: 'muse', name: 'Muse', kind: '桌面', enabled: false, custom: false },
    { id: 'antigravity', name: 'Antigravity', kind: '桌面', enabled: false, custom: false },
    { id: 'gemini', name: 'Gemini', kind: '桌面', enabled: false, custom: false },
    { id: 'chatgpt-web', name: 'ChatGPT 网页版', kind: '网页', enabled: false, custom: false },
    { id: 'muse-web', name: 'Muse 网页版', kind: '网页', enabled: false, custom: false },
    { id: 'gemini-web', name: 'Gemini 网页版', kind: '网页', enabled: false, custom: false },
  ],
  aiLimitMinutes: 3,
  planSummary: '保存不会自动启动限制',
};

let S = structuredClone(fallbackState);
S.profiles=S.profiles.filter(p=>!p.builtin);
S.countdowns=[{index:0,name:'日常专注',minutes:45,method:'只计时',quiet:''}];
S.quietProfiles=[];
S.schedules.forEach(v=>{if(!S.profiles.some(p=>p.name===v.method))v.method='只计时'});
let currentPage = 'home';
let lockMode = 'countdown'; // 'countdown' | 'schedule' — parallel trigger modes!
let backTarget = null;
let pollTimer = null;

const hasBridge = () => Boolean(window.pywebview && window.pywebview.api);
const api = () => window.pywebview.api;

const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

function fmtClock(sec) {
  const s = Math.max(0, Math.floor(sec));
  const m = Math.floor(s / 60);
  const r = s % 60;
  return `${String(m).padStart(2, '0')}:${String(r).padStart(2, '0')}`;
}

function toast(message, isError = false) {
  const stack = document.getElementById('toast-stack');
  const el = document.createElement('div');
  el.className = `toast${isError ? ' error' : ''}`;
  el.innerHTML = `${isError ? Icons.alert : Icons.check}<span>${esc(message)}</span>`;
  stack.appendChild(el);
  setTimeout(() => {
    el.style.opacity = '0';
    el.style.transform = 'translateY(8px)';
    el.style.transition = 'all .2s ease';
    setTimeout(() => el.remove(), 220);
  }, 2600);
}

function applyTheme(theme) {
  document.documentElement.setAttribute('data-theme', theme);
  const btn = document.getElementById('theme-toggle');
  if (btn) {
    btn.innerHTML = theme === 'dark' ? Icons.sun : Icons.moon;
    btn.title = theme === 'dark' ? '切换到浅色' : '切换到深色';
  }
  if (window.ZiluArt) ZiluArt.refresh();
}

const reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)');

async function call(fn, ...args) {
  if (!hasBridge()) {
    toast('当前为静态预览模式');
    return { ok: false };
  }
  const res = await fn(...args);
  if (res && res.state) S = res.state;
  return res;
}

async function refreshState() {
  if (!hasBridge()) return;
  try {
    const previous = S;
    S = await api().get_state();
    const status = document.getElementById('partner-state');
    if (status) status.textContent = S.aiActive ? (S.aiStatus || '已开启') : '';
    if ((previous.curtainOpen !== S.curtainOpen || previous.focusRequired !== S.focusRequired) && currentPage === 'study') renderView();
    if (previous.aiActive !== S.aiActive && ['study', 'home'].includes(currentPage)) renderView();
    if (S.desktopError && S.desktopError !== previous.desktopError) toast(S.desktopError, true);
      if (S.quietWarning && S.quietWarning !== previous.quietWarning) toast(S.quietWarning, true);
    const schedChanged = (S.schedules || []).some((x, i) => x.activeNow !== previous.schedules?.[i]?.activeNow || x.enabled !== previous.schedules?.[i]?.enabled);
    if (currentPage === 'home' && (previous.running !== S.running || previous.armed !== S.armed || (lockMode === 'schedule' && S.armed && schedChanged))) renderView();
    if (previous.theme !== S.theme) applyTheme(S.theme || 'light');
    renderChrome();
    const clock = document.getElementById('live-clock');
    if (clock) clock.textContent = S.durationMinutes ? fmtClock(S.remainingSeconds) : '不限时';
    updateArt();
  } catch (e) {
    console.warn(e);
  }
}

/* ---------- Generative art state ---------- */

function artProgress() {
  if (!S.running || lockMode !== 'countdown' || !S.durationMinutes) return 0;
  const total = Math.max(1, S.durationMinutes * 60);
  return Math.max(0, Math.min(1, 1 - (S.remainingSeconds || 0) / total));
}
function artState() {
  return { running: !!S.running && lockMode === 'countdown', progress: artProgress(), reduced: reducedMotion.matches };
}
function mountArt(host) {
  if (!window.ZiluArt) return;
  const canvas = host.querySelector('#art');
  if (!canvas) { ZiluArt.destroy(); return; }
  ZiluArt.mount(canvas, { ...artState(), centerEl: host.querySelector('#ring') });
}
function updateArt() {
  if (!window.ZiluArt || currentPage !== 'home' || lockMode !== 'countdown') return;
  ZiluArt.update(artState());
}

function activeTabKey() {
  if(currentPage==='study'||currentPage==='manual')return 'study';
  if(currentPage==='schemes')return 'schemes';
  return 'home';
}

function renderChrome() {
  document.body.dataset.page = currentPage;
  document.body.classList.toggle('in-session', Boolean(S.running || S.armed));
  const nav = document.getElementById('nav-list');
  const tab = activeTabKey();
  const stamp = [tab, S.aiActive, S.running, S.armed, S.curtainOpen].join('|');
  if (nav.dataset.stamp !== stamp) {
    nav.dataset.stamp = stamp;
    nav.innerHTML = NAV_ITEMS.map((item) => {
      const active = item.key === tab;
      const live = (item.key === 'home' && (S.running || S.armed)) || (item.key === 'study' && (S.aiActive || S.curtainOpen));
      return `<button aria-label="${item.label}" class="dock-item ${active ? 'active' : ''}" data-nav="${item.key}" ${active ? 'aria-current="page"' : ''}>
        ${Icons[item.icon]}<span>${item.label}</span>${live ? '<i class="nav-dot"></i>' : ''}
      </button>`;
    }).join('');

    nav.querySelectorAll('[data-nav]').forEach((el) => {
      el.addEventListener('click', () => go(el.dataset.nav));
    });
  }

  const pwdBtn = document.getElementById('pwd-quick-btn');
  pwdBtn.classList.toggle('on', !!S.hasPassword);
  pwdBtn.title = S.hasPassword ? '密码保护已开启，点击修改' : '设置密码保护';
  pwdBtn.setAttribute('aria-label', pwdBtn.title);
}

function go(page) {
  if (page === 'schedule') { lockMode = 'schedule'; page = 'home'; }
  if (page === 'plans' || page === 'profiles') page = 'schemes';
  currentPage = page;
  if (page !== 'home' && window.ZiluArt) ZiluArt.destroy();
  renderChrome();
  renderView();
  const host = document.getElementById('view-container');
  if (host) host.scrollTop = 0;
}

function renderView() {
  const host = document.getElementById('view-container');
  host.classList.remove('view-in');
  void host.offsetHeight;
  if (currentPage !== 'home' && window.ZiluArt) ZiluArt.destroy();
  const views = {
    home: renderLockHub,
    schemes: renderSchemes,
    study: renderStudy,
    manual: renderManual,
  };
  (views[currentPage] || renderLockHub)(host);
  host.classList.add('view-in');
}

// ============================================================================
// 1. LOCK HUB VIEW (倒计时 | 定时时段 并列切换)
// ============================================================================

const accessText = (name) => (!name || name === '只计时' ? '不限制' : name);
let paperIndex = 0;

function switchLockMode(mode) {
  if (lockMode === mode) return;
  lockMode = mode;
  renderChrome();
  renderView();
  const host = document.getElementById('view-container');
  if (host) host.scrollTop = 0;
}

function segControl(timed) {
  return `<div class="home-top">
    <div class="seg" role="tablist" aria-label="专注方式">
      <span class="seg-thumb" style="transform:translateX(${timed ? '100%' : '0%'})"></span>
      <button class="seg-btn ${timed ? '' : 'active'}" role="tab" aria-selected="${!timed}" data-lock-mode="countdown">${Icons.hourglass}<span>倒计时</span></button>
      <button class="seg-btn ${timed ? 'active' : ''}" role="tab" aria-selected="${timed}" data-lock-mode="schedule">${Icons.calendar}<span>定时计划</span></button>
    </div>
  </div>`;
}

function bindSeg(host) {
  host.querySelectorAll('[data-lock-mode]').forEach((b) => {
    b.addEventListener('click', () => switchLockMode(b.dataset.lockMode));
  });
}

/* ---------- 专注 · immersive home ---------- */

function focusTools() {
  return `<div class="hero-links">
    <button class="text-link" id="manage-pins">${Icons.bookmark}<span>常用标签</span></button>
    <span class="dot-sep" aria-hidden="true"></span>
    <button class="text-link ${S.aiActive ? 'on' : ''}" id="ai-direct" aria-pressed="${!!S.aiActive}" title="${S.aiActive ? '关闭' : '开启'} AI 防分心">
      ${Icons.sparkles}<span>AI 防分心</span>${S.aiActive ? '<i class="nav-dot"></i>' : ''}
    </button>
  </div>`;
}

function countdownPicker(rows, current) {
  if (S.running) return `<span class="ring-name"><i class="live-dot"></i><span>${esc(current.name)}</span></span>`;
  return `<div class="countdown-picker">
    <button class="ring-name" id="scheme-name" aria-controls="countdown-list" aria-expanded="false" title="切换或添加倒计时" aria-keyshortcuts="ArrowLeft ArrowRight">
      <span>${esc(current.name)}</span>${Icons.chevronDown}
    </button>
    <div id="countdown-list" class="countdown-list" role="group" aria-label="倒计时方案" hidden>
      <div class="countdown-choices">
        ${rows.map(v => `<button data-choice="${v.index}" aria-pressed="${v.index === current.index}">
          <span>${esc(v.name)}</span><small>${v.minutes ? esc(v.minutes) + ' 分钟' : '不限时'}</small>
          ${v.index === current.index ? Icons.check : ''}
        </button>`).join('')}
      </div>
      <button id="add-entry">${Icons.plus}<span>添加倒计时</span></button>
    </div>
  </div>`;
}

function bindCountdownPicker(host, edit, step) {
  const picker = host.querySelector('.countdown-picker');
  if (!picker) return;
  const trigger = picker.querySelector('#scheme-name');
  const list = picker.querySelector('#countdown-list');
  const selected = list.querySelector('[aria-pressed="true"]');
  const show = (open) => {
    list.hidden = !open;
    trigger.setAttribute('aria-expanded', String(open));
    if (open) {
      const available = host.getBoundingClientRect().bottom - list.getBoundingClientRect().top - 84;
      list.style.maxHeight = Math.min(300, Math.max(125, available)) + 'px';
      selected?.scrollIntoView({block:'nearest'});
    }
  };
  trigger.onclick = () => show(list.hidden);
  list.querySelectorAll('[data-choice]').forEach(b => b.onclick = () => {
    paperIndex = Number(b.dataset.choice);
    renderView();
    host.querySelector('#scheme-name')?.focus({preventScroll:true});
  });
  list.querySelector('#add-entry').onclick = () => { show(false); edit(null); };
  picker.onkeydown = e => {
    if (e.key === 'Escape') { show(false); trigger.focus(); }
    if (e.key === 'ArrowLeft' || e.key === 'ArrowRight') {
      e.preventDefault();
      step(e.key === 'ArrowLeft' ? -1 : 1);
      host.querySelector('#scheme-name')?.focus({preventScroll:true});
    }
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      e.preventDefault();
      const buttons = [...list.querySelectorAll('button')];
      if (list.hidden || e.target === trigger) {
        show(true);
        (selected || buttons[0]).focus();
      } else {
        buttons[(buttons.indexOf(e.target) + (e.key === 'ArrowDown' ? 1 : -1) + buttons.length) % buttons.length].focus();
      }
    }
  };
  picker.onfocusout = e => { if (!picker.contains(e.relatedTarget)) show(false); };
}

function renderLockHub(host) {
  const timed = lockMode === 'schedule';
  document.body.classList.toggle('mode-timed', timed);
  if (timed) {
    if (window.ZiluArt) ZiluArt.destroy();
    host.innerHTML = scheduleHtml();
    bindScheduleView(host);
    return;
  }
  const rows = S.countdowns || [];
  const current = rows.find((v) => v.index === (S.running ? S.activeIndex : paperIndex)) || rows[0];
  const timeText = S.running
    ? (S.durationMinutes ? fmtClock(S.remainingSeconds) : '不限时')
    : (current ? (current.minutes ? String(current.minutes).padStart(2, '0') + ':00' : '不限时') : '');

  host.innerHTML = `<div class="home">
    <canvas class="art" id="art" aria-hidden="true"></canvas>
    ${segControl(false)}
    ${current ? `<section class="hero ${S.running ? 'is-running' : ''}">
      <div class="ring" id="ring">
        <div class="ring-top">
          ${countdownPicker(rows, current)}
        </div>
        <button class="hero-time tabular ${current.minutes >= 1000 ? 'long' : ''} ${!current.minutes ? 'forever' : ''}" data-entry="${current.index}" ${S.running ? 'id="live-clock"' : ''} title="编辑时长和方案">${timeText}</button>
        <button class="ring-meta" data-entry="${current.index}" title="编辑访问与免打扰方案">
          ${Icons.edit}<span>${S.running ? esc(S.endLabel || '专注进行中') : `${esc(accessText(current.method))} · ${esc(current.quiet || '免打扰关闭')}`}</span>
        </button>
      </div>
      <button class="cta ${S.running ? 'is-stop' : ''}" data-run="${current.index}">${S.running ? Icons.stop : Icons.play}<span>${S.running ? '结束专注' : '开始专注'}</span></button>
      ${focusTools()}
    </section>` : `<section class="hero empty">
      <div class="ring"><div class="ring-empty">还没有倒计时</div></div>
      <button class="cta" id="add-entry-empty">${Icons.plus}<span>添加倒计时</span></button>
    </section>`}
  </div>`;

  bindSeg(host);
  const edit = (v) => {
    if (S.running) return toast('请先结束专注', true);
    showCountdown(v);
  };
  host.querySelectorAll('[data-entry]').forEach((b) => {
    b.onclick = () => edit(rows.find((v) => v.index === +b.dataset.entry));
  });
  host.querySelectorAll('[data-run]').forEach((b) => {
    b.onclick = () => handleToggleFocus(+b.dataset.run);
  });
  const step = (d) => {
    if (rows.length < 2) return;
    const i = Math.max(0, rows.findIndex((v) => v.index === current.index));
    paperIndex = rows[(i + d + rows.length) % rows.length].index;
    renderView();
  };
  bindCountdownPicker(host, edit, step);
  const manage = host.querySelector('#manage-pins');
  if (manage) manage.onclick = managePins;
  const addEmpty = host.querySelector('#add-entry-empty');
  if (addEmpty) addEmpty.onclick = () => edit(null);
  const ai = host.querySelector('#ai-direct');
  if (ai) ai.onclick = togglePartner;
  mountArt(host);
}

/* ---------- 定时计划 · timeline ---------- */

function scheduleHtml() {
  const rows = [...(S.schedules || [])].sort((a, b) => String(a.start).localeCompare(String(b.start)));
  const armed = !!S.armed;
  const tip = armed
    ? (S.nextScheduleTip || '到点自动进入专注')
    : (S.pendingSchedules ? `${S.pendingSchedules} 个时段待补全重复日` : '按每周重复的时段自动进入专注');
  const slots = rows.map((v) => {
    const now = armed && v.activeNow;
    const days = v.days.length ? (v.daysLabel || v.days.map((i) => '周' + WEEKDAYS[i]).join(' ')) : '待补重复日';
    const next = v.end < v.start;
    const access = v.effectiveMethod || v.method;
    const bits = [days];
    if (access && access !== '只计时' && access !== '跟随计划') bits.push(access);
    if (v.quiet) bits.push(v.quiet);
    return `<li class="slot ${now ? 'now' : ''} ${v.enabled ? '' : 'muted'}">
      <div class="slot-time tabular">
        <span class="t">${esc(v.start)}</span><span class="bar"></span><span class="t">${esc(v.end)}</span>
        <span class="next ${next ? '' : 'blank'}">次日</span>
      </div>
      <div class="slot-rail"><span class="node"></span></div>
      <button class="slot-body" data-entry="${v.index}" title="编辑时段">
        <span class="slot-name">${esc(v.name)}${now ? '<em>进行中</em>' : ''}</span>
        <span class="slot-meta">${esc(bits.join(' · '))}</span>
      </button>
      <button class="switch" role="switch" aria-label="启用 ${esc(v.name)}" aria-checked="${!!v.enabled}" data-toggle="${v.index}"></button>
    </li>`;
  }).join('');
  return `<div class="home timed-view">
    ${segControl(true)}
    <section class="agenda">
      <header class="agenda-head">
        <div class="agenda-title">
          <h1>今天的计划</h1>
          <p>${esc(tip)}</p>
        </div>
        <button class="icon-round" id="add-entry" aria-label="添加时段" title="添加时段">${Icons.plus}</button>
      </header>
      ${rows.length ? `<ol class="timeline">${slots}</ol>` : `<div class="empty"><span>还没有定时时段</span><button class="text-link" data-add-empty>添加第一个时段</button></div>`}
      <footer class="agenda-foot">
        <button class="cta ${armed ? 'is-stop' : ''}" id="arm-plan-btn">${armed ? Icons.stop : Icons.play}<span>${armed ? '停止计划' : '开始计划'}</span></button>
        ${focusTools()}
      </footer>
    </section>
  </div>`;
}

function bindScheduleView(host) {
  bindSeg(host);
  const rows = S.schedules || [];
  const add = () => {
    if (S.armed) return toast('请先停止计划', true);
    showScheduleModal(null);
  };
  const edit = (v) => {
    if (S.armed) return toast('请先停止计划', true);
    showScheduleModal(v);
  };
  host.querySelector('#add-entry').onclick = add;
  const addEmpty = host.querySelector('[data-add-empty]');
  if (addEmpty) addEmpty.onclick = add;
  host.querySelectorAll('[data-entry]').forEach((b) => {
    b.onclick = () => edit(rows.find((v) => v.index === +b.dataset.entry));
  });
  host.querySelector('#arm-plan-btn').onclick = handleTogglePlan;
  host.querySelectorAll('[data-toggle]').forEach((b) => {
    b.onclick = async () => {
      const v = rows.find((r) => r.index === +b.dataset.toggle);
      if (!v) return;
      if (!v.days.length) return showScheduleModal(v);
      if (!hasBridge()) return;
      const res = await call(api().toggle_schedule, v.index);
      if (!res.ok) toast(res.error, true);
      renderView();
    };
  });
  host.querySelector('#manage-pins').onclick = managePins;
  host.querySelector('#ai-direct').onclick = togglePartner;
}

/* ---------- 方案管理 ---------- */

function renderSchemes(host) {
  const block = (field) => {
    const quiet = field === 'quiet';
    const rows = quiet ? S.quietProfiles : S.profiles;
    const title = quiet ? '免打扰方案' : '访问方案';
    const sub = quiet ? '静音应用、收起弹窗与网站提醒' : '白名单或屏蔽名单限制';
    const rowsHtml = rows.map((v, i) => {
      const meta = quiet
        ? [(v.mute || []).length ? `静音 ${(v.mute || []).length} 项` : '', (v.pop || []).length ? `弹窗 ${(v.pop || []).length} 项` : '', v.siteMode === 'allow' ? '网页白名单' : v.siteMode === 'deny' ? '网页黑名单' : ''].filter(Boolean).join(' · ') || '未选择任何应用'
        : `${v.kind} · ${(v.items || []).length} 项`;
      const glyph = quiet ? Icons.bellOff : (v.kind === '白名单' ? Icons.check : Icons.shield);
      return `<div class="policy">
        <button class="policy-main" data-policy-edit="${field}" data-i="${i}">
          <span class="policy-glyph">${glyph}</span>
          <span class="policy-text"><strong>${esc(v.name)}</strong><small>${esc(meta)}</small></span>
          <span class="policy-chev">${Icons.chevronRight}</span>
        </button>
        <button class="policy-del" aria-label="删除${esc(v.name)}" data-remove="${field}" data-i="${i}">${Icons.trash}</button>
      </div>`;
    }).join('');
    return `<section class="group">
      <div class="group-head">
        <div><h2>${title}</h2><p>${sub}</p></div>
        <button class="text-btn" data-new="${field}">${Icons.plus}<span>新建</span></button>
      </div>
      ${rows.length ? `<div class="rows">${rowsHtml}</div>` : `<div class="rows"><div class="empty-row">还没有${title}，点右上角「新建」创建</div></div>`}
    </section>`;
  };
  host.innerHTML = `<div class="page">
    <header class="page-head"><h1>方案管理</h1><p>访问限制与免打扰各自独立，按需组合到倒计时和定时时段</p></header>
    ${block('method')}${block('quiet')}
  </div>`;
  host.querySelectorAll('[data-new]').forEach((b) => {
    b.onclick = () => openPolicy(b.dataset.new, null);
  });
  host.querySelectorAll('[data-policy-edit]').forEach((b) => {
    b.onclick = () => openPolicy(b.dataset.policyEdit, (b.dataset.policyEdit === 'method' ? S.profiles : S.quietProfiles)[+b.dataset.i]);
  });
  host.querySelectorAll('[data-remove]').forEach((b) => {
    b.onclick = () => {
      const quiet = b.dataset.remove === 'quiet';
      const v = (quiet ? S.quietProfiles : S.profiles)[+b.dataset.i];
      if (!v) return;
      confirmModal(`删除「${v.name}」？`, '删除后不可恢复。若已有倒计时或定时时段正在使用它，需要先换用其他方案。', async () => {
        if (!hasBridge()) { toast('当前为静态预览模式'); return; }
        const res = await call(api().delete_profile, v.name, quiet);
        if (!res.ok) toast(res.error, true);
        renderView();
      });
    };
  });
}

function openPolicy(field,v){
  return field==='method'?showProfileModal(v):showQuiet(v)
}

function pairFields(){
  return ['method','quiet'].map(key=>`<div class="field">
    <div class="pair-label"><label>${key==='method'?'访问方案':'免打扰方案'}</label><div class="pair-actions"><button class="inline-link" data-modify="${key}">编辑</button><button class="switch" role="switch" aria-label="${key==='method'?'访问方案':'免打扰方案'}" data-switch="${key}"></button></div></div>
    <div class="scheme-pills" id="${key==='method'?'sc-method':'sc-quiet'}"></div></div>`).join('')
}

function bindPair(card,v){
  const pair={method:v?.method||'只计时',quiet:v?.quiet||''};
  const remembered={...pair};
  function paint(){
    for(const key of ['method','quiet']){
      const q=key==='quiet',none=q?'':'只计时',values=q?S.quietProfiles:S.profiles;
      const row=card.querySelector(q?'#sc-quiet':'#sc-method');
      if(!values.some(p=>p.name===pair[key]))pair[key]=none;
      row.innerHTML=values.map(p=>p.name).map(n=>`<button class="pill pill-sm ${n===pair[key]?'active':''}" aria-pressed="${n===pair[key]}" data-${key}="${esc(n)}">${esc(n===none?(q?'不启用':'不限制'):n)}</button>`).join('')+`<button class="pill pill-sm add-pair" aria-label="新建方案">＋</button>`;
      row.querySelectorAll('[data-'+key+']').forEach(b=>b.onclick=()=>{pair[key]=b.dataset[key];paint()});
      const button=card.querySelector('[data-modify="'+key+'"]');
      const choice=values.find(p=>p.name===pair[key]);
      button.hidden=!choice;
      if(choice)remembered[key]=choice.name;
      const sw=card.querySelector('[data-switch="'+key+'"]');
      sw.setAttribute('aria-checked',String(!!choice));
      row.classList.toggle('off',!choice);
      sw.onclick=()=>{
        if(!choice&&!values.length)return nested(key,null);
        pair[key]=choice?none:values.find(p=>p.name===remembered[key])?.name||values[0].name;
        paint()
      };
      button.onclick=()=>nested(key,choice);
      row.querySelector('.add-pair').onclick=()=>nested(key,null);
    }
  }
  async function nested(key,choice){
    const backdrop=card.parentNode,prev=backdrop.onclick;
    const sub=document.createElement('div');
    sub.className='modal-card';sub.id='modal-card';
    card.removeAttribute('id');card.hidden=true;backdrop.append(sub);
    const done=name=>{
      sub.remove();card.id='modal-card';card.hidden=false;backdrop.onclick=prev;
      if(name)pair[key]=name;
      paint();
    };
    try{await (key==='method'?showProfileModal(choice,done):showQuiet(choice,done))}
    catch(e){done();toast('无法打开方案，请重试',true)}
  }
  paint();return pair;
}

async function togglePartner(){
  if(hasBridge()){
    const r=await call(api().toggle_ai_watch);
    if(!r.ok)return toast(r.error,true)
  }else S.aiActive=!S.aiActive;
  renderChrome();renderView()
}

function guardPanel() {
  const g = { emergency_seconds: 8, read_minutes: 3, ask_count: 3, ask_gap: 10, ...S.guards };
  const adjust = (key, label, unit, max) => `<div class="guard-value"><span>${label}</span>
    <div class="stepper"><button type="button" data-adjust="-1" aria-label="减少${label}">−</button>
    <input type="number" aria-label="${label}" min="1" max="${max}" data-limit="${key}" value="${g[key]}">
    <span class="unit">${unit}</span><button type="button" data-adjust="1" aria-label="增加${label}">＋</button></div></div>`;
  const row = (key, label, fields) => `<section class="guard-row">
    <div class="guard-line">
      <div class="guard-text"><strong>${label}</strong></div>
      <button class="switch" role="switch" aria-label="${label}" aria-checked="${!!g[key]}" data-guard="${key}"></button>
    </div>
    <div class="guard-fields" ${g[key] ? '' : 'hidden'}>${fields}</div>
  </section>`;
  return `<div class="guard-panel">
    ${row('avoid_wait', '等待时切回学习', adjust('emergency_seconds', '紧急查看间隔', '秒', 60))}
    ${row('read_limit', '阅读限时', adjust('read_minutes', '每次阅读', '分钟', 120))}
    ${row('ask_limit', '连续追问提醒', adjust('ask_count', '提醒次数', '次', 99) + adjust('ask_gap', '重计间隔', '分钟', 120))}
  </div>`;
}
function bindGuards(host){
 const panel=host.querySelector('.guard-panel')
 let queue=Promise.resolve()
 function persist(key,value){
   queue=queue.then(()=>saveValue(key,value))
   return queue
 }
 async function saveValue(key,value){
   if(!hasBridge()){S.guards={...S.guards,[key]:value};return true}
   try{
    const r=await call(api().set_guard,key,value)
    if(r.ok)return true
    toast(r.error,true)
   }catch{toast('未能保存，请重试',true)}
   return false
 }
 panel.querySelectorAll('[data-guard]').forEach(btn=>btn.onclick=async()=>{
   const on=btn.getAttribute('aria-checked')!=='true'
   btn.disabled=true
   if(await persist(btn.dataset.guard,on)){
     btn.setAttribute('aria-checked',String(on))
     btn.closest('section').querySelector('.guard-fields').hidden=!on
     const n=panel.querySelectorAll('[data-guard][aria-checked="true"]').length
     const value=panel.closest('details').querySelector('.desk-value')
     value.title=value.textContent=n?`已开 ${n} 项`:'未开启'
   }
   btn.disabled=false
 })
 panel.querySelectorAll('[data-limit]').forEach(input=>{
   let saved=Number(input.value)
   async function set(v){
     if(!Number.isInteger(v)||v<1||v>Number(input.max)){
        toast('请输入 1 到 '+input.max+' 之间的整数',true)
        input.value=saved;return
     }
     input.value=v
     if(await persist(input.dataset.limit,v))saved=v
     input.value=saved
   }
   input.onchange=()=>set(input.valueAsNumber)
   input.onkeydown=e=>{if(e.key==='Enter')input.blur()}
   input.parentElement.querySelectorAll('[data-adjust]').forEach(btn=>{
     btn.onclick=()=>set(Math.min(Number(input.max),Math.max(1,Number(input.value)+Number(btn.dataset.adjust))))
   })
 })
}

let studyPanel = '';

function studySection(key, icon, title, value, body) {
  return `<details class="desk-section ${key}" data-panel="${key}" ${studyPanel === key ? 'open' : ''}>
    <summary>
      ${Icons[icon]}<span>${title}</span><span class="desk-value" title="${esc(value)}">${esc(value)}</span>${Icons.chevronDown}
    </summary>
    <div class="desk-body">${body}</div>
  </details>`;
}

function pillTargetHtml(t) {
  return `<button class="pill ${t.enabled ? 'active' : ''}" data-ai-id="${esc(t.id)}" aria-pressed="${!!t.enabled}">
    <span>${esc(t.name)}</span>${t.custom ? `<span class="pill-x" data-del-ai="${esc(t.id)}" title="移除">×</span>` : ''}
  </button>`;
}

function renderStudy(host) {
  const targets = Array.isArray(S.aiTargets) ? S.aiTargets : [];
  const desktopTargets = targets.filter((t) => t.kind !== '网页');
  const webTargets = targets.filter((t) => t.kind === '网页');
  const selectedTools = targets.filter(t => t.enabled).map(t => t.name);
  const ruleCount = ['avoid_wait','read_limit','ask_limit'].filter(k => S.guards?.[k]).length;
  const summary = (items, empty) => items.length > 2 ? `${items.slice(0,2).join('、')} 等 ${items.length} 个` : items.join('、') || empty;
  const tools = `
        <div class="pill-label">桌面应用</div>
        <div class="scheme-pills">
          ${desktopTargets.map(pillTargetHtml).join('')}
          <button class="pill pill-add" data-add-ai="桌面" title="添加桌面 AI" aria-label="添加桌面 AI">${Icons.plus}</button>
        </div>
        <div class="pill-label">网页版</div>
        <div class="scheme-pills">
          ${webTargets.map(pillTargetHtml).join('')}
          <button class="pill pill-add" data-add-ai="网页" title="添加网页 AI" aria-label="添加网页 AI">${Icons.plus}</button>
        </div>

  `;
  const reminders = `
            <div class="row-interactive">
              <div class="guard-text"><strong>无输出提醒</strong></div>
              <div class="stepper">
                <button id="ai-dec" aria-label="减少提醒分钟">−</button>
                <span class="val tabular">${S.aiLimitMinutes} 分钟</span>
                <button id="ai-inc" aria-label="增加提醒分钟">＋</button>
              </div>
            </div>
            ${[['ai_return', '提问后切回学习窗口', S.aiReturn], ['ai_notify', '回复完成时亮绿点', S.aiNotify]].map(([key, title, val]) => `<div class="row-interactive">
              <div class="guard-text"><strong>${title}</strong></div>
              <button class="switch" role="switch" aria-label="${title}" aria-checked="${val !== false}" data-option="${key}"></button>
            </div>`).join('')}
  `;

  host.innerHTML = `<div class="page study-page">
    <header class="page-head with-action">
      <h1>专注桌面</h1>
      <button class="btn btn-sm ${S.curtainOpen ? 'btn-line' : 'btn-primary'}" id="manual-link-btn">${Icons.monitor}<span>${S.focusRequired ? '结束专注' : S.curtainOpen ? '退出专注桌面' : '进入专注桌面'}</span></button>
    </header>
    <button id="desk-pins" class="desk-link">${Icons.bookmark}<span>常用标签</span>${Icons.chevronRight}</button>
    <section class="desk-ai">
      <header class="ai-head">
        <h2>AI 防分心</h2>
        <span class="state-text" id="partner-state" role="status">${S.aiActive ? esc(S.aiStatus || '已开启') : ''}</span>
        <button id="toggle-ai-btn" class="switch" role="switch" aria-label="AI 防分心" aria-checked="${!!S.aiActive}"></button>
      </header>
      ${studySection('targets', 'sparkles', 'AI 工具', summary(selectedTools, '未选择'), tools)}
      ${studySection('rules', 'shield', '防分心规则', ruleCount ? `已开 ${ruleCount} 项` : '未开启', guardPanel())}
      ${studySection('advanced', 'sliders', '自动切回与提醒', `无输出 ${S.aiLimitMinutes} 分钟`, reminders)}
    </section>
  </div>`;

  host.querySelector('#desk-pins').onclick = managePins;
  host.querySelector('#manual-link-btn').onclick = openCurtain;
  const sections = host.querySelectorAll('[data-panel]');
  sections.forEach(section => {
    section.ontoggle = () => {
      if (!section.isConnected) return;
      if (section.open) {
        const changed = studyPanel !== section.dataset.panel;
        studyPanel = section.dataset.panel;
        sections.forEach(other => { if (other !== section) other.open = false; });
        if (changed) {
          const box = section.getBoundingClientRect();
          const viewport = host.getBoundingClientRect();
          const bottom = viewport.bottom - 14;
          if (box.bottom > bottom || box.top < viewport.top)
            host.scrollTop += Math.min(box.top - viewport.top - 8, box.bottom - bottom);
        }
      } else if (studyPanel === section.dataset.panel) studyPanel = '';
    };
  });

  bindGuards(host);
  host.querySelectorAll('[data-ai-id]').forEach((b) => {
    b.addEventListener('click', async (e) => {
      if (e.target.closest('[data-del-ai]')) return;
      const id = b.dataset.aiId;
      if (hasBridge()) await call(api().toggle_ai_target, id);
      else {
        const t = S.aiTargets.find((x) => x.id === id);
        if (t) t.enabled = !t.enabled;
      }
      renderStudy(host);
    });
  });
  host.querySelectorAll('[data-del-ai]').forEach((x) => {
    x.addEventListener('click', async (e) => {
      e.stopPropagation();
      const id = x.dataset.delAi;
      if (hasBridge()) await call(api().remove_ai_target, id);
      else S.aiTargets = S.aiTargets.filter((t) => t.id !== id);
      renderStudy(host);
    });
  });
  host.querySelectorAll('[data-add-ai]').forEach((b) => {
    b.addEventListener('click', () => showAddAiTargetModal(b.dataset.addAi, host));
  });
  host.querySelector('#ai-dec').addEventListener('click', async () => {
    const v = Math.max(1, S.aiLimitMinutes - 1);
    if (hasBridge()) await call(api().set_ai_limit, v); else S.aiLimitMinutes = v;
    renderStudy(host);
  });
  host.querySelector('#ai-inc').addEventListener('click', async () => {
    const v = Math.min(60, S.aiLimitMinutes + 1);
    if (hasBridge()) await call(api().set_ai_limit, v); else S.aiLimitMinutes = v;
    renderStudy(host);
  });
  host.querySelector('#toggle-ai-btn').onclick = togglePartner;
  host.querySelectorAll('[data-option]').forEach((b) => b.onclick = async () => {
    const val = b.getAttribute('aria-checked') !== 'true';
    if (hasBridge()) await call(api().set_ai_option, b.dataset.option, val);
    else S[b.dataset.option === 'ai_return' ? 'aiReturn' : 'aiNotify'] = val;
    renderStudy(host);
  });
}

function showAddAiTargetModal(defaultKind, host) {
  openModal(`
    <div class="modal-head"><div class="modal-title">添加 AI 监测对象</div><button class="btn btn-ghost btn-sm" data-close>${Icons.close}</button></div>
    <div class="form-row">
      <div class="field">
        <label>名称</label>
        <input class="input" id="at-name" placeholder="例如：Claude / Kimi" maxlength="20">
      </div>
      <div class="field">
        <label>类型</label>
        <select class="select" id="at-kind">
          <option value="桌面" ${defaultKind === '桌面' ? 'selected' : ''}>桌面应用</option>
          <option value="网页" ${defaultKind === '网页' ? 'selected' : ''}>网页版</option>
        </select>
      </div>
    </div>
    <div class="modal-actions">
      <button class="btn" data-close>取消</button>
      <button class="btn btn-primary" id="at-save">添加</button>
    </div>
  `, (card, close) => {
    const inp = card.querySelector('#at-name');
    setTimeout(() => inp.focus(), 40);
    const submit = async () => {
      const name = inp.value.trim();
      const kind = card.querySelector('#at-kind').value;
      if (hasBridge()) {
        const res = await call(api().add_ai_target, name, kind);
        if (res.ok) { toast(res.message); close(); renderStudy(host); }
        else toast(res.error, true);
      } else {
        if (!name) return toast('请输入 AI 名称', true);
        S.aiTargets.push({ id: 'c-' + Date.now(), name, kind, enabled: true, custom: true });
        close(); renderStudy(host);
      }
    };
    card.querySelector('#at-save').addEventListener('click', submit);
    inp.addEventListener('keydown', (e) => { if (e.key === 'Enter') submit(); });
  });
}

function renderManual(host) {
  const keys = [
    ['Ctrl + Alt + 1', '在学习窗口按下，记住当前主窗口'],
    ['Ctrl + Alt + 2', '发完提问后按下，切回学习并开始计时'],
    ['Ctrl + Alt + 3', '查看最早到期的 AI 提问窗口'],
  ];
  host.innerHTML = `<div class="page">
    <header class="page-head with-action">
      <div><h1>手动快捷键</h1><p>适用于无法自动识别的 AI 工具</p></div>
      <button class="btn btn-ghost btn-sm" id="manual-back">${Icons.chevronLeft}<span>返回专注桌面</span></button>
    </header>
    <section class="group"><div class="rows">
      ${keys.map(([k, desc]) => `<div class="row plain"><span class="kbd-chip">${k}</span><span class="row-desc">${desc}</span></div>`).join('')}
    </div></section>
  </div>`;
  host.querySelector('#manual-back').onclick = () => go('study');
}

// ============================================================================
// 3. PLANS HUB & SUBPAGES
// ============================================================================

function openModal(html, bind, done) {
  const backdrop = document.getElementById('modal-backdrop');
  const card = document.getElementById('modal-card');
  card.innerHTML = html;
  card.scrollTop=0;
  backdrop.classList.remove('hidden');
  const close = value => done ? done(typeof value==='string'?value:null) : backdrop.classList.add('hidden');
  backdrop.onclick = (e) => { if (e.target === backdrop) close(); };
  card.querySelectorAll('[data-close]').forEach((b) => b.addEventListener('click', close));
  if (bind) bind(card, close);
}

function confirmModal(title, desc, onConfirm) {
  openModal(`
    <div class="modal-head"><div class="modal-title">${esc(title)}</div><button class="btn btn-ghost btn-sm" data-close>${Icons.close}</button></div>
    ${desc ? `<p style="font-size:13.5px;color:var(--ink-secondary);line-height:1.6;">${esc(desc)}</p>` : ''}
    <div class="modal-actions">
      <button class="btn" data-close>取消</button>
      <button class="btn btn-danger" id="cf-ok">确认</button>
    </div>
  `, (card, close) => {
    card.querySelector('#cf-ok').addEventListener('click', async () => {
      close();
      await onConfirm();
    });
  });
}

function askPasswordModal(title, onSubmit) {
  openModal(`
    <div class="modal-head"><div class="modal-title">${esc(title)}</div><button class="btn btn-ghost btn-sm" data-close>${Icons.close}</button></div>
    <div class="field"><label>请输入密码</label><input type="password" class="input" id="ask-pwd-in" autofocus></div>
    <div class="modal-actions">
      <button class="btn" data-close>取消</button>
      <button class="btn btn-primary" id="ask-pwd-ok">验证</button>
    </div>
  `, (card, close) => {
    const inp = card.querySelector('#ask-pwd-in');
    setTimeout(() => inp.focus(), 40);
    const submit = async () => { close(); await onSubmit(inp.value); };
    card.querySelector('#ask-pwd-ok').addEventListener('click', submit);
    inp.addEventListener('keydown', (e) => { if (e.key === 'Enter') submit(); });
  });
}

let focusPending = false;
async function handleToggleFocus(index) {
  if (focusPending) return;
  const stopping = !!S.running;
  const prompt = stopping ? '验证以结束专注' : '验证以开始专注';
  const exec = async (pwd = null) => {
    if (focusPending || stopping !== !!S.running) return;
    if (!hasBridge()) {
      S.running = !stopping;
      S.activeIndex = S.running ? index : null;
      S.durationMinutes = S.countdowns.find(c => c.index === index)?.minutes ?? 45;
      S.remainingSeconds = S.durationMinutes * 60;
      renderChrome(); renderView();
      toast(S.running ? '已开始专注（预览）' : '已结束专注');
      return;
    }
    focusPending = true;
    const button = document.querySelector('[data-run]');
    if (button) button.disabled = true;
    try {
      const res = stopping ? await call(api().stop_countdown, pwd) : await call(api().start_countdown, index, pwd);
      if (res.needPwd) return askPasswordModal(prompt, exec);
      if (res.ok) { toast(res.message); renderChrome(); renderView(); }
      else if (res.error) toast(res.error, true);
    } catch {
      toast('请检查倒计时状态', true);
      await refreshState();
    } finally {
      focusPending = false;
      if (button) button.disabled = false;
    }
  };
  if (S.hasPassword) askPasswordModal(prompt, exec);
  else await exec(null);
}

async function handleTogglePlan() {
  const wasArmed = !!S.armed;
  const exec = async (pwd = null) => {
    if (!hasBridge()) { S.armed = !S.armed; renderChrome(); renderView(); return; }
    const res = await call(api().toggle_plan, pwd, wasArmed);
    if (res.needPwd) return askPasswordModal(S.armed ? '验证以停止计划' : '验证以启用计划', exec);
    if (res.ok) { toast(res.message); renderChrome(); renderView(); }
    else if (res.error) toast(res.error, true);
  };
  if (S.hasPassword) askPasswordModal(S.armed ? '验证以停止计划' : '验证以启用计划', exec);
  else exec(null);
}

function showCountdown(v){
  openModal(`<div class="modal-head"><div class="modal-title">${v?'编辑':'添加'}倒计时</div><button class="btn btn-ghost btn-sm" data-close>${Icons.close}</button></div>
    <div class="field"><label>名称</label><input class="input" id="cd-name" maxlength="16" value="${esc(v?.name||'')}" placeholder="例如：看课跟练"></div>
    <div class="field"><label>专注时长</label><div class="time-wheels" id="duration"></div>
    <div id="duration-pills" class="scheme-pills">${[15,25,45,60,90,0].map(m=>`<button class="pill pill-sm" data-mins="${m}">${m?m+' 分钟':'不限时'}</button>`).join('')}</div></div>
    ${pairFields()}
    <div class="modal-actions">${v?`<button class="btn btn-ghost" id="cd-delete" style="margin-right:auto;color:var(--danger)">${Icons.trash} 删除</button>`:''}
    <button class="btn" data-close>取消</button><button class="btn btn-primary" id="cd-save">保存</button></div>`,(card,close)=>{
      const pair=bindPair(card,v);
      const pad=n=>String(n).padStart(2,'0');
      const box=card.querySelector('#duration');
      const buttons=card.querySelectorAll('[data-mins]');
      let minutes=v?.minutes??25;
      function preview(){
        minutes=Number(hour())*60+Number(min());
        buttons.forEach(b=>b.classList.toggle('active',+b.dataset.mins===minutes));
        card.querySelector('#cd-save').disabled=minutes>1440;
        hint.textContent=minutes>1440?'最长 24 小时':minutes?'':'不限时，需手动结束';
      }
      let hour,min;
      const hint=document.createElement('small');box.after(hint);
      function draw(){
        box.replaceChildren();
        hour=wheel(box,'小时',25,Math.floor(minutes/60));box.append('小时');
        min=wheel(box,'分钟',60,minutes%60);box.append('分钟');
        preview()
      }
      buttons.forEach(b=>b.onclick=()=>{minutes=+b.dataset.mins;draw()});draw();
      async function finish(res){
        if(!res.ok)return toast(res.error,true);
        close();renderView()
      }
      if(v)card.querySelector('#cd-delete').onclick=async()=>{
        if(hasBridge())finish(await call(api().delete_countdown,v.index));
      };
      card.querySelector('#cd-save').onclick=async()=>{
        const data={index:v?.index??null,minutes,name:card.querySelector('#cd-name').value,...pair};
        if(hasBridge()){
          const res=await call(api().save_countdown,data)
          if(res.ok)paperIndex=v?.index??S.countdowns.length-1
          finish(res)
        }
      };
    function wheel(parent,name,count,value){
      const el=document.createElement('div');
      el.className='wheel tabular';el.tabIndex=0;
      el.setAttribute('role','spinbutton');
      el.setAttribute('aria-label',name);
      el.setAttribute('aria-valuemin','0');
      el.setAttribute('aria-valuemax',count-1);
      el.innerHTML='<span></span><b></b><span></span>';
      parent.append(el);
      const wrap=n=>(n%count+count)%count;
      function paint(){
        [...el.children].forEach((v,i)=>v.textContent=pad(wrap(value+i-1)));
        el.setAttribute('aria-valuenow',value);
      }
      function change(delta){value=wrap(value+delta);paint();preview()}
      paint();
      let travel=0, last=0, startY=null, moved=false;
      el.addEventListener('wheel',e=>{
        e.preventDefault();
        el.focus({preventScroll:true});
        if(e.timeStamp-last>160 || travel*e.deltaY<0)travel=0;
        last=e.timeStamp;
        travel+=e.deltaY*(e.deltaMode?40:1);
        if(Math.abs(travel)>=40){change(Math.sign(travel));travel=0}
      },{passive:false});
      el.onkeydown=e=>{
        if(['ArrowLeft','ArrowRight'].includes(e.key)){
          e.preventDefault();
          const columns=[...card.querySelectorAll('.wheel')];
          columns[(columns.indexOf(el)+(e.key==='ArrowLeft'?-1:1)+columns.length)%columns.length].focus({preventScroll:true});
          return;
        }
        const delta={ArrowUp:-1,ArrowDown:1,PageUp:-5,PageDown:5,Home:-value,End:count-value-1}[e.key];
        if(delta!==undefined){e.preventDefault();change(delta)}
      };
      el.onpointerdown=e=>{
        if(e.button!==0)return;
        el.focus({preventScroll:true});startY=e.clientY;moved=false;el.setPointerCapture(e.pointerId);
      };
      el.onpointermove=e=>{
        if(startY===null)return;
        const step=Math.trunc((startY-e.clientY)/22);
        if(step){moved=true;startY-=step*22;change(step)}
      };
      el.onpointerup=e=>{
        if(startY!==null&&!moved){
          const pos=(e.clientY-el.getBoundingClientRect().top)/el.clientHeight;
          if(pos<.33||pos>.67)change(pos<.33?-1:1);
        }
        startY=null;
      };
      el.onlostpointercapture=el.onpointercancel=()=>{startY=null};
      el.setValue=n=>{value=n;paint()};
      return ()=>pad(value);
    }

  });
}

function matchesApp(id,label,raw){
  let text=(label+' '+id).toLowerCase();
  if(/微信|weixin|wechat/i.test(text)&&!/appex|work|企业|卸载/.test(text))text+=' wechat weixin 微信 wx';
  if(['wechat','weixin','微信','wx'].includes(raw.toLowerCase().trim()) && /appex|uninstall|卸载/.test(text))return false;
  return text.replace(/\s/g,'').includes(raw.toLowerCase().trim().replace(/\s/g,''))
}

async function showQuiet(v,done){
  const pool=hasBridge()?await api().get_notification_pool():{mute:[{id:'wechat',label:'微信'},{id:'mail',label:'邮件'}],pop:[{id:'qq.exe',label:'QQ'},{id:'meet',label:'会议'}]};
  const sites=new Set(v?.sites||[]);let siteMode=v?.siteMode||"off";
  const data={mute:new Set(v?.mute||[]),pop:new Set(v?.pop||[])};
  openModal(`<div class="modal-head"><div class="modal-title">${v?'编辑':'新建'}免打扰方案</div><button class="btn btn-ghost btn-sm" data-close>${Icons.close}</button></div>
    <div class="field"><label>方案名称</label><input class="input" maxlength="12" id="quiet-name" placeholder="例如：上课静音" value="${esc(v?.name||'')}"></div>
    <div class="field"><label>搜索应用</label><input type="search" class="input" id="quiet-filter" placeholder="输入应用名"></div>
    <div id="quiet-pools"></div>
    <div class="field">
      <label>网页免打扰</label>
      <div class="scheme-pills">${[['off','关闭'],['allow','白名单'],['deny','黑名单']].map(([k,n])=>`<button class="pill pill-sm" data-web="${k}">${n}</button>`).join('')}</div>
      <div id="web-quiet">
        <p id="web-hint" class="card-desc"></p>
        <div class="site-add"><input class="input" placeholder="输入网址或域名" id="web-host"><button class="btn btn-sm" id="add-host">添加</button></div>
        <div class="chip-grid" id="web-chips"></div>
      </div>
    </div>
    <div class="modal-actions"><button class="btn" data-close>取消</button><button class="btn btn-primary" id="quiet-save">保存</button></div>`,(card,close)=>{
      function draw(){
        const q=card.querySelector('#quiet-filter').value.trim().toLowerCase();
        const area=card.querySelector('#quiet-pools');
        area.innerHTML=['mute','pop'].map(k=>{
          const targets=new Map(pool[k].map(x=>[x.id,x.label]));
          for(const id of data[k])if(!targets.has(id))targets.set(id,id);
          const entries=[...targets].filter(([id,name])=>matchesApp(id,name,q));
          entries.sort(([a],[b])=>Number(data[k].has(b))-Number(data[k].has(a)));
          return `<div class="field"><label>${k==='mute'?'通知静音':'收起新弹窗'} · 已选 ${data[k].size} 项</label>
          <div class="chip-grid">${entries.map(([id,label])=>`<button class="select-chip ${data[k].has(id)?'active':''}" data-k="${k}" data-id="${esc(id)}">${esc(label)}</button>`).join('')||'没有匹配的应用'}</div></div>`
        }).join('');
        area.querySelectorAll('[data-k]').forEach(b=>b.onclick=()=>{
          const {k,id}=b.dataset;
          if(data[k].has(id))data[k].delete(id);else data[k].add(id);
          draw()
        })
      }
      function websites(){
        const area=card.querySelector('#web-quiet');
        area.hidden=siteMode==='off';
        card.querySelectorAll('[data-web]').forEach(b=>{
          b.classList.toggle('active',siteMode===b.dataset.web);
          b.onclick=()=>{siteMode=b.dataset.web;websites()}
        });
        card.querySelector('#web-hint').textContent=(siteMode==='allow'?'仅放行所选网站的提醒。':'仅静音所选网站的提醒。')+'仅处理能识别域名的通知和弹窗，不影响访问。';
        const pool=new Map(S.presetSites.map(x=>[x.host,x.name]));
        for(const h of sites)if(!pool.has(h))pool.set(h,h);
        const chips=card.querySelector('#web-chips');
        chips.innerHTML=[...pool].map(([h,name])=>`<button class="select-chip ${sites.has(h)?'active':''}" data-host="${esc(h)}">${esc(name)}</button>`).join('');
        chips.querySelectorAll('button').forEach(b=>b.onclick=()=>{
          const h=b.dataset.host;if(sites.has(h))sites.delete(h);else sites.add(h);websites()
        });
      }
      const site=card.querySelector('#web-host');
      card.querySelector('#add-host').onclick=()=>{
        try{
          const v=site.value.trim(),url=new URL(v.includes('://')?v:'https://'+v);
          if(!['https:','http:'].includes(url.protocol)||!url.hostname.includes('.'))throw Error();
          sites.add(url.hostname.replace(/^www\./,''));site.value='';websites()
        }catch{toast('请输入有效的域名',true)}
      };
      site.onkeydown=e=>{if(e.key==='Enter')card.querySelector('#add-host').click()};
      websites();
      draw();card.querySelector('#quiet-filter').oninput=draw;
      card.querySelector('#quiet-save').onclick=async()=>{
        if(!hasBridge())return;
        const res=await call(api().save_quiet,card.querySelector('#quiet-name').value,[...data.mute],[...data.pop],v?.name||null,siteMode,[...sites]);
        if(!res.ok)return toast(res.error,true);
        close(res.name);renderView()
      }
  },done)
}

async function showProfileModal(existing,done) {
  let pool = { sites: S.presetSites.map((s) => ({ value: s.host, label: s.name })), apps: [{ value: 'code.exe', label: 'VS Code' }, { value: 'notepad.exe', label: '记事本' }] };
  if (hasBridge()) pool = await api().get_picker_pool();
  const selected = new Set(existing ? existing.items : []);
  let kind=existing?.kind||'屏蔽名单';
  const combined = [...pool.sites, ...pool.apps];
  selected.forEach((v) => { if (!combined.some((x) => x.value === v)) combined.push({ value: v, label: v }); });

  openModal(`
    <div class="modal-head"><div class="modal-title">${existing ? `编辑访问方案` : '新建访问方案'}</div><button class="btn btn-ghost btn-sm" data-close>${Icons.close}</button></div>
    <div class="form-row">
      <div class="field">
        <label>方案名称</label>
        <input class="input" id="pf-name" value="${esc(existing ? existing.name : '')}"  placeholder="例如：深度写作">
      </div>
      <div class="field">
        <label>限制方式</label>
        <div class="scheme-pills" id="pf-kind"><button class="pill pill-sm" data-kind="白名单">白名单</button><button class="pill pill-sm" data-kind="屏蔽名单">黑名单</button></div>
      </div>
    </div>
    <div class="field">
      <label id="effect"></label>
      <div style="display:flex;gap:8px;">
        <input class="input" id="pf-add-in" placeholder="搜索应用或添加域名、程序">
        <button class="btn btn-soft btn-sm" id="pf-add-btn">添加</button>
      </div>
    </div>
    <div class="field">
      <label>已选 <span id="pf-cnt">${selected.size}</span> 项（点击切换）</label>
      <div class="chip-grid" id="pf-chips"></div>
    </div>
    <div class="modal-actions">
      <button class="btn" data-close>取消</button>
      <button class="btn btn-primary" id="pf-save">保存</button>
    </div>
  `, (card, close) => {
    const kinds=card.querySelectorAll('#pf-kind [data-kind]');
    function chooseKind(k){
      kind=k;
      kinds.forEach(b=>{b.classList.toggle('active',b.dataset.kind===k);b.setAttribute('aria-pressed',b.dataset.kind===k)});
      card.querySelector('#effect').textContent=k==='白名单'?'只允许选中的程序和网站':'只屏蔽选中的程序和网站';
    }
    kinds.forEach(b=>b.onclick=()=>chooseKind(b.dataset.kind));chooseKind(kind);
    const drawChips = () => {
      card.querySelector('#pf-cnt').textContent = selected.size;
      card.querySelector('#pf-chips').innerHTML = combined.filter(c=>matchesApp(c.value,c.label,card.querySelector('#pf-add-in').value)).map((c) => `
        <button class="select-chip ${selected.has(c.value) ? 'active' : ''}" data-val="${esc(c.value)}">${esc(c.label)}</button>
      `).join('');
      card.querySelectorAll('#pf-chips [data-val]').forEach((b) => {
        b.addEventListener('click', () => {
          const v = b.dataset.val;
          if (selected.has(v)) selected.delete(v); else selected.add(v);
          drawChips();
        });
      });
    };
    drawChips();
    card.querySelector('#pf-add-in').oninput=drawChips;
    card.querySelector('#pf-add-btn').addEventListener('click', () => {
      const val = card.querySelector('#pf-add-in').value.trim().toLowerCase();
      if (!val) return;
      const found=combined.find(x=>matchesApp(x.value,x.label,val));
      if(!val.includes('.')){
        if(!found)return toast('未找到应用，请输入域名或 .exe 文件名',true);
        selected.add(found.value);card.querySelector('#pf-add-in').value='';drawChips();return
      }
      if (!combined.some((x) => x.value === val)) combined.unshift({ value: val, label: val });
      selected.add(val);
      card.querySelector('#pf-add-in').value = '';
      drawChips();
    });
    card.querySelector('#pf-save').addEventListener('click', async () => {
      const name = card.querySelector('#pf-name').value;
      if(!hasBridge())return;
      const res = await call(api().save_profile, name, kind, [...selected], existing ? existing.name : null);
      if (res.ok) { if(res.message)toast(res.message); close(res.name); renderView(); }
      else if (res.error) toast(res.error, true);
    });
  },done);
}

function showScheduleModal(existing) {
  const days = new Set(existing ? existing.days : [0, 1, 2, 3, 4]);

  openModal(`
    <div class="modal-head"><div class="modal-title">${existing ? '编辑定时时段' : '添加定时时段'}</div><button class="btn btn-ghost btn-sm" data-close>${Icons.close}</button></div>
    <div class="field"><label>时段名称</label><input class="input" id="sc-name" value="${esc(existing ? existing.name : '专注学习')}"></div>
    <div class="time-pair">
      <button type="button" id="swap-time" title="交换开始与结束时间" aria-label="交换开始与结束时间">⇄</button><div><label>开始 · 所选日</label><div class="time-wheels" id="sc-start"></div></div>
      <div><label id="end-day">结束 · 当天</label><div class="time-wheels" id="sc-end"></div></div>
    </div>
    <div id="time-summary" aria-live="polite"></div>
    <div class="field">
      <label>每周重复 · 选择开始的星期</label>
      <div class="day-picker" id="sc-days"></div>
    </div>
    ${pairFields()}
    <div class="modal-actions" style="justify-content:space-between;">
      ${existing ? `<button class="btn btn-ghost" id="sc-del" style="color:var(--danger);">${Icons.trash}<span>删除</span></button>` : '<span></span>'}
      <div style="display:flex;gap:8px;">
        <button class="btn" data-close>取消</button>
        <button class="btn btn-primary" id="sc-save">保存</button>
      </div>
    </div>
  `, (card, close) => {
    const pad=n=>String(n).padStart(2,'0');
    const pair=bindPair(card,existing);
    function wheel(parent,name,count,value){
      const el=document.createElement('div');
      el.className='wheel tabular';el.tabIndex=0;
      el.setAttribute('role','spinbutton');
      el.setAttribute('aria-label',name);
      el.setAttribute('aria-valuemin','0');
      el.setAttribute('aria-valuemax',count-1);
      el.innerHTML='<span></span><b></b><span></span>';
      parent.append(el);
      const wrap=n=>(n%count+count)%count;
      function paint(){
        [...el.children].forEach((v,i)=>v.textContent=pad(wrap(value+i-1)));
        el.setAttribute('aria-valuenow',value);
      }
      function change(delta){value=wrap(value+delta);paint();preview()}
      paint();
      let travel=0, last=0, startY=null, moved=false;
      el.addEventListener('wheel',e=>{
        e.preventDefault();
        el.focus({preventScroll:true});
        if(e.timeStamp-last>160 || travel*e.deltaY<0)travel=0;
        last=e.timeStamp;
        travel+=e.deltaY*(e.deltaMode?40:1);
        if(Math.abs(travel)>=40){change(Math.sign(travel));travel=0}
      },{passive:false});
      el.onkeydown=e=>{
        if(['ArrowLeft','ArrowRight'].includes(e.key)){
          e.preventDefault();
          const columns=[...card.querySelectorAll('.wheel')];
          columns[(columns.indexOf(el)+(e.key==='ArrowLeft'?-1:1)+columns.length)%columns.length].focus({preventScroll:true});
          return;
        }
        const delta={ArrowUp:-1,ArrowDown:1,PageUp:-5,PageDown:5,Home:-value,End:count-value-1}[e.key];
        if(delta!==undefined){e.preventDefault();change(delta)}
      };
      el.onpointerdown=e=>{
        if(e.button!==0)return;
        el.focus({preventScroll:true});startY=e.clientY;moved=false;el.setPointerCapture(e.pointerId);
      };
      el.onpointermove=e=>{
        if(startY===null)return;
        const step=Math.trunc((startY-e.clientY)/22);
        if(step){moved=true;startY-=step*22;change(step)}
      };
      el.onpointerup=e=>{
        if(startY!==null&&!moved){
          const pos=(e.clientY-el.getBoundingClientRect().top)/el.clientHeight;
          if(pos<.33||pos>.67)change(pos<.33?-1:1);
        }
        startY=null;
      };
      el.onlostpointercapture=el.onpointercancel=()=>{startY=null};
      el.setValue=n=>{value=n;paint()};
      return ()=>pad(value);
    }
    function clock(id,label,initial){
      const box=card.querySelector(id);
      const [h,m]=initial.split(':').map(Number);
      const hour=wheel(box,label+'小时',24,h);
      box.append(':');
      const minute=wheel(box,label+'分钟',60,m);
      return ()=>hour()+':'+minute();
    }
    const start=clock('#sc-start','开始',existing?.start||'09:00');
    const end=clock('#sc-end','结束',existing?.end||'11:00');
    card.querySelector('#swap-time').onclick=()=>{
      const next=[...end().split(':'),...start().split(':')];
      const columns=[...card.querySelectorAll('.wheel')];
      columns.forEach((c,i)=>c.setValue(Number(next[i])));
      preview();columns[0].focus({preventScroll:true})
    };
    function preview(){
      const a=start(),b=end(),next=b<a;
      const minutes=t=>Number(t.slice(0,2))*60+Number(t.slice(3));
      const duration=(minutes(b)-minutes(a)+1440)%1440;
      const day=days.size===1?[...days][0]:null;
      const left=day===null?'所选日':'周'+WEEKDAYS[day];
      const right=day===null?(next?'次日':'当天'):'周'+WEEKDAYS[(day+Number(next))%7];
      const length=(duration>=60?Math.floor(duration/60)+' 小时':'')+(duration%60?' '+duration%60+' 分钟':'');
      const error=!duration?'开始与结束时间不能相同':!days.size?'请选择开始的星期':'';
      card.querySelector('#end-day').textContent='结束 · '+(next?'次日':'当天');
      const note=card.querySelector('#time-summary');
      note.textContent=error||left+' '+a+'  →  '+right+' '+b+'   ·   共 '+length.trim();
      note.classList.toggle('invalid',!!error);
      card.querySelector('#sc-save').disabled=!!error;
    }

    const drawDays = () => {
      preview();
      card.querySelector('#sc-days').innerHTML = WEEKDAYS.map((w, i) => `
        <button class="day-btn ${days.has(i) ? 'active' : ''}" data-day="${i}">${w}</button>
      `).join('');
      card.querySelectorAll('[data-day]').forEach((b) => {
        b.addEventListener('click', () => {
          const i = Number(b.dataset.day);
          if (days.has(i)) days.delete(i); else days.add(i);
          drawDays();
        });
      });
    };
    drawDays();
    card.querySelector('.wheel').focus({preventScroll:true});
    const del = card.querySelector('#sc-del');
    if (del) del.addEventListener('click', async () => {
      const res = await call(api().delete_schedule, existing.index);
      if (res.ok) { toast(res.message); close(); renderChrome(); renderView(); }
      else if (res.error) toast(res.error, true);
    });
    card.querySelector('#sc-save').addEventListener('click', async () => {
      const res = await call(api().save_schedule, {
        index: existing ? existing.index : null,
        name: card.querySelector('#sc-name').value,
        start: start(),
        end: end(),
        days: [...days],
        ...pair,
        enabled: existing ? existing.enabled : true,
      });
      if (res.ok) { toast(res.message); close(); renderChrome(); renderView(); }
      else if (res.error) toast(res.error, true);
    });
  });
}

function showPasswordModal() {
  openModal(`
    <div class="modal-head"><div class="modal-title">${S.hasPassword ? '更改密码' : '设置密码'}</div><button class="btn btn-ghost btn-sm" data-close>${Icons.close}</button></div>
    ${S.hasPassword ? '<div class="field"><label for="pw-old">当前密码</label><input type="password" class="input" id="pw-old" autocomplete="current-password"></div>' : ''}
    <div class="field">
      <label for="pw-new">新密码（至少 6 位${S.hasPassword ? '，留空可移除密码' : ''}）</label>
      <input type="password" class="input" id="pw-new" autocomplete="new-password" aria-describedby="pw-note">
      <small id="pw-note">设置后，启停倒计时、启停定时计划和退出自律都需要密码。</small>
    </div>
    <div class="modal-actions">
      <button class="btn" data-close>取消</button>
      <button class="btn btn-primary" id="pw-save">保存</button>
    </div>
  `, (card, close) => {
    const current = card.querySelector('#pw-old');
    const next = card.querySelector('#pw-new');
    const save = card.querySelector('#pw-save');
    (current || next).focus();
    save.addEventListener('click', async () => {
      if (!S.hasPassword && !next.value) return toast('请输入新密码', true);
      if (!hasBridge()) return toast('请在自律中设置密码');
      save.disabled = true;
      try {
        const res = await call(api().set_password, current?.value ?? null, next.value);
        if (!res.ok) return toast(res.error, true);
        if (current) current.value = '';
        next.value = '';
        if (save.isConnected) close();
        toast(res.message);
        renderChrome();
      } finally {
        save.disabled = false;
      }
    });
  });
}

function managePins(){
  openModal(`<div class="modal-head"><div class="modal-title">常用标签</div><button class="btn btn-ghost btn-sm" data-close>${Icons.close}</button></div>
    <p class="card-desc">固定后会显示在专注桌面底部，点标签才打开。</p>
    <div id="pins" class="scheme-pills" style="margin:12px 0"></div>
    <input class="input" id="pin-search" placeholder="搜索应用、网站或输入网址">
    <div id="pin-results" style="max-height:230px;overflow:auto;margin-top:10px"></div>
    <div class="modal-actions"><button class="btn btn-primary" data-close>完成</button></div>`,card=>{
    const field=card.querySelector('#pin-search'),pins=card.querySelector('#pins'),rows=card.querySelector('#pin-results')
    let seq=0
    async function draw(){
      if(!hasBridge())return
      const n=++seq,q=field.value.trim(),res=await api().search_favorites(q)
      if(n!==seq||!field.isConnected)return
      pins.replaceChildren();rows.replaceChildren()
      function button(it,add){
        const b=document.createElement('button')
        b.className=add?'btn btn-sm':'pill pill-sm active'
        b.title=it.value
        b.textContent=add?'＋ '+it.title+' · '+it.kind:it.title+' ×'
        if(add)b.style.cssText='width:100%;justify-content:start;margin:3px 0'
        b.onclick=async()=>{b.disabled=true;const r=await api().change_favorite(it,add);if(!r.ok)toast(r.error);await draw();field.focus()}
        return b
      }
      for(const it of res.pins)pins.append(button(it,false))
      for(const it of res.items)if(!res.pins.some(p=>p.value===it.value))rows.append(button(it,true))
      if(q&&!rows.childElementCount)rows.textContent=res.loading?'正在查找…':res.items.length?'已固定':'没有找到应用或网站'
      if(res.loading&&q)setTimeout(()=>{if(n===seq&&field.isConnected)draw()},320)
    }
    field.oninput=draw;field.focus();draw()
  })
}
async function openCurtain() {
  if (!hasBridge()) {
    window.open('./workspace.html', '_blank');
    return;
  }
  const res = S.curtainOpen?await api().close_curtain():await api().open_curtain();
  if (res && !res.ok && res.error) toast(res.error, true);
  await refreshState();
}

// ============================================================================
// Bootstrap
// ============================================================================

function init() {
  const pwdBtn = document.getElementById('pwd-quick-btn');
  pwdBtn.innerHTML = Icons.lock;
  pwdBtn.addEventListener('click', showPasswordModal);
  reducedMotion.addEventListener('change', updateArt);

  document.getElementById('theme-toggle').addEventListener('click', async () => {
    const next = S.theme === 'dark' ? 'light' : 'dark';
    S.theme = next;
    applyTheme(next);
    if (hasBridge()) await call(api().set_theme, next);
  });

  applyTheme(S.theme || 'light');
  const startPage = location.hash ? location.hash.slice(1) : 'home';
  if (startPage === 'schedule') {
    lockMode = 'schedule';
    go('home');
  } else {
    const validStart = ['home', 'schemes', 'study', 'manual'].includes(startPage) ? startPage : 'home';
    go(validStart);
  }

  window.addEventListener('pywebviewready', () => {
    refreshState().then(() => {
      renderChrome();
      renderView();
    });
    if (pollTimer) clearInterval(pollTimer);
    pollTimer = setInterval(refreshState, 1000);
  });
}

init();
