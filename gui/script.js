// =========================================================================
// MinecrosoftRewards — UI script
// =========================================================================

let accountsCache = [];
let currentAccountId = null;
// True while the background WebDriver warmup (which also refreshes the balance)
// is running at launch. Start must stay disabled until it finishes, so a run
// can't open a second driver on the same Edge profile.
let driverWarmingUp = false;
// True while a balance scrape holds a driver (launch refresh, manual refresh,
// or account-switch refresh). Start must stay disabled during it too.
let balanceFetching = false;
// True while the fixed multi-account runner owns the backend lock. This is
// intentionally separate from a normal Start run so the batch-only controls
// can be restored to the account that was selected before the batch began.
let batchRunning = false;
let coffeeBreakTimer = null;
let coffeeBreakHideTimer = null;
let coffeeBreakActive = false;
let sceneInstance = null;
let currentPage = 0;
let accountRunStates = {}; // { [accountId]: { state: 'ready'|'running'|'done'|'failed', progress: number|null, reason?: string } }
function local_iso_date(d) {
  const dt = d || new Date();
  const y = dt.getFullYear();
  const m = String(dt.getMonth() + 1).padStart(2, '0');
  const day = String(dt.getDate()).padStart(2, '0');
  return `${y}-${m}-${day}`;
}

function check_date_rollover(d) {
  const today = local_iso_date(d);
  if (today !== _lastKnownDate) {
    _lastKnownDate = today;
    for (const id of Object.keys(accountRunStates)) {
      if (accountRunStates[id] && accountRunStates[id].state === 'done') {
        delete accountRunStates[id];
      }
    }
    refresh_account_ui();
    return true;
  }
  return false;
}

let _lastKnownDate = local_iso_date();
let activeRunMode = null; // null | 'one' | 'all'
let currentSettingsSection = 0;

const REASON_TEXT = {
  account_unreadable: 'account data unreadable',
  browser_crashed: 'Microsoft Edge stopped working',
  browser_restart_failed: 'could not restart browser',
  busy: 'another run is active',
  daily_tasks_failed: 'Daily tasks failed',
  daily_tasks_unavailable: 'Daily tasks unavailable',
  driver_start_failed: 'could not open Microsoft Edge',
  marker_not_saved: 'completion marker not saved',
  mobile_search_incomplete: 'some Mobile searches did not finish',
  no_account: 'no account selected',
  no_internet: 'no internet connection',
  no_queries: 'no search terms available',
  pc_search_incomplete: 'some PC searches did not finish',
  phase_failed: 'a search phase failed',
  plan_failed: 'could not plan searches',
  retry_incomplete: 'retry did not finish',
  schedule_incomplete: 'scheduled run did not finish',
  search_incomplete: 'some searches did not finish',
  settings_unreadable: 'settings file could not be read',
  setup_failed: 'setup failed',
  setup_needed: 'first setup required',
  setup_required: 'first setup required',
  stopped: 'stopped by user',
  tasks_disabled: 'Daily tasks and visual search are disabled',
  visual_search_failed: 'visual search failed',
};

function format_missing_reason(missing, error) {
  if (error === 'account_unreadable') return REASON_TEXT.account_unreadable;
  if (error === 'marker_not_saved') return REASON_TEXT.marker_not_saved;
  if (missing === null) return (error && REASON_TEXT[error]) || 'could not plan searches';
  if (missing && typeof missing === 'object') {
    const parts = [];
    if ((missing.pc || 0) > 0) parts.push(`${missing.pc} PC`);
    if ((missing.mobile || 0) > 0) parts.push(`${missing.mobile} Mobile`);
    if (missing.daily) parts.push('Daily tasks');
    if (missing.visual) parts.push('visual search');
    if (parts.length > 0) {
      const cause = ['browser_crashed', 'no_internet'].includes(error) ? `, ${REASON_TEXT[error]}` : '';
      return `${parts.join(', ')} missing${cause}`;
    }
  }
  if (error && REASON_TEXT[error]) return REASON_TEXT[error];
  return error ? String(error) : 'needs attention';
}

function get_account_failure_reason(acc) {
  if (!acc) return '';
  if (acc.unreadable) return 'account data unreadable';
  const rt = accountRunStates[acc.id];
  return (rt && rt.state === 'failed' && rt.reason) ? rt.reason : '';
}

function is_switch_on(el) {
  if (!el) return false;
  if (el.tagName === 'INPUT') return Boolean(el.checked);
  return el.getAttribute('aria-checked') === 'true';
}

function set_switch_on(el, on) {
  if (!el) return;
  const val = Boolean(on);
  if (el.tagName === 'INPUT') el.checked = val;
  else el.setAttribute('aria-checked', String(val));
}

function get_account_visual_state(acc) {
  if (!acc) return 'setup';
  const rt = accountRunStates[acc.id];
  if (rt && rt.state === 'running') return 'running';
  if (rt && rt.state === 'failed') return 'failed';
  if (acc.unreadable) return 'failed';
  if (!acc.first_setup_done) return 'setup';
  // Lasting green comes only from completed_today, never from the run state 'done'.
  if (acc.completed_today) return 'done';
  return 'ready';
}

function _account_state_label(vstate, acc) {
  if (acc && acc.unreadable) return 'Needs attention: data unreadable';
  if (vstate === 'setup') return 'Setup pending';
  if (vstate === 'running') return 'Running';
  if (vstate === 'failed') {
    const reason = get_account_failure_reason(acc);
    return reason ? `Needs attention: ${reason}` : 'Needs attention';
  }
  if (vstate === 'done') return 'Done today';
  return 'Ready';
}

function sync_scene_state() {
  if (!sceneInstance) return;
  const sceneAccounts = accountsCache.map(acc => {
    const rt = accountRunStates[acc.id];
    const vstate = get_account_visual_state(acc);
    return {
      id: acc.id,
      label: acc.label,
      state: vstate,
      progress: (rt && typeof rt.progress === 'number') ? rt.progress : null,
    };
  });
  const totalPages = Math.max(1, Math.ceil(sceneAccounts.length / 8));
  if (currentPage >= totalPages) currentPage = totalPages - 1;
  if (currentPage < 0) currentPage = 0;

  const dailyOnly = is_switch_on(document.getElementById('dailyOnlyToggle'));
  const batchDaily = is_switch_on(document.getElementById('batchDailyTasksToggle'));
  const browserVis = is_switch_on(document.getElementById('browser_visibility_btn'));

  const runState = batchRunning ? 'all' : (singleRunActive ? (activeRunMode || 'one') : null);
  sceneInstance.setState({
    accounts: sceneAccounts,
    page: currentPage,
    selected: currentAccountId,
    run: runState,
    toggles: [dailyOnly, batchDaily, browserVis],
    coffeeBreak: coffeeBreakActive,
  });
  render_pillars(sceneAccounts);
}

function _follow_active_page() {
  const pageSize = (window.OuterIslandsScene && window.OuterIslandsScene.PAGE_SIZE) || 8;
  let targetId = null;
  for (const acc of accountsCache) {
    const rt = accountRunStates[acc.id];
    if (rt && rt.state === 'running') {
      targetId = acc.id;
      break;
    }
  }
  if (!targetId) targetId = currentAccountId;
  if (!targetId) {
    currentPage = 0;
    return;
  }
  const idx = accountsCache.findIndex(a => a.id === targetId);
  if (idx >= 0) currentPage = Math.floor(idx / pageSize);
}

function render_pillars(sceneAccounts) {
  const layer = document.getElementById('pillars_layer');
  const prevBtn = document.getElementById('page_prev_btn');
  const nextBtn = document.getElementById('page_next_btn');
  const pageInd = document.getElementById('page_indicator');
  if (!layer || !window.OuterIslandsScene) return;

  const list = sceneAccounts || accountsCache.map(acc => ({
    id: acc.id,
    label: acc.label,
    state: get_account_visual_state(acc),
    progress: (accountRunStates[acc.id] && accountRunStates[acc.id].progress) || null,
  }));

  const layout = window.OuterIslandsScene.layoutPillars(list, currentPage);
  currentPage = layout.page;

  layer.replaceChildren();
  const runActive = batchRunning || singleRunActive;
  layout.items.forEach(p => {
    const rawAcc = accountsCache.find(a => a.id === p.id);
    const btn = document.createElement('button');
    btn.type = 'button';
    const isSel = p.id === currentAccountId;
    btn.className =
      'ac-pillar' +
      (isSel ? ' selected' : '') +
      (p.state === 'running' ? ' running' : '') +
      (p.state === 'failed' ? ' failed' : '') +
      (p.state === 'setup' ? ' setup' : '');
    // Crystal hitbox: 20x24 scene units centered on the End Crystal at (p.x, 152 - p.h - 12).
    btn.style.left = (((p.x - 10) / 320) * 100) + '%';
    btn.style.top = (((128 - p.h) / 400) * 100) + '%';
    btn.style.width = ((20 / 320) * 100) + '%';
    btn.style.height = ((24 / 400) * 100) + '%';
    btn.setAttribute('aria-label', `${p.label} — ${_account_state_label(p.state, rawAcc)}`);
    if (isSel) btn.setAttribute('aria-current', 'true');
    btn.title = `${p.label} · ${_account_state_label(p.state, rawAcc)}`;
    btn.disabled = runActive;

    // Keep the label inside .ac-pillar (existing test/contrast contract), positioned
    // at the old bottom band with pointer-events: none so clicks pass to the scene.
    const span = document.createElement('span');
    span.textContent = p.label;
    const oldBottomY = 400 * (0.1875 + 0.24) - 320 * 0.006;
    const btnBottomY = 152 - p.h;
    span.style.left = (((10 - p.g / 2) / 20) * 100) + '%';
    span.style.width = ((p.g / 20) * 100) + '%';
    span.style.bottom = (((btnBottomY - oldBottomY) / 24) * 100) + '%';
    btn.appendChild(span);

    btn.addEventListener('click', () => {
      if (batchRunning || singleRunActive || !rawAcc) return;
      if (!rawAcc.first_setup_done && !rawAcc.unreadable) {
        show_toast(`Opening browser to set up "${rawAcc.label}"…`, 'info', { duration: 6000 });
        Promise.resolve()
          .then(() => pywebview.api.rerun_setup(rawAcc.id))
          .then(ok => {
            if (!ok) show_toast('Setup could not be started.', 'error');
          })
          .catch(err => {
            console.error('rerun_setup failed:', err);
            show_toast('Setup could not be started.', 'error');
          });
        return;
      }
      if (rawAcc.id !== currentAccountId) {
        Promise.resolve()
          .then(() => pywebview.api.switch_account(rawAcc.id))
          .then(ok => {
            if (!ok) show_toast('Could not switch account. Is the bot running?', 'warning');
          })
          .catch(err => {
            console.error('switch_account failed:', err);
            show_toast('Could not switch account.', 'error');
          });
      }
    });
    layer.appendChild(btn);
  });

  const multiPage = layout.totalPages > 1;
  if (prevBtn) {
    prevBtn.hidden = !multiPage;
    prevBtn.disabled = layout.page <= 0;
  }
  if (nextBtn) {
    nextBtn.hidden = !multiPage;
    nextBtn.disabled = layout.page >= layout.totalPages - 1;
  }
  if (pageInd) {
    pageInd.hidden = !multiPage;
    pageInd.textContent = `${layout.page + 1}/${layout.totalPages}`;
  }

  const portalWho = document.getElementById('portal_who');
  const current = accountsCache.find(a => a.id === currentAccountId);
  if (portalWho) {
    portalWho.textContent = current
      ? (current.first_setup_done ? current.label : `${current.label} (setup)`)
      : 'No account';
  }
  const portalCnt = document.getElementById('portal_cnt');
  if (portalCnt) {
    const readyCount = accountsCache.filter(a => a.first_setup_done && !a.unreadable).length;
    portalCnt.textContent = `${readyCount} ready · uses saved schedules`;
  }
}

// A new run counts its own day; "failed" would still carry the last one.
function forget_run_days() {
  for (const state of Object.values(accountRunStates)) delete state.day;
}

function update_account_run_state(accountId, state, progress, reason) {
  if (!accountId) return;
  const norm = (state === 'run') ? 'running' : (state === 'fail' ? 'failed' : String(state || 'ready'));
  const prev = accountRunStates[accountId];
  const progVal = (typeof progress === 'number' && Number.isFinite(progress))
    ? Math.max(0, Math.min(1, progress))
    : null;

  if (norm === 'running') {
    // The day the account first started in this run, also before a retry, is the
    // day the backend marks as done.
    const day = (prev && prev.day) || local_iso_date();
    accountRunStates[accountId] = { state: 'running', progress: progVal, day };
    const pageSize = (window.OuterIslandsScene && window.OuterIslandsScene.PAGE_SIZE) || 8;
    const idx = accountsCache.findIndex(a => a.id === accountId);
    if (idx >= 0) currentPage = Math.floor(idx / pageSize);
  } else if (norm === 'failed') {
    const keptReason = (typeof reason === 'string' && reason.trim())
      ? reason.trim()
      : ((prev && prev.reason) || '');
    accountRunStates[accountId] = {
      state: 'failed', progress: null, reason: keptReason, day: prev && prev.day
    };
  } else if (norm === 'done') {
    accountRunStates[accountId] = { state: 'done', progress: 1 };
    // A number means the backend saved the day's marker; Daily tasks only sends
    // null. The list itself is reloaded only when the next account starts.
    const finished = accountsCache.find(a => a.id === accountId);
    const startedToday = !prev || !prev.day || prev.day === local_iso_date();
    if (finished && progVal !== null && startedToday) finished.completed_today = true;
    // Daily tasks only sends progress null, so visual state skips 'done' unless we fire it here.
    if (
      prev &&
      prev.state === 'running' &&
      progVal === null &&
      !(finished && finished.completed_today) &&
      sceneInstance &&
      sceneInstance.mascot
    ) {
      sceneInstance.mascot.event('done', accountId);
    }
  } else if (norm === 'idle' || norm === 'ready') {
    // Keep persistent 'failed' state and its reason until this account runs again.
    if (!prev || prev.state !== 'failed') {
      accountRunStates[accountId] = { state: norm === 'idle' ? 'ready' : norm, progress: null };
    }
  }
  sync_scene_state();
  const accountsModal = document.getElementById('accounts_modal');
  if (accountsModal && !accountsModal.hidden && typeof render_accounts_section === 'function') {
    render_accounts_section(accountsCache);
  }
}

function draw_settings_backdrop(activeSec) {
  const cv = document.getElementById('settings_bg');
  if (!cv || !window.EndSprites) return;
  const g = cv.getContext('2d');
  const sec = Number.isFinite(activeSec) ? activeSec : currentSettingsSection;
  window.EndSprites.drawWindowSky(g, 320, 400, 3);
  window.EndSprites.drawGround(g, 320, 400, 16);
  // Wide whole island centered behind Cancel and Save buttons.
  window.EndSprites.island(g, 210, 350, 216, 34, 20);

  // Full-height Chorus plant vine ported directly from mockups/windows-v1.html.
  const P = ['#5c3b78', '#7e5599', '#9d74b3'];
  for (let y = 56; y < 386; y++) {
    window.EndSprites.R(
      g,
      P[window.EndSprites.hs(3, y) > 0.6 ? 2 : 1],
      24 + Math.round(Math.sin(y * 0.035) * 3),
      y,
      4,
      1
    );
  }
  for (let i = 0; i < 6; i++) {
    const y = 66 + i * 44;
    const x = 24 + Math.round(Math.sin(y * 0.035) * 3);
    const X = x + 15;
    const on = i === sec;
    window.EndSprites.R(g, P[1], x + 2, y, 14, 3);
    const k = on
      ? ['#fff6c9', '#ff9fe0', '#a970ff']
      : ['#f3dcff', '#c9a4dc', '#7e5599'];
    const r = on ? 7 : 5;
    window.EndSprites.R(g, k[2], X - r, y - r + 2, r * 2 + 1, r * 2 - 3);
    window.EndSprites.R(g, k[2], X - r + 2, y - r, r * 2 - 3, r * 2 + 1);
    window.EndSprites.R(g, k[1], X - r + 2, y - r + 2, r * 2 - 3, r * 2 - 3);
    window.EndSprites.R(g, k[0], X - 1, y - 1, 3, 3);
  }
  // Dragon sits near bottom of the vine (exact windows-v1.html position).
  window.EndSprites.putDragon(g, sec % 2 ? 4 : 3, 34, 346, 1, false, 1);
}

function show_settings_section(secIdx) {
  const idx = Math.max(0, Math.min(5, secIdx | 0));
  currentSettingsSection = idx;
  document.querySelectorAll('#settings_nav button[data-sec]').forEach(btn => {
    const active = Number(btn.dataset.sec) === idx;
    btn.classList.toggle('on', active);
    btn.setAttribute('aria-selected', String(active));
  });
  document.querySelectorAll('#settings_body .set-sec').forEach(sec => {
    sec.hidden = Number(sec.dataset.sec) !== idx;
  });
  const body = document.getElementById('settings_body');
  if (body) body.scrollTop = 0;
  draw_settings_backdrop(idx);
}

function sync_settings_eyes() {
  if (!window.EndSprites) return;
  document.querySelectorAll('#settings_modal .eye-chk').forEach(wrap => {
    const input = wrap.querySelector('input[type="checkbox"]');
    const cv = wrap.querySelector('canvas');
    if (!input || !cv) return;
    window.EndSprites.drawEyeSprite(cv.getContext('2d'), Boolean(input.checked), { cx: 7, cy: 7, scale: 1 });
  });
}

function apply_slab_textures() {
  if (!window.EndSprites || !window.EndSprites.makeSlabDataUrl) return;
  const btnWide = window.EndSprites.makeSlabDataUrl(96, 19);
  const btnStd = window.EndSprites.makeSlabDataUrl(76, 19);
  document.querySelectorAll('.slab-btn').forEach(b => {
    b.style.backgroundImage = b.id === 'addAccountBtn' || b.id === 'settingsSave' ? btnWide : btnStd;
  });
  const inNum = window.EndSprites.makeSlabDataUrl(56, 17);
  const inTxt = window.EndSprites.makeSlabDataUrl(160, 17);
  document.querySelectorAll('#settings_modal .pixel-input, #settings_modal .pixel-select, #settings_modal .schedule-card-body input, #settings_modal .schedule-card-body select, #app_modal .pixel-input').forEach(el => {
    const isNum = el.classList.contains('num-px') || el.type === 'number';
    el.style.backgroundImage = isNum ? inNum : inTxt;
  });
}

function _make_account_gem(acc) {
  const cv = document.createElement('canvas');
  cv.className = 'sched-gem';
  cv.width = 13;
  cv.height = 15;
  cv.setAttribute('aria-hidden', 'true');
  if (window.EndSprites) {
    const vstate = get_account_visual_state(acc);
    const [A, D] = window.EndSprites.GL[vstate] || window.EndSprites.GL.ready;
    window.EndSprites.drawGem(cv.getContext('2d'), 6, 7, A, D, 6);
  }
  return cv;
}

function _make_eye_checkbox(inputClass, checked, ariaLabel, title) {
  const wrap = document.createElement('label');
  wrap.className = 'eye-chk';
  if (title) wrap.title = title;
  const input = document.createElement('input');
  input.type = 'checkbox';
  input.className = inputClass;
  input.checked = Boolean(checked);
  if (ariaLabel) input.setAttribute('aria-label', ariaLabel);
  const cv = document.createElement('canvas');
  cv.width = 15;
  cv.height = 15;
  cv.setAttribute('aria-hidden', 'true');
  wrap.appendChild(input);
  wrap.appendChild(cv);
  return { wrap, input, cv };
}

let _pointerOnScene = false;

function has_open_overlay() {
  for (const id of ['settings_modal', 'accounts_modal', 'app_modal', 'empty_state']) {
    const el = document.getElementById(id);
    if (el && !el.hidden) return true;
  }
  return false;
}

function clear_scene_pointer() {
  _pointerOnScene = false;
  if (sceneInstance && typeof sceneInstance.setPointer === 'function') {
    sceneInstance.setPointer(null);
  }
  const sceneWin = document.getElementById('main_scene');
  if (sceneWin) sceneWin.classList.remove('hot');
}

function sync_scene_cursor(hot) {
  const sceneWin = document.getElementById('main_scene');
  if (!sceneWin) return;
  sceneWin.classList.toggle('hot', Boolean(hot && _pointerOnScene && !has_open_overlay()));
}

function _init_scene() {
  const cv = document.getElementById('scene_canvas');
  const hcv = document.getElementById('header_dragon');
  if (cv && window.OuterIslandsScene) {
    sceneInstance = window.OuterIslandsScene.createScene(cv, hcv, sync_scene_cursor);
    const reduced = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    sceneInstance.setState({
      reducedMotion: Boolean(reduced),
      accounts: [],
      page: 0,
      selected: currentAccountId,
      run: null,
      toggles: [
        is_switch_on(document.getElementById('dailyOnlyToggle')),
        is_switch_on(document.getElementById('batchDailyTasksToggle')),
        is_switch_on(document.getElementById('browser_visibility_btn')),
      ],
      coffeeBreak: false,
    });
  }
  const emptyDragon = document.getElementById('empty_dragon');
  if (emptyDragon && window.EndSprites) {
    window.EndSprites.putDragon(emptyDragon.getContext('2d'), 4, 0, 0, 0, false, 1);
  }
}

// =========================================================================
// Toasts
// =========================================================================

const TOAST_ICONS = {
  info:    '<svg class="toast-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="10"/><line x1="12" y1="16" x2="12" y2="12"/><line x1="12" y1="8" x2="12.01" y2="8"/></svg>',
  success: '<svg class="toast-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M22 11.08V12a10 10 0 1 1-5.93-9.14"/><polyline points="22 4 12 14.01 9 11.01"/></svg>',
  warning: '<svg class="toast-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M10.29 3.86L1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z"/><line x1="12" y1="9" x2="12" y2="13"/><line x1="12" y1="17" x2="12.01" y2="17"/></svg>',
  error:   '<svg class="toast-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="10"/><line x1="15" y1="9" x2="9" y2="15"/><line x1="9" y1="9" x2="15" y2="15"/></svg>',
};

function show_toast(message, type, opts) {
  const kind = TOAST_ICONS[type] ? type : 'info';
  const duration = (opts && opts.duration !== undefined) ? opts.duration : (kind === 'error' ? 5000 : 3500);

  const container = document.getElementById('toast_container');
  if (!container) return;

  const toast = document.createElement('div');
  toast.className = 'toast ' + kind;
  toast.innerHTML =
    TOAST_ICONS[kind] +
    '<div class="toast-msg"></div>' +
    '<button class="toast-close" type="button" aria-label="Dismiss">&times;</button>';

  toast.querySelector('.toast-msg').textContent = message;

  let dismissTimer = null;
  let removalTimer = null;
  const remove = () => {
    if (removalTimer !== null) window.clearTimeout(removalTimer);
    toast.remove();
  };
  const dismiss = () => {
    if (!toast.isConnected || toast.classList.contains('hiding')) return;
    if (dismissTimer !== null) window.clearTimeout(dismissTimer);
    toast.classList.add('hiding');
    toast.addEventListener('animationend', remove, { once: true });
    // Remove even when animations are disabled or interrupted.
    removalTimer = window.setTimeout(remove, 220);
  };

  toast.querySelector('.toast-close').addEventListener('click', (event) => {
    event.preventDefault();
    dismiss();
  });
  container.appendChild(toast);

  if (duration > 0) dismissTimer = window.setTimeout(dismiss, duration);
}

// =========================================================================
// Generic modal (prompt/confirm replacement)
// =========================================================================

let _modalResolve = null;

function open_modal(opts) {
  const backdrop = document.getElementById('app_modal');
  const title = document.getElementById('modal_title');
  const message = document.getElementById('modal_message');
  const input = document.getElementById('modal_input');
  const confirmBtn = document.getElementById('modal_confirm');
  const cancelBtn = document.getElementById('modal_cancel');

  title.textContent = opts.title || '';
  message.textContent = opts.message || '';

  const withInput = Boolean(opts.withInput);
  input.hidden = !withInput;
  input.value = opts.inputDefault || '';
  input.placeholder = opts.inputPlaceholder || '';

  confirmBtn.textContent = opts.confirmLabel || 'OK';
  cancelBtn.textContent = opts.cancelLabel || 'Cancel';
  cancelBtn.hidden = Boolean(opts.hideCancel);
  confirmBtn.className = 'slab-btn go' + (opts.danger ? ' danger' : '');

  backdrop.hidden = false;
  clear_scene_pointer();
  apply_slab_textures();
  setTimeout(() => (withInput ? input : confirmBtn).focus(), 30);

  return new Promise((resolve) => { _modalResolve = resolve; });
}

function close_modal(result) {
  const backdrop = document.getElementById('app_modal');
  backdrop.hidden = true;
  if (_modalResolve) {
    const r = _modalResolve;
    _modalResolve = null;
    r(result);
  }
}

function prompt_modal(title, message, inputDefault, opts) {
  return open_modal({
    title: title,
    message: message || '',
    withInput: true,
    inputDefault: inputDefault || '',
    inputPlaceholder: (opts && opts.placeholder) || '',
    confirmLabel: (opts && opts.confirmLabel) || 'OK',
  });
}

function confirm_modal(title, message, opts) {
  return open_modal({
    title: title,
    message: message || '',
    withInput: false,
    confirmLabel: (opts && opts.confirmLabel) || 'Confirm',
    danger: Boolean(opts && opts.danger),
  });
}

// =========================================================================
// Activity log
//
// Security: log messages can contain user-controlled strings (account labels
// entered via the "Add/Rename" modals, Python exception messages, etc.).
// We therefore build the log line node with textContent/createElement only —
// never innerHTML — so a crafted account name like `<img src=x onerror=...>`
// renders as literal text. For the one legitimate case where we need a
// clickable element (update-available notice), see `update_log_link` below,
// which builds the anchor via createElement so the URL is never parsed as
// HTML.
// =========================================================================

function detect_log_severity(msg) {
  const s = String(msg);
  if (/\[ERROR\]/i.test(s)) return 'error';
  if (/\[WARNING\]/i.test(s)) return 'warning';
  if (/completed|success|done!|ready|search|running|coffee break/i.test(s)) return 'success';
  return '';
}

function log_timestamp() {
  return new Date().toLocaleTimeString('en-GB', {
    hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false
  });
}

function split_log_content(content) {
  const text = String(content).trim();
  const phase = text.match(/^=+\s*(.+?)\s*[—-]\s*(.+?)\s*=+$/);
  if (phase) return { title: phase[1], result: phase[2] };

  const detail = text.match(/^(.+?)(?:\s+—\s+|:\s+)(.+)$/);
  if (detail) return { title: detail[1], result: detail[2] };
  return { title: text, result: '' };
}

function clear_coffee_break() {
  if (coffeeBreakTimer) window.clearInterval(coffeeBreakTimer);
  if (coffeeBreakHideTimer) window.clearTimeout(coffeeBreakHideTimer);
  coffeeBreakTimer = null;
  coffeeBreakHideTimer = null;
  coffeeBreakActive = false;

  const indicator = document.getElementById('coffee_break_indicator');
  const divider = document.getElementById('coffee_break_divider');
  if (indicator) indicator.hidden = true;
  if (divider) divider.hidden = true;
  sync_scene_state();
}

function format_countdown(seconds) {
  const total = Math.max(0, Math.ceil(seconds));
  if (total < 60) return `${total}s`;
  const minutes = Math.floor(total / 60);
  const rest = String(total % 60).padStart(2, '0');
  return `${minutes}:${rest}`;
}

function start_coffee_break(seconds, label) {
  const duration = Number(seconds);
  if (!Number.isFinite(duration) || duration <= 0) return;

  if (coffeeBreakTimer) window.clearInterval(coffeeBreakTimer);
  if (coffeeBreakHideTimer) window.clearTimeout(coffeeBreakHideTimer);
  coffeeBreakTimer = null;
  coffeeBreakHideTimer = null;

  const indicator = document.getElementById('coffee_break_indicator');
  const divider = document.getElementById('coffee_break_divider');
  const text = document.getElementById('coffee_break_text');
  const track = document.getElementById('coffee_break_track');
  const progress = document.getElementById('coffee_break_progress');
  if (!indicator || !divider || !text || !track || !progress) return;

  const title = document.getElementById('coffee_break_label');
  const titleText = label || 'Coffee break';
  if (title) title.textContent = titleText;
  track.setAttribute('aria-label', `${titleText} progress`);

  indicator.hidden = false;
  divider.hidden = false;
  coffeeBreakActive = true;
  sync_scene_state();
  const startedAt = performance.now();
  const render = function () {
    const elapsed = Math.min((performance.now() - startedAt) / 1000, duration);
    const percent = Math.round((elapsed / duration) * 100);
    const remaining = Math.max(0, Math.ceil(duration - elapsed));
    progress.style.transform = `scaleX(${percent / 100})`;
    track.setAttribute('aria-valuenow', String(percent));
    // Shares the line with the batch progress and its own "left" time.
    const suffix = batchRunning ? '' : ' remaining';
    text.textContent = remaining > 0 ? format_countdown(remaining) + suffix : 'Resuming…';

    if (remaining <= 0) {
      window.clearInterval(coffeeBreakTimer);
      coffeeBreakTimer = null;
      coffeeBreakHideTimer = window.setTimeout(clear_coffee_break, 2200);
    }
  };

  render();
  coffeeBreakTimer = window.setInterval(render, 200);
}

function update_coffee_break(message) {
  const text = String(message);
  const duration = text.match(/Sleeping for\s+([\d.]+)\s+seconds to mimic a coffee break\./i);
  if (duration) {
    start_coffee_break(duration[1]);
    return;
  }
  const pause = text.match(/^(Short|Longer) pause: sleeping for\s+([\d.]+)\s+seconds/i);
  if (pause) {
    start_coffee_break(pause[2], `${pause[1]} pause`);
    return;
  }
  const deviceSwitch = text.match(/Switching device: sleeping for\s+([\d.]+)\s+seconds/i);
  if (deviceSwitch) {
    start_coffee_break(deviceSwitch[1], 'Switching device');
    return;
  }
  if (/Stop requested during (coffee break|a pause)|Stop requested.*halting/i.test(text)) {
    clear_coffee_break();
  }
}

function _new_log_line(message) {
  const raw = String(message);
  const timestampMatch = raw.match(/^\s*\[(\d{1,2}:\d{2}(?::\d{2})?)\]\s*(.*)$/);
  const timestamp = timestampMatch ? timestampMatch[1] : log_timestamp();
  const content = timestampMatch ? timestampMatch[2] : raw;
  const severity = detect_log_severity(content);
  const parts = split_log_content(content);
  const line = document.createElement('div');
  line.className = 'log-line' + (severity ? ' ' + severity : '');
  if (!parts.result) line.classList.add('without-result');

  const time = document.createElement('time');
  time.className = 'log-time';
  time.textContent = '[' + timestamp + ']';

  const marker = document.createElement('span');
  marker.className = 'log-status-dot';
  marker.setAttribute('aria-hidden', 'true');

  const copy = document.createElement('span');
  copy.className = 'log-message';
  copy.textContent = parts.title;
  copy.title = content;

  const result = document.createElement('span');
  result.className = 'log-result';
  result.textContent = parts.result;
  result.title = parts.result;

  line.append(time, marker, copy, result);
  return line;
}

const MAX_LOG_LINES = 500;
let singleRunActive = false;
let _settingsLoadSeq = 0;
let _settingsLoaded = false;
let _initialSchedulesById = {};
let _lastFocusBeforeModal = null;

function _append_log_node(logDiv, node) {
  const wasAtBottom = (logDiv.scrollHeight - logDiv.scrollTop - logDiv.clientHeight) < 24;
  logDiv.appendChild(node);
  while (logDiv.children.length > MAX_LOG_LINES) {
    logDiv.removeChild(logDiv.firstElementChild);
  }
  if (wasAtBottom) {
    logDiv.scrollTop = logDiv.scrollHeight;
  }
}

function update_log(message) {
  const logDiv = document.getElementById('log_area');
  if (!logDiv) return;

  // A backend message may contain several lines. Render each as an
  // individually scannable activity row while retaining literal text.
  String(message).split(/\r?\n/).forEach(function (entry) {
    if (entry) {
      update_coffee_break(entry);
      _append_log_node(logDiv, _new_log_line(entry));
    }
  });
}

/**
 * Append a log line with a trailing clickable link. Only the `text` portion
 * is user-facing content (still safely inserted as text); the anchor is
 * built via createElement so the URL cannot be interpreted as HTML.
 * Called from Python via evaluate_js when an app update is available.
 */
function update_log_link(text, linkLabel, url) {
  const logDiv = document.getElementById('log_area');
  if (!logDiv) return;

  const line = _new_log_line(text);
  const copy = line.querySelector('.log-message');
  copy.appendChild(document.createTextNode(' '));

  const a = document.createElement('a');
  a.href = '#';
  a.textContent = String(linkLabel);
  a.addEventListener('click', function (e) {
    e.preventDefault();
    if (window.pywebview && pywebview.api && typeof pywebview.api.open_link === 'function') {
      pywebview.api.open_link(String(url));
    }
  });
  copy.appendChild(a);

  _append_log_node(logDiv, line);
}

// =========================================================================
// Start / bot control
// =========================================================================

function start_bot() {
  clear_coffee_break();
  if (batchRunning) {
    show_toast('A multi-account run is already in progress.', 'warning');
    return;
  }
  if (!currentAccountId) {
    show_toast('Add an account first.', 'warning');
    return;
  }

  const current = accountsCache.find(a => a.id === currentAccountId);
  if (!current || !current.first_setup_done) {
    show_toast('Finish the setup for this account before starting.', 'warning');
    return;
  }

  const dailyOnly = is_switch_on(document.getElementById('dailyOnlyToggle'));

  let pc = 0;
  let mobile = 0;
  if (!dailyOnly) {
    pc = parseInt(document.getElementById('count_pc').value, 10);
    mobile = parseInt(document.getElementById('count_mobile').value, 10);

    const pcValid = !isNaN(pc) && pc >= 0 && pc <= 130;
    const mobileValid = !isNaN(mobile) && mobile >= 0 && mobile <= 99;
    if (!pcValid) {
      show_toast('PC must be between 0 and 130.', 'warning');
      return;
    }
    if (!mobileValid) {
      show_toast('Mobile must be between 0 and 99.', 'warning');
      return;
    }
    if (pc + mobile === 0) {
      show_toast('Set at least one of PC or Mobile above 0.', 'warning');
      return;
    }
  }

  singleRunActive = true;
  activeRunMode = 'one';
  forget_run_days();
  const btn = document.getElementById('start_btn');
  if (btn) btn.disabled = true;
  const label = btn && btn.querySelector('.btn-label');
  if (label) label.textContent = 'Running…';

  const stopBtn = document.getElementById('stop_btn');
  if (stopBtn) stopBtn.disabled = false;
  const batchBtn = document.getElementById('batch_run_btn');
  if (batchBtn) batchBtn.disabled = true;
  sync_scene_state();

  // Save the query counts to global settings before running.
  if (!dailyOnly && window.pywebview && pywebview.api && pywebview.api.set_queries_counts) {
    pywebview.api.set_queries_counts(pc, mobile).then(ok => {
      if (!ok) console.error('Failed to save query counts (backend returned false).');
    }).catch(err => {
      console.error('Failed to save query counts:', err);
    });
  }

  update_status_indicator('executing');
  const runAccId = currentAccountId;
  Promise.resolve()
    .then(() => pywebview.api.main(pc, mobile, dailyOnly))
    .then(result => {
      if (!result) return;
      if (result.error === 'busy') {
        show_toast('Another MinecrosoftRewards run is active.', 'warning');
      } else if (!result.completed && !result.stopped && result.error) {
        const reason = format_missing_reason(null, result.error);
        if (runAccId) update_account_run_state(runAccId, 'failed', null, reason);
        show_toast(`Run incomplete: ${reason}.`, 'warning', { duration: 0 });
      }
    })
    .catch(err => {
      console.error('main failed:', err);
      show_toast('Could not start the run.', 'error');
      enable_start_button();
    });
}

function _has_ready_account() {
  return accountsCache.some(account => account.first_setup_done);
}

function get_control_state() {
  const controls = window.AutoRewarderControlState;
  if (!controls || typeof controls.getControlState !== 'function') {
    return {
      canStartSelected: false,
      canRunAll: false,
      hasReadyAccount: false,
    };
  }
  return controls.getControlState({
    accounts: accountsCache,
    currentAccountId: currentAccountId,
    driverWarmingUp: driverWarmingUp,
    balanceFetching: balanceFetching,
    batchRunning: batchRunning,
    singleRunActive: singleRunActive,
  });
}

function set_batch_controls(running) {
  batchRunning = Boolean(running);
  const current = accountsCache.find(account => account.id === currentAccountId);
  const controls = get_control_state();
  const runActive = batchRunning || singleRunActive;

  if (batchRunning) {
    close_accounts_modal();
    close_settings_modal();
    const appModal = document.getElementById('app_modal');
    if (appModal && !appModal.hidden) close_modal(null);
  }

  const startBtn = document.getElementById('start_btn');
  if (startBtn) {
    startBtn.disabled = !controls.canStartSelected;
  }

  const batchBtn = document.getElementById('batch_run_btn');
  if (batchBtn) {
    batchBtn.disabled = !controls.canRunAll;
    const label = batchBtn.querySelector('.batch-btn-label');
    if (!batchRunning && label) label.textContent = 'Run all';
  }

  const batchToggle = document.getElementById('batchDailyTasksToggle');
  if (batchToggle) batchToggle.disabled = runActive;

  const dailyOnlyToggle = document.getElementById('dailyOnlyToggle');
  if (dailyOnlyToggle) dailyOnlyToggle.disabled = runActive;
  const pcField = document.getElementById('count_pc');
  const mobileField = document.getElementById('count_mobile');
  const dailyOnly = is_switch_on(dailyOnlyToggle);
  if (pcField) pcField.disabled = runActive || dailyOnly;
  if (mobileField) mobileField.disabled = runActive || dailyOnly;
  document.querySelectorAll('.ct-step').forEach(b => { b.disabled = runActive || dailyOnly; });
  document.querySelectorAll('.ct-wrap, .scene-ct').forEach(w => { w.classList.toggle('dim', dailyOnly); });

  const manageBtn = document.getElementById('manageBtn');
  if (manageBtn) manageBtn.disabled = runActive;
  const settingsBtn = document.getElementById('settingsBtn');
  if (settingsBtn) settingsBtn.disabled = runActive;

  const stopBtn = document.getElementById('stop_btn');
  if (stopBtn) {
    stopBtn.disabled = !runActive;
    const stopLabel = stopBtn.querySelector('.stop-label');
    if (!runActive && stopLabel) stopLabel.textContent = 'Stop';
  }
  sync_scene_state();
}

function update_batch_run_ui(state, account, completed, total, skipped, waitSeconds) {
  const waiting = state === 'waiting';
  const running = state === 'running' || waiting;
  set_batch_controls(running);

  const batchBtn = document.getElementById('batch_run_btn');
  const label = batchBtn && batchBtn.querySelector('.batch-btn-label');
  if (label) label.textContent = 'Run all';

  const progress = document.getElementById('batch_progress');
  const progressText = document.getElementById('batch_progress_text');
  const accountName = document.getElementById('batch_account_name');
  const statusText = document.getElementById('status_text');
  const runnableTotal = Number(total || 0);
  const skippedCount = Number(skipped || 0);
  if (running && account && runnableTotal > 0) {
    // The position comes first: a small window cuts the end of this text.
    const pos = Math.min(Number(completed || 0) + 1, runnableTotal);
    const isRetry = String(account).startsWith('Retrying ');
    if (progress) progress.hidden = false;
    if (statusText) statusText.hidden = true;
    if (progressText) {
      progressText.textContent = isRetry
        ? `Retry ${pos} of ${runnableTotal}`
        : `${pos} of ${runnableTotal}`;
    }
    if (accountName) {
      const name = isRetry ? String(account).slice('Retrying '.length) : account;
      accountName.textContent = (waiting ? `Up next: ${name}` : `Running ${name}`)
        + (skippedCount > 0 ? ` · ${skippedCount} skipped today` : '');
    }
    if (waiting) start_coffee_break(waitSeconds, 'Next account');
  } else if (!running) {
    clear_coffee_break();
    clear_batch_eta();
    if (progress) progress.hidden = true;
    if (statusText) statusText.hidden = false;
    if (accountName) accountName.textContent = 'Ready to start';
  }

  update_status_indicator(running ? 'executing' : undefined);
  if (!running) refresh_account_ui();
}

// Batch time left. The backend sends a fresh estimate after every search and
// at each account change; in between, the window counts down on its own.
let batchEtaDeadline = null;
let batchEtaTimer = null;

function format_eta(seconds) {
  const total = Math.max(0, Math.round(seconds));
  if (total < 60) return 'under a minute left';
  const minutes = Math.round(total / 60);
  if (minutes < 60) return `about ${minutes} min left`;
  const hours = Math.floor(minutes / 60);
  return `about ${hours} h ${String(minutes % 60).padStart(2, '0')} min left`;
}

function render_batch_eta() {
  const el = document.getElementById('batch_eta');
  if (!el || batchEtaDeadline === null) return;
  const seconds = (batchEtaDeadline - Date.now()) / 1000;
  const text = format_eta(seconds);
  // Only touch the DOM when the wording changes (once a minute at most).
  if (el.textContent !== text) {
    el.textContent = text;
    const doneAt = new Date(batchEtaDeadline).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
    el.title = `Estimated finish around ${doneAt}`;
  }
  el.hidden = false;
}

function update_batch_eta(seconds) {
  const value = Number(seconds);
  if (!Number.isFinite(value) || value < 0) return;
  batchEtaDeadline = Date.now() + value * 1000;
  render_batch_eta();
  if (!batchEtaTimer) batchEtaTimer = window.setInterval(render_batch_eta, 1000);
}

function clear_batch_eta() {
  if (batchEtaTimer) window.clearInterval(batchEtaTimer);
  batchEtaTimer = null;
  batchEtaDeadline = null;
  const el = document.getElementById('batch_eta');
  if (el) {
    el.hidden = true;
    el.textContent = '';
  }
}

async function start_all_accounts() {
  clear_coffee_break();
  if (batchRunning) return;
  if (!_has_ready_account()) {
    show_toast('Finish First Setup for at least one account first.', 'warning');
    return;
  }

  const toggle = document.getElementById('batchDailyTasksToggle');
  const includeDailyTasks = is_switch_on(toggle);
  const prevBatchRunning = batchRunning;
  const prevSingleRunning = singleRunActive;
  set_batch_controls(true);
  if (!prevSingleRunning) forget_run_days();
  update_status_indicator('executing');

  const clearRunningAccounts = () => {
    if (prevSingleRunning) return;
    for (const [id, st] of Object.entries(accountRunStates)) {
      if (st && st.state === 'running') update_account_run_state(id, 'ready', null);
    }
  };

  try {
    await pywebview.api.set_batch_include_daily_tasks(includeDailyTasks);
    const result = await pywebview.api.run_all_accounts(includeDailyTasks);
    if (!result) {
      clearRunningAccounts();
      return;
    }

    const count = (result.completed_account_ids || []).length;
    const skipped = (result.skipped_account_ids || []).length;
    const failedAccounts = result.failed_accounts || [];
    const dailyTaskFailureAccounts = result.daily_task_failure_accounts || [];
    if (result.status === 'busy') {
      // Restore the exact pre-click state (leaves a running single run alone!).
      batchRunning = prevBatchRunning;
      singleRunActive = prevSingleRunning;
      set_batch_controls(prevBatchRunning);
      if (prevSingleRunning) update_status_indicator('executing');
      else update_status_indicator();
      show_toast('Another MinecrosoftRewards run is active. Try again after it finishes.', 'warning');
      return;
    }
    // Reset any batch account left on 'running' before marking failed ones.
    clearRunningAccounts();
    if (result.status === 'completed') {
      if (failedAccounts.length > 0 || dailyTaskFailureAccounts.length > 0) {
        const parts = [];
        for (const f of failedAccounts) {
          const reason = format_missing_reason(f.missing, f.error);
          if (f.id) update_account_run_state(f.id, 'failed', null, reason);
          parts.push(`${f.label || f.id} (${reason})`);
        }
        for (const d of dailyTaskFailureAccounts) {
          const reason = format_missing_reason(d.missing, d.error || 'daily_tasks_failed');
          if (d.id) update_account_run_state(d.id, 'failed', null, reason);
          parts.push(`${d.label || d.id} (${reason})`);
        }
        show_toast(
          `Batch finished: ${count} completed, ${skipped} skipped. Needs attention: ${parts.join(', ')}.`,
          'warning',
          { duration: 0 }
        );
      } else {
        show_toast(
          `Batch completed: ${count} account${count === 1 ? '' : 's'} run, ${skipped} skipped.`,
          'success'
        );
      }
    } else if (result.status === 'stopped') {
      const cut = result.failed_account_id;
      if (cut && (result.retried_account_ids || []).includes(cut)) {
        update_account_run_state(cut, 'failed', null);
      }
      for (const f of failedAccounts) {
        if (f.id) update_account_run_state(f.id, 'failed', null, format_missing_reason(f.missing, f.error));
      }
      for (const d of dailyTaskFailureAccounts) {
        if (d.id) update_account_run_state(d.id, 'failed', null, format_missing_reason(d.missing, d.error || 'daily_tasks_failed'));
      }
      show_toast('Batch stopped. Completed accounts will be skipped on retry.', 'warning');
    } else {
      // The only other answers: a file the whole batch needs stayed locked.
      const file = result.error === 'settings_unreadable' ? 'your settings' : 'the account list';
      show_toast(`Could not read ${file}, so nothing was run. Try again in a moment.`, 'error');
    }
  } catch (err) {
    console.error('run_all_accounts failed:', err);
    show_toast('Could not start the multi-account run.', 'error');
    clearRunningAccounts();
    batchRunning = prevBatchRunning;
    singleRunActive = prevSingleRunning;
    set_batch_controls(prevBatchRunning);
    update_status_indicator(prevSingleRunning ? 'executing' : undefined);
  }
}

function _sync_daily_only_ui() {
  const toggle = document.getElementById('dailyOnlyToggle');
  const pcField = document.getElementById('count_pc');
  const mobileField = document.getElementById('count_mobile');
  if (!toggle) return;
  const dailyOnly = is_switch_on(toggle);
  const searchesDisabled = dailyOnly || batchRunning || singleRunActive;
  if (pcField) pcField.disabled = searchesDisabled;
  if (mobileField) mobileField.disabled = searchesDisabled;
  document.querySelectorAll('.ct-step').forEach(b => { b.disabled = searchesDisabled; });
  document.querySelectorAll('.scene-ct').forEach(w => { w.classList.toggle('dim', dailyOnly); });
  sync_scene_state();
}

function _clamp_count_field(field) {
  if (!field) return;
  const max = parseInt(field.max || (field.id === 'count_mobile' ? '99' : '130'), 10);
  const raw = field.value.trim();
  if (raw === '') return;
  const num = parseInt(raw, 10);
  if (isNaN(num)) { field.value = '0'; return; }
  if (num < 0) field.value = '0';
  else if (num > max) field.value = String(max);
}

document.addEventListener('DOMContentLoaded', function () {
  _init_scene();

  const toggle = document.getElementById('dailyOnlyToggle');
  if (toggle) {
    if (toggle.tagName === 'INPUT') {
      toggle.addEventListener('change', _sync_daily_only_ui);
    } else {
      toggle.addEventListener('click', () => {
        if (toggle.disabled) return;
        set_switch_on(toggle, !is_switch_on(toggle));
        _sync_daily_only_ui();
      });
    }
  }
  _sync_daily_only_ui();

  // Auto-save query counts when they change (on blur / step).
  const pcField = document.getElementById('count_pc');
  const mobileField = document.getElementById('count_mobile');
  const save_counts = () => {
    if (!window.pywebview || !pywebview.api || typeof pywebview.api.set_queries_counts !== 'function') return;
    if (pcField && mobileField) {
      const pc = parseInt(pcField.value, 10);
      const mobile = parseInt(mobileField.value, 10);
      if (!isNaN(pc) && !isNaN(mobile) && pc >= 0 && pc <= 130 && mobile >= 0 && mobile <= 99 && (pc + mobile > 0)) {
        pywebview.api.set_queries_counts(pc, mobile).then(ok => {
          if (!ok) console.error('Failed to auto-save query counts (backend returned false).');
        }).catch(err => {
          console.error('Failed to auto-save query counts:', err);
        });
      }
    }
  };
  [pcField, mobileField].forEach(f => {
    if (!f) return;
    f.addEventListener('input', () => _clamp_count_field(f));
    f.addEventListener('blur', () => {
      _clamp_count_field(f);
      save_counts();
    });
  });

  document.querySelectorAll('.ct-step').forEach(btn => {
    btn.addEventListener('click', () => {
      if (btn.disabled) return;
      const target = document.getElementById(btn.dataset.target);
      if (!target || target.disabled) return;
      const delta = parseInt(btn.dataset.delta || '0', 10);
      const max = parseInt(target.max || (target.id === 'count_mobile' ? '99' : '130'), 10);
      const cur = parseInt(target.value, 10);
      const next = Math.max(0, Math.min(max, (isNaN(cur) ? 0 : cur) + delta));
      target.value = String(next);
      save_counts();
    });
  });

  const batchToggle = document.getElementById('batchDailyTasksToggle');
  if (batchToggle) {
    const onBatchToggle = (nextVal) => {
      pywebview.api.set_batch_include_daily_tasks(Boolean(nextVal))
        .catch(err => console.error('Failed to save batch Daily tasks setting:', err));
      sync_scene_state();
    };
    if (batchToggle.tagName === 'INPUT') {
      batchToggle.addEventListener('change', () => onBatchToggle(batchToggle.checked));
    } else {
      batchToggle.addEventListener('click', () => {
        if (batchToggle.disabled) return;
        const nextVal = !is_switch_on(batchToggle);
        set_switch_on(batchToggle, nextVal);
        onBatchToggle(nextVal);
      });
    }
  }

  // Pagination arrow stones.
  const prevBtn = document.getElementById('page_prev_btn');
  const nextBtn = document.getElementById('page_next_btn');
  if (prevBtn) {
    prevBtn.addEventListener('click', () => {
      if (currentPage > 0) {
        currentPage -= 1;
        sync_scene_state();
      }
    });
  }
  if (nextBtn) {
    nextBtn.addEventListener('click', () => {
      const pageSize = (window.OuterIslandsScene && window.OuterIslandsScene.PAGE_SIZE) || 8;
      const maxPage = Math.max(0, Math.ceil(accountsCache.length / pageSize) - 1);
      if (currentPage < maxPage) {
        currentPage += 1;
        sync_scene_state();
      }
    });
  }

  // Eye switches look toward pointer across the scene stage.
  const stage = document.getElementById('scene_stage');
  const sceneWin = document.getElementById('main_scene');
  if (stage && sceneWin) {
    stage.addEventListener('mousemove', e => {
      if (!sceneInstance) return;
      const rect = sceneWin.getBoundingClientRect();
      if (!rect.width) return;
      const ratio = (e.clientX - rect.left) / rect.width;
      sceneInstance.setLookX(Math.round((ratio - 0.5) * 6));
    });
  }
  const stirMascot = () => {
    if (sceneInstance && sceneInstance.mascot && !(sceneInstance.getState && sceneInstance.getState().reducedMotion)) {
      sceneInstance.mascot.stir();
    }
  };
  for (const evName of ['pointermove', 'pointerdown', 'wheel']) {
    document.addEventListener(evName, stirMascot);
  }
  if (sceneWin) {
    const toScene = e => {
      const rect = sceneWin.getBoundingClientRect();
      return [
        ((e.clientX - rect.left) / rect.width) * 320,
        ((e.clientY - rect.top) / rect.height) * 400,
      ];
    };
    sceneWin.addEventListener('pointermove', e => {
      if (!sceneInstance || typeof sceneInstance.setPointer !== 'function') return;
      if (e.target !== sceneWin || has_open_overlay()) {
        clear_scene_pointer();
        return;
      }
      const rect = sceneWin.getBoundingClientRect();
      if (!rect.width || !rect.height) return;
      _pointerOnScene = true;
      const [sx, sy] = toScene(e);
      sync_scene_cursor(sceneInstance.setPointer(sx, sy));
    });
    sceneWin.addEventListener('pointerleave', () => {
      clear_scene_pointer();
    });
    sceneWin.addEventListener('click', e => {
      if (!sceneInstance || typeof sceneInstance.pokeAt !== 'function') return;
      if (e.target !== sceneWin || has_open_overlay()) return;
      const rect = sceneWin.getBoundingClientRect();
      if (!rect.width || !rect.height) return;
      const [sx, sy] = toScene(e);
      sceneInstance.pokeAt(sx, sy);
    });
  }

  // Chorus-plant 6-section Settings navigation (click + ArrowUp/ArrowDown).
  const settingsNav = document.getElementById('settings_nav');
  if (settingsNav) {
    const tabs = Array.from(settingsNav.querySelectorAll('button[data-sec]'));
    tabs.forEach(tab => {
      tab.addEventListener('click', () => show_settings_section(Number(tab.dataset.sec)));
      tab.addEventListener('keydown', e => {
        const cur = tabs.indexOf(tab);
        if (e.key === 'ArrowDown' || e.key === 'ArrowRight') {
          e.preventDefault();
          const next = tabs[(cur + 1) % tabs.length];
          show_settings_section(Number(next.dataset.sec));
          next.focus();
        } else if (e.key === 'ArrowUp' || e.key === 'ArrowLeft') {
          e.preventDefault();
          const prev = tabs[(cur - 1 + tabs.length) % tabs.length];
          show_settings_section(Number(prev.dataset.sec));
          prev.focus();
        }
      });
    });
  }

  // Keep Settings chibi eye canvases synced with their checkboxes & apply slab textures.
  document.querySelectorAll('#settings_modal .eye-chk input[type="checkbox"]').forEach(chk => {
    chk.addEventListener('change', sync_settings_eyes);
  });
  apply_slab_textures();
});

function enable_start_button() {
  clear_coffee_break();
  const wasSingleRun = singleRunActive;
  singleRunActive = false;
  activeRunMode = null;
  if (batchRunning) {
    set_batch_controls(true);
    return;
  }
  set_batch_controls(false);
  const btn = document.getElementById('start_btn');
  const label = btn && btn.querySelector('.btn-label');
  if (label) label.textContent = 'Start run';
  const current = accountsCache.find(a => a.id === currentAccountId);
  if (btn) btn.disabled = !(current && current.first_setup_done) || driverWarmingUp || balanceFetching;

  const batchBtn = document.getElementById('batch_run_btn');
  if (batchBtn) batchBtn.disabled = !get_control_state().canRunAll;

  // Stop button is meaningful only while a run is in progress.
  const stopBtn = document.getElementById('stop_btn');
  if (stopBtn) {
    stopBtn.disabled = true;
    const stopLabel = stopBtn.querySelector('.stop-label');
    if (stopLabel) stopLabel.textContent = 'Stop';
  }
  update_status_indicator();
  if (wasSingleRun) refresh_account_ui();
}

function stop_bot() {
  if (!window.pywebview || !pywebview.api || !pywebview.api.stop) return;
  const stopBtn = document.getElementById('stop_btn');
  const stopLabel = stopBtn && stopBtn.querySelector('.stop-label');
  const restoreStop = () => {
    const active = batchRunning || singleRunActive;
    if (stopBtn) stopBtn.disabled = !active;
    if (stopLabel) stopLabel.textContent = 'Stop';
  };
  if (stopBtn) stopBtn.disabled = true;
  if (stopLabel) stopLabel.textContent = 'Stopping…';
  clear_coffee_break();
  Promise.resolve()
    .then(() => pywebview.api.stop())
    .then(ok => {
      if (ok === false) {
        enable_start_button();
      }
    })
    .catch(err => {
      console.error('stop failed:', err);
      show_toast('Could not stop the run.', 'error');
      restoreStop();
    });
}

function update_status_indicator(forceState) {
  const dot = document.getElementById('dot');
  const text = document.getElementById('status_text');
  if (!dot || !text) return;

  dot.classList.remove('active', 'ready', 'warning');

  let state = forceState;
  if (!state) {
    if (batchRunning) state = 'executing';
    const current = accountsCache.find(a => a.id === currentAccountId);
    if (!state) {
      if (!current) state = 'empty';
      else if (!current.first_setup_done) state = 'setup';
      else state = 'ready';
    }
  }

  set_hide_browser_toggle_enabled(state !== 'executing');

  switch (state) {
    case 'executing':
      dot.classList.add('active');
      text.textContent = 'Running…';
      break;
    case 'ready':
      dot.classList.add('ready');
      text.textContent = 'Ready';
      break;
    case 'setup':
      dot.classList.add('warning');
      text.textContent = 'Setup needed';
      break;
    case 'empty':
    default:
      text.textContent = 'No account selected';
      break;
  }
}

function show_history() {
  pywebview.api.open_history_window();
}

function open_history_from_activity(event) {
  // Update notices can embed a link in the log, and users may drag-select text.
  if (event && event.target && event.target.closest('a')) return;
  const sel = window.getSelection && window.getSelection();
  if (sel && String(sel).trim().length > 0) return;
  show_history();
}

function show_stats() {
  if (!window.pywebview || !pywebview.api || !pywebview.api.open_stats_window) return;
  pywebview.api.open_stats_window();
}

/**
 * Format a points number for the compact card: thousands separators, with a
 * leading "~" when the figure is an estimate (no real balance scraped yet).
 */
function _fmt_points(value, isEstimate) {
  if (value == null || isNaN(value)) return '—';
  const sign = value > 0 && isEstimate === 'delta' ? '+' : '';
  const prefix = (isEstimate === true && value > 0) ? '~' : '';
  return prefix + sign + Number(value).toLocaleString();
}

/**
 * Toggle the compact stats card's "searching" animation. Called from Python
 * while it scrapes the real balance (at launch, or on a manual refresh).
 */
function set_stats_loading(on) {
  balanceFetching = Boolean(on);
  const card = document.getElementById('stats_card');
  if (card) card.classList.toggle('stats-loading', balanceFetching);

  // Warm-up/balance refresh used to restore only the selected-account Start
  // button, leaving Run all disabled when the initial refresh finished after
  // the account list loaded.
  set_batch_controls(batchRunning);

  // A balance scrape holds a driver on the profile → block Start meanwhile.
  const btn = document.getElementById('start_btn');
  if (!btn) return;
  const label = btn.querySelector('.btn-label');
  const txt = label ? label.textContent : '';
  if (batchRunning || singleRunActive || txt === 'Running…') return;  // a run owns the button; leave it alone
  if (balanceFetching) {
    btn.disabled = true;
    if (label) label.textContent = 'Loading…';
  } else {
    const current = accountsCache.find(a => a.id === currentAccountId);
    btn.disabled = !(current && current.first_setup_done) || driverWarmingUp;
    if (label && !driverWarmingUp) label.textContent = 'Start run';
  }
}

/**
 * Refresh the compact stats card for the current account. Called on load,
 * after switching accounts, and (from Python) at the end of every run.
 */
function refresh_stats_ui() {
  if (!window.pywebview || !pywebview.api || !pywebview.api.get_stats) return;
  const totalEl = document.getElementById('stat_total');
  const sessionEl = document.getElementById('stat_session');
  const totalLabel = document.getElementById('stat_total_label');

  pywebview.api.get_stats().then(function (stats) {
    // Drop a response that arrived after the user switched accounts, so stale
    // data can't overwrite the card for the now-active account.
    if (stats && stats.account && stats.account.id !== currentAccountId) return;
    if (!stats || !stats.derived) {
      if (totalEl) totalEl.textContent = '—';
      if (sessionEl) sessionEl.textContent = '—';
      if (totalLabel) totalLabel.textContent = 'Total points';
      return;
    }
    const d = stats.derived;
    if (totalEl) totalEl.textContent = _fmt_points(d.total_points, d.is_estimate);
    if (totalLabel) {
      totalLabel.textContent = d.is_estimate ? 'Total points (est.)' : 'Total points';
    }
    if (sessionEl) {
      // Show the real balance delta as a signed "+N"; estimates get a "~".
      const flag = d.session_is_estimate ? true : 'delta';
      sessionEl.textContent = _fmt_points(d.session_points, flag);
    }
  }).catch(function (err) {
    console.error('refresh_stats_ui failed:', err);
  });
}

function set_hide_browser_toggle_enabled(enabled) {
  const button = document.getElementById('browser_visibility_btn');
  if (!button) return;
  button.disabled = !enabled;
  button.setAttribute('aria-disabled', String(!enabled));
}

function set_browser_visibility_ui(hidden) {
  const button = document.getElementById('browser_visibility_btn');
  const label = document.getElementById('browser_visibility_label');
  const hint = document.getElementById('browser_visibility_hint');
  if (!button) return;
  const visible = !Boolean(hidden);
  button.classList.toggle('is-hidden', Boolean(hidden));
  set_switch_on(button, visible);
  button.setAttribute('aria-label', visible ? 'Browser visible' : 'Browser hidden');
  button.title = visible ? 'Browser visible' : 'Browser hidden';
  if (label) label.textContent = visible ? 'Browser visible' : 'Browser hidden';
  if (hint) hint.textContent = visible ? 'Close eye to hide during runs' : 'Open eye to watch runs';
  sync_scene_state();
}

function toggle_browser_visibility() {
  const button = document.getElementById('browser_visibility_btn');
  if (!button || button.disabled) return;
  const hidden = is_switch_on(button);
  set_browser_visibility_ui(hidden);
  pywebview.api.set_hide_browser(hidden).catch(err => {
    console.error('Failed to save browser visibility:', err);
    set_browser_visibility_ui(!hidden);
  });
}

// =========================================================================
// Account creation
// =========================================================================

async function prompt_and_create_account() {
  if (batchRunning) {
    show_toast('Account changes are disabled while the batch is running.', 'warning');
    return;
  }
  const defaultLabel = `Account ${accountsCache.length + 1}`;
  const label = await prompt_modal(
    'Add a new account',
    'Give this account a name — you can rename it later.',
    defaultLabel,
    { placeholder: defaultLabel, confirmLabel: 'Continue' }
  );
  if (label === null) return;
  if (batchRunning) {
    show_toast('Account changes are disabled while the batch is running.', 'warning');
    return;
  }
  const trimmed = String(label).trim() || defaultLabel;

  show_toast(`Opening browser for "${trimmed}". Log in, then close the window.`, 'info', { duration: 6000 });

  Promise.resolve()
    .then(() => pywebview.api.create_account(trimmed))
    .then(result => {
      if (!result || !result.ok) {
        if (result && result.error === 'bot_running') {
          show_toast('Cannot add an account while the bot is running.', 'warning');
        } else if (result && result.error === 'setup_failed') {
          show_toast('Setup cancelled — account not created.', 'warning');
        } else if (result && result.error === 'settings_unreadable') {
          show_toast('Could not read your settings, so no account was added. Try again in a moment.', 'error');
        } else {
          show_toast('Could not create account.', 'error');
        }
      } else {
        show_toast(`Account "${result.label}" is ready.`, 'success');
      }
      refresh_account_ui();
    })
    .catch(err => {
      console.error('create_account failed:', err);
      show_toast('Could not create account.', 'error');
      refresh_account_ui();
    });
}

// =========================================================================
// Accounts management modal (opens from the header button or dropdown action)
// =========================================================================

function _trap_modal_focus(backdrop, e) {
  if (e.key !== 'Tab' || !backdrop || backdrop.hidden) return;
  const focusable = Array.from(
    backdrop.querySelectorAll(
      'button:not(:disabled), [href], input:not(:disabled), select:not(:disabled), textarea:not(:disabled), [tabindex]:not([tabindex="-1"])'
    )
  ).filter(el => el.offsetParent !== null);
  if (focusable.length === 0) return;
  const first = focusable[0];
  const last = focusable[focusable.length - 1];
  if (e.shiftKey && document.activeElement === first) {
    e.preventDefault();
    last.focus();
  } else if (!e.shiftKey && document.activeElement === last) {
    e.preventDefault();
    first.focus();
  }
}

function open_accounts_modal() {
  if (batchRunning || singleRunActive) {
    show_toast('Account changes are disabled while a run is active.', 'warning');
    return;
  }
  const backdrop = document.getElementById('accounts_modal');
  if (!backdrop) return;
  _lastFocusBeforeModal = document.activeElement;
  backdrop.hidden = false;
  clear_scene_pointer();
  if (typeof render_accounts_section === 'function') {
    render_accounts_section(accountsCache);
  }
  apply_slab_textures();
  setTimeout(() => {
    const first = backdrop.querySelector('button:not(:disabled)');
    if (first) first.focus();
  }, 10);
}

function close_accounts_modal() {
  const backdrop = document.getElementById('accounts_modal');
  const wasOpen = backdrop && !backdrop.hidden;
  if (backdrop) backdrop.hidden = true;
  if (wasOpen && _lastFocusBeforeModal && typeof _lastFocusBeforeModal.focus === 'function') {
    _lastFocusBeforeModal.focus();
    _lastFocusBeforeModal = null;
  }
}

// =========================================================================
// Settings modal (general + scheduled run)
// =========================================================================

function sync_force_task_controls() {
  [
    ['forceDailyToggle', 'Force daily tasks'],
    ['forceVisualToggle', 'Force visual search'],
  ].forEach(([id, label]) => {
    const input = document.getElementById(id);
    const light = document.querySelector(`.force-task-light[for="${id}"]`);
    if (!input || !light) return;
    const enabled = Boolean(input.checked);
    light.classList.toggle('is-enabled', enabled);
    light.setAttribute('aria-label', `${label}: ${enabled ? 'on' : 'off'}`);
    light.title = `${label}: ${enabled ? 'on' : 'off'}`;
  });
}

async function save_force_task_controls() {
  const daily = document.getElementById('forceDailyToggle');
  const visual = document.getElementById('forceVisualToggle');
  return pywebview.api.set_force_tasks(
    Boolean(daily && daily.checked),
    Boolean(visual && visual.checked)
  );
}

function open_settings_modal() {
  if (batchRunning) {
    show_toast('Settings are disabled while the batch is running.', 'warning');
    return;
  }
  const backdrop = document.getElementById('settings_modal');
  if (!backdrop) return;

  const seq = ++_settingsLoadSeq;
  _settingsLoaded = false;
  _initialSchedulesById = {};
  const saveBtn = document.getElementById('settingsSave');
  if (saveBtn) saveBtn.disabled = true;
  _lastFocusBeforeModal = document.activeElement;
  backdrop.hidden = false;
  clear_scene_pointer();
  show_settings_section(currentSettingsSection);
  sync_settings_eyes();
  apply_slab_textures();
  setTimeout(() => {
    const first = backdrop.querySelector('button:not(:disabled), input:not(:disabled), select:not(:disabled)');
    if (first) first.focus();
  }, 10);

  // Ask first: while settings.json was never read, the getters return defaults.
  Promise.resolve(pywebview.api.is_settings_readable()).then(readable => {
    if (!readable) throw new Error('settings.json could not be read');
    return Promise.all([
      pywebview.api.get_all_schedules(),
      pywebview.api.get_launch_on_startup(),
      pywebview.api.get_close_to_tray(),
      pywebview.api.get_llm_config(),
      pywebview.api.get_enable_daily_tasks(),
      pywebview.api.get_enable_visual_search(),
      pywebview.api.get_force_tasks(),
      pywebview.api.get_daily_first(),
      pywebview.api.get_manual_search_delay(),
      pywebview.api.get_batch_pacing(),
      pywebview.api.get_search_profiles(),
      pywebview.api.get_behavior_options(),
    ]);
  }).then(([schedules, startup, closeToTray, llmConfig, enableDailyTasks, enableVisualSearch, forceTasks, dailyFirst, searchDelay, batchPacing, profiles, behavior]) => {
    if (seq !== _settingsLoadSeq) return;
    _initialSchedulesById = {};
    for (const item of (schedules || [])) {
      _initialSchedulesById[item.id] = JSON.stringify({
        dashboardVariant: item.dashboard_variant || 'auto',
        searchProfile: item.search_profile || 'auto',
        schedule: item.schedule || {},
      });
    }
    searchProfilesCache = Array.isArray(profiles) ? profiles : [];
    render_schedule_cards(schedules || []);

    // Start-with-Windows toggle — disable row on unsupported OS.
    const startupToggle = document.getElementById('startupToggle');
    const startupRow = startupToggle.closest('.settings-row');
    const startupHint = document.getElementById('startup_hint');
    startupToggle.checked = Boolean(startup && startup.enabled);
    if (startup && !startup.supported) {
      startupRow.classList.add('row-disabled');
      startupToggle.disabled = true;
      startupHint.textContent = 'Available on Windows and Linux only.';
    } else {
      startupRow.classList.remove('row-disabled');
      startupToggle.disabled = false;
      startupHint.textContent = "Automatically run MinecrosoftRewards in the background at each account's scheduled time.";
    }

    // Close-to-tray toggle — default to true if the API failed.
    const trayToggle = document.getElementById('closeToTrayToggle');
    if (trayToggle) {
      trayToggle.checked = closeToTray !== false;
    }

    // Task enable toggles.
    const enableDailyTasksToggle = document.getElementById('enableDailyTasksToggle');
    const enableVisualSearchToggle = document.getElementById('enableVisualSearchToggle');
    if (enableDailyTasksToggle) enableDailyTasksToggle.checked = Boolean(enableDailyTasks);
    if (enableVisualSearchToggle) enableVisualSearchToggle.checked = Boolean(enableVisualSearch);

    // Force toggles — default to off if the API failed.
    const force = forceTasks || {};
    const forceDailyToggle = document.getElementById('forceDailyToggle');
    const forceVisualToggle = document.getElementById('forceVisualToggle');
    if (forceDailyToggle) forceDailyToggle.checked = Boolean(force.force_daily_tasks);
    if (forceVisualToggle) forceVisualToggle.checked = Boolean(force.force_visual_search);
    sync_force_task_controls();

    // Manual search pace — fall back to the backend default range.
    const delay = searchDelay || {};
    const delayMin = document.getElementById('searchDelayMin');
    const delayMax = document.getElementById('searchDelayMax');
    if (delayMin) delayMin.value = Number.isFinite(delay.minimum) ? delay.minimum : 4;
    if (delayMax) delayMax.value = Number.isFinite(delay.maximum) ? delay.maximum : 10;

    // Random pauses default on, the debug cursor off, if the API failed.
    const behaviorOptions = behavior || {};
    const randomPausesToggle = document.getElementById('randomPausesToggle');
    if (randomPausesToggle) randomPausesToggle.checked = behaviorOptions.random_search_pauses !== false;
    const showCursorToggle = document.getElementById('showCursorToggle');
    if (showCursorToggle) showCursorToggle.checked = Boolean(behaviorOptions.show_cursor);

    // Run all accounts pacing — fall back to the backend defaults.
    load_batch_pacing_fields(batchPacing || {});

    // Daily Set ordering — default to searches-first if the API failed.
    const dailyFirstToggle = document.getElementById('dailyFirstToggle');
    if (dailyFirstToggle) dailyFirstToggle.checked = Boolean(dailyFirst);

    // LLM search-term generation.
    const cfg = llmConfig || {};
    const llmToggle = document.getElementById('llmToggle');
    const providerSel = document.getElementById('llmProvider');
    const modelInput = document.getElementById('llmModel');
    const keyInput = document.getElementById('llmApiKey');
    const localeInput = document.getElementById('llmLocale');
    const localeHint = document.getElementById('llm_locale_hint');
    if (llmToggle) llmToggle.checked = Boolean(cfg.use_llm_queries);
    if (providerSel && cfg.llm_provider) providerSel.value = cfg.llm_provider;
    if (modelInput) modelInput.value = cfg.llm_model || '';
    if (keyInput) keyInput.value = cfg.llm_api_key || '';
    const baseUrlInput = document.getElementById('llmBaseUrl');
    if (baseUrlInput) baseUrlInput.value = cfg.llm_base_url || '';
    if (localeInput) localeInput.value = cfg.search_locale || 'auto';
    if (localeHint) {
      const eff = cfg.effective_locale || 'en-US';
      localeHint.textContent =
        `Detected language: ${eff}. Leave "auto" to follow your system, or enter a locale like fr-FR.`;
    }
    apply_llm_field_state();
    sync_settings_eyes();
    apply_slab_textures();
    _settingsLoaded = true;
    if (saveBtn) saveBtn.disabled = false;
  }).catch(err => {
    if (seq !== _settingsLoadSeq) return;
    _settingsLoaded = false;
    if (saveBtn) saveBtn.disabled = true;
    console.error('Failed to load settings:', err);
    show_toast('Could not load settings. Close this window and open it again.', 'error');
  });
}

function close_settings_modal() {
  const backdrop = document.getElementById('settings_modal');
  const wasOpen = backdrop && !backdrop.hidden;
  if (backdrop) backdrop.hidden = true;
  if (wasOpen && _lastFocusBeforeModal && typeof _lastFocusBeforeModal.focus === 'function') {
    _lastFocusBeforeModal.focus();
    _lastFocusBeforeModal = null;
  }
}

// Run all accounts pacing. Defaults mirror src/batch_pacing.py.
const BATCH_PACING_DEFAULTS = {
  enabled: true,
  shuffle_accounts: true,
  randomize_phase_order: true,
  account_gap_min: 4,
  account_gap_max: 15,
  phase_gap_min: 30,
  phase_gap_max: 180,
  count_variance: 15,
};

const BATCH_PACING_NUMBER_FIELDS = {
  account_gap_min: 'batchGapMin',
  account_gap_max: 'batchGapMax',
  phase_gap_min: 'batchPhaseGapMin',
  phase_gap_max: 'batchPhaseGapMax',
  count_variance: 'batchCountVariance',
};

const BATCH_PACING_TOGGLES = {
  enabled: 'batchPacingToggle',
  shuffle_accounts: 'batchShuffleToggle',
  randomize_phase_order: 'batchPhaseOrderToggle',
};

function load_batch_pacing_fields(pacing) {
  for (const [key, id] of Object.entries(BATCH_PACING_TOGGLES)) {
    const toggle = document.getElementById(id);
    if (toggle) toggle.checked = typeof pacing[key] === 'boolean' ? pacing[key] : BATCH_PACING_DEFAULTS[key];
  }
  for (const [key, id] of Object.entries(BATCH_PACING_NUMBER_FIELDS)) {
    const field = document.getElementById(id);
    if (field) field.value = Number.isFinite(pacing[key]) ? pacing[key] : BATCH_PACING_DEFAULTS[key];
  }
  apply_batch_pacing_state();
}

// Returns the pacing payload, or a warning message when a value is invalid.
function read_batch_pacing_fields() {
  const pacing = {};
  for (const [key, id] of Object.entries(BATCH_PACING_TOGGLES)) {
    pacing[key] = Boolean(document.getElementById(id).checked);
  }
  for (const [key, id] of Object.entries(BATCH_PACING_NUMBER_FIELDS)) {
    pacing[key] = parseFloat(document.getElementById(id).value);
  }
  // Skip validation of disabled numeric fields when pacing is off.
  if (!pacing.enabled) {
    return { pacing: { enabled: false } };
  }

  const inRange = (value, max) => Number.isFinite(value) && value >= 0 && value <= max;
  if (!inRange(pacing.account_gap_min, 240)) {
    return { error: 'Pause between accounts must be 0–240 minutes, with minimum ≤ maximum.', fieldId: 'batchGapMin' };
  }
  if (!inRange(pacing.account_gap_max, 240) || pacing.account_gap_min > pacing.account_gap_max) {
    return { error: 'Pause between accounts must be 0–240 minutes, with minimum ≤ maximum.', fieldId: 'batchGapMax' };
  }
  if (!inRange(pacing.phase_gap_min, 1800)) {
    return { error: 'Pause between PC and Mobile must be 0–1800 s, with minimum ≤ maximum.', fieldId: 'batchPhaseGapMin' };
  }
  if (!inRange(pacing.phase_gap_max, 1800) || pacing.phase_gap_min > pacing.phase_gap_max) {
    return { error: 'Pause between PC and Mobile must be 0–1800 s, with minimum ≤ maximum.', fieldId: 'batchPhaseGapMax' };
  }
  if (!Number.isInteger(pacing.count_variance) || !inRange(pacing.count_variance, 50)) {
    return { error: 'Extra searches must be a whole number from 0 to 50 %.', fieldId: 'batchCountVariance' };
  }
  return { pacing: pacing };
}

function apply_batch_pacing_state() {
  const toggle = document.getElementById('batchPacingToggle');
  const fields = document.getElementById('batch_pacing_fields');
  if (!fields) return;
  const enabled = Boolean(toggle && toggle.checked);
  fields.classList.toggle('dim', !enabled);
  fields.querySelectorAll('input').forEach(input => { input.disabled = !enabled; });
}

// Dim + disable the LLM config fields when the feature is toggled off.
function apply_llm_field_state() {
  const toggle = document.getElementById('llmToggle');
  const fields = document.getElementById('llm_fields');
  if (!fields) return;
  const enabled = Boolean(toggle && toggle.checked);
  fields.classList.toggle('dim', !enabled);
  fields.querySelectorAll('input, select, button').forEach(el => {
    el.disabled = !enabled;
  });
  apply_llm_provider_state();
}

// The Base URL field only applies to self-hosted / OpenAI-compatible endpoints.
function apply_llm_provider_state() {
  const providerSel = document.getElementById('llmProvider');
  const baseUrlField = document.getElementById('llm_base_url_field');
  if (!providerSel || !baseUrlField) return;
  baseUrlField.hidden = providerSel.value !== 'openai-compatible';
}

function open_background_logs() {
  if (!window.pywebview || !pywebview.api || !pywebview.api.open_background_logs_window) return;
  pywebview.api.open_background_logs_window();
}

// Search profiles from assets/search_profiles.json, loaded with the Settings modal.
let searchProfilesCache = [];

// Per-account "Search interests" dropdown. Notes which other accounts already
// use each profile, since separate profiles keep accounts from looking alike.
function make_search_profile_field(item, schedules) {
  const current = item.search_profile || 'auto';
  const usedBy = {};
  for (const other of schedules) {
    if (other.id === item.id || !other.search_profile) continue;
    (usedBy[other.search_profile] = usedBy[other.search_profile] || []).push(other.label);
  }

  const options = [{ value: 'auto', label: 'Automatic (one no other account uses)' }];
  for (const profile of searchProfilesCache) {
    const others = usedBy[profile.id];
    const note = others ? ` (also ${others.join(', ')})` : '';
    options.push({ value: profile.id, label: `${profile.name}${note}` });
  }
  options.push({ value: 'random', label: 'Random mix (no profile)' });
  if (!options.some(opt => opt.value === current)) {
    options.unshift({ value: current, label: `${current} (missing)` });
  }

  const field = make_select_field('Search interests', 'schedule-search-profile', current, options);
  const hint = document.createElement('p');
  hint.className = 'form-hint';
  const select = field.querySelector('select');
  const describe = () => {
    const profile = searchProfilesCache.find(p => p.id === select.value);
    if (profile) hint.textContent = profile.summary;
    else if (select.value === 'random') hint.textContent = 'Random queries from the built-in list, as before.';
    else hint.textContent = 'A profile is picked on the next run and kept from then on.';
  };
  select.addEventListener('change', describe);
  describe();
  field.appendChild(hint);
  return field;
}

function render_schedule_cards(schedules) {
  const container = document.getElementById('schedule_accounts_list');
  const empty = document.getElementById('schedule_empty');
  if (!container || !empty) return;

  container.innerHTML = '';

  if (!schedules || schedules.length === 0) {
    container.hidden = true;
    empty.hidden = false;
    return;
  }
  container.hidden = false;
  empty.hidden = true;

  for (const item of schedules) {
    const card = build_schedule_card(item, schedules);
    container.appendChild(card);
  }
}

function format_schedule_summary(item, sched, enabled) {
  if (item && item.unreadable) return 'Account data could not be read';
  const prefix = item.first_setup_done ? '' : 'Setup pending · ';
  if (!enabled) return prefix + 'Schedule off';
  const pc = Number.isFinite(sched.queries_pc) ? sched.queries_pc : 30;
  const mobile = Number.isFinite(sched.queries_mobile) ? sched.queries_mobile : 20;
  const time = (sched.run_time && /^\d{2}:\d{2}$/.test(sched.run_time)) ? sched.run_time : '09:00';
  if (sched.advancedScheduling) {
    const dur = Number.isFinite(sched.runDuration) ? sched.runDuration : 3;
    const qph = Number.isFinite(sched.queriesPerHour) ? sched.queriesPerHour : 10;
    return `${prefix}${time} · PC ${pc} / Mobile ${mobile} · ${dur}h @ ${qph}/h`;
  }
  return `${prefix}${time} · PC ${pc} / Mobile ${mobile}`;
}

function build_schedule_card(item, allSchedules) {
  const acc = { id: item.id, label: item.label };
  const isUnreadable = Boolean(item.unreadable);
  const sched = item.schedule || {};

  const card = document.createElement('div');
  card.className =
    'schedule-card' +
    (isUnreadable ? ' unreadable disabled' : (sched.enabled ? '' : ' disabled'));
  card.dataset.id = item.id;
  if (isUnreadable) card.dataset.unreadable = 'true';

  // Header: accordion trigger (avatar + info + chevron) + enable toggle.
  const header = document.createElement('div');
  header.className = 'schedule-card-header';

  const trigger = document.createElement('button');
  trigger.type = 'button';
  trigger.className = 'schedule-card-trigger';
  trigger.setAttribute('aria-expanded', 'false');

  trigger.appendChild(_make_account_gem(item));

  const title = document.createElement('div');
  title.className = 'schedule-card-title';
  const name = document.createElement('div');
  name.className = 'schedule-card-name';
  name.textContent = acc.label;
  const status = document.createElement('div');
  status.className = 'schedule-card-status';
  status.textContent = format_schedule_summary(item, sched, Boolean(sched.enabled));
  title.appendChild(name);
  title.appendChild(status);
  trigger.appendChild(title);

  const chev = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  chev.setAttribute('class', 'schedule-card-chev');
  chev.setAttribute('width', '14');
  chev.setAttribute('height', '14');
  chev.setAttribute('viewBox', '0 0 24 24');
  chev.setAttribute('fill', 'none');
  chev.setAttribute('stroke', 'currentColor');
  chev.setAttribute('stroke-width', '2');
  chev.setAttribute('stroke-linecap', 'round');
  chev.setAttribute('stroke-linejoin', 'round');
  chev.innerHTML = '<polyline points="6 9 12 15 18 9"></polyline>';
  trigger.appendChild(chev);

  header.appendChild(trigger);

  const schedEye = _make_eye_checkbox(
    'schedule-enabled',
    Boolean(sched.enabled),
    'Enable schedule for ' + acc.label,
    'Enable schedule'
  );
  const toggleInput = schedEye.input;
  header.appendChild(schedEye.wrap);

  card.appendChild(header);

  // Body (collapsed by default via CSS).
  const body = document.createElement('div');
  body.className = 'schedule-card-body';

  // Dashboard variant row (applies to any run, not just scheduled ones):
  // which Microsoft Rewards dashboard this account uses for the Daily Set.
  const DASHBOARD_VARIANTS = ['auto', 'legacy', 'new'];
  const dashDefault = DASHBOARD_VARIANTS.includes(item.dashboard_variant)
    ? item.dashboard_variant : 'auto';
  body.appendChild(make_select_field('Rewards dashboard', 'schedule-dashboard', dashDefault, [
    { value: 'auto', label: 'Auto (detect)' },
    { value: 'legacy', label: 'Legacy' },
    { value: 'new', label: 'New' },
  ]));

  // Search interests (applies to every run of this account).
  body.appendChild(make_search_profile_field(item, allSchedules || []));

  // Advanced scheduling sub-toggle row (eye switch).
  const advRow = document.createElement('div');
  advRow.className = 'sched-adv-row set-row';
  const advText = document.createElement('div');
  const advTitle = document.createElement('b');
  advTitle.className = 'sched-adv-label';
  advTitle.textContent = 'Advanced scheduling';
  const advHint = document.createElement('small');
  advHint.textContent = 'Spreads the searches over several hours.';
  advText.appendChild(advTitle);
  advText.appendChild(advHint);
  const advEye = _make_eye_checkbox(
    'schedule-advanced',
    Boolean(sched.advancedScheduling),
    'Advanced scheduling for ' + acc.label,
    'Advanced scheduling'
  );
  const advInput = advEye.input;
  advRow.appendChild(advText);
  advRow.appendChild(advEye.wrap);
  body.appendChild(advRow);

  // PC + Mobile row.
  const rowPcMobile = document.createElement('div');
  rowPcMobile.className = 'form-grid-2';
  const pcDefault = sched.queries_pc != null ? sched.queries_pc : 30;
  const mobileDefault = sched.queries_mobile != null ? sched.queries_mobile : 20;
  rowPcMobile.appendChild(make_form_field('PC queries', 'number', 'schedule-queries-pc', pcDefault, { min: 0, max: 130 }));
  rowPcMobile.appendChild(make_form_field('Mobile queries', 'number', 'schedule-queries-mobile', mobileDefault, { min: 0, max: 99 }));
  body.appendChild(rowPcMobile);

  // Daily fire time row — when the OS-level scheduled task triggers for
  // this account. Only effective when the global Start-with-Windows
  // toggle is on AND this account's schedule is enabled.
  const timeDefault = (sched.run_time && /^\d{2}:\d{2}$/.test(sched.run_time)) ? sched.run_time : '09:00';
  body.appendChild(make_form_field('Daily run time', 'time', 'schedule-run-time', timeDefault, {}));

  // Duration + qph row (only meaningful when advancedScheduling is on).
  const rowAdv = document.createElement('div');
  rowAdv.className = 'form-grid-2 sched-adv-fields';
  const durDefault = sched.runDuration != null ? sched.runDuration : 3;
  const qphDefault = sched.queriesPerHour != null ? sched.queriesPerHour : 10;
  rowAdv.appendChild(make_form_field('Run duration (h)', 'number', 'schedule-run-duration', durDefault, { min: 1, max: 24 }));
  rowAdv.appendChild(make_form_field('Queries / hour', 'number', 'schedule-queries-per-hour', qphDefault, { min: 1, max: 99 }));
  if (!advInput.checked) rowAdv.classList.add('dim');
  body.appendChild(rowAdv);

  card.appendChild(body);

  // Accordion expand/collapse on trigger click — one open at a time.
  trigger.addEventListener('click', () => {
    const wasExpanded = card.classList.contains('expanded');
    const container = document.getElementById('schedule_accounts_list');
    if (container) {
      container.querySelectorAll('.schedule-card.expanded').forEach(other => {
        other.classList.remove('expanded');
        const otherTrig = other.querySelector('.schedule-card-trigger');
        if (otherTrig) otherTrig.setAttribute('aria-expanded', 'false');
      });
    }
    if (!wasExpanded) {
      card.classList.add('expanded');
      trigger.setAttribute('aria-expanded', 'true');
      // Bring the freshly-expanded card into view inside its scrollable
      // container so its body fields aren't clipped when there are many
      // accounts. Wait for the max-height transition to start so we know
      // the final layout height.
      setTimeout(() => {
        try {
          card.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
        } catch (_) { /* older webview engines */ }
      }, 240);
    }
  });

  // Live summary refresh whenever a field changes.
  const refreshSummary = () => {
    const liveSched = {
      advancedScheduling: advInput.checked,
      queries_pc: parseInt(card.querySelector('.schedule-queries-pc').value, 10),
      queries_mobile: parseInt(card.querySelector('.schedule-queries-mobile').value, 10),
      runDuration: parseInt(card.querySelector('.schedule-run-duration').value, 10),
      queriesPerHour: parseInt(card.querySelector('.schedule-queries-per-hour').value, 10),
      run_time: card.querySelector('.schedule-run-time').value,
    };
    status.textContent = format_schedule_summary(item, liveSched, toggleInput.checked);
  };

  toggleInput.addEventListener('change', () => {
    card.classList.toggle('disabled', !toggleInput.checked);
    sync_settings_eyes();
    refreshSummary();
  });
  advInput.addEventListener('change', () => {
    rowAdv.classList.toggle('dim', !advInput.checked);
    sync_settings_eyes();
    refreshSummary();
  });
  body.querySelectorAll('input[type="number"], input[type="time"]').forEach(f => {
    f.addEventListener('input', refreshSummary);
  });

  if (isUnreadable) {
    card.querySelectorAll('button, input, select').forEach(el => {
      el.disabled = true;
    });
  }

  return card;
}

let _fieldIdSeq = 0;

function make_select_field(labelText, className, value, options) {
  const wrap = document.createElement('div');
  wrap.className = 'form-field';
  const fieldId = `ar_field_${++_fieldIdSeq}`;

  const label = document.createElement('label');
  label.textContent = labelText;
  label.htmlFor = fieldId;
  wrap.appendChild(label);

  const select = document.createElement('select');
  select.id = fieldId;
  select.className = className;
  options.forEach(opt => {
    const o = document.createElement('option');
    o.value = opt.value;
    o.textContent = opt.label;
    if (opt.value === value) o.selected = true;
    select.appendChild(o);
  });
  wrap.appendChild(select);

  return wrap;
}

function make_form_field(labelText, inputType, className, value, opts) {
  const wrap = document.createElement('div');
  wrap.className = 'form-field';
  const fieldId = `ar_field_${++_fieldIdSeq}`;

  const label = document.createElement('label');
  label.textContent = labelText;
  label.htmlFor = fieldId;
  wrap.appendChild(label);

  const input = document.createElement('input');
  input.id = fieldId;
  input.type = inputType;
  input.className = className;
  input.value = value;
  if (opts) {
    if (opts.min !== undefined) input.min = opts.min;
    if (opts.max !== undefined) input.max = opts.max;
  }
  wrap.appendChild(input);

  return wrap;
}

async function save_settings() {
  if (!_settingsLoaded) {
    show_toast('Settings are not loaded yet.', 'warning');
    return;
  }
  const cards = Array.from(document.querySelectorAll('#schedule_accounts_list .schedule-card'));
  const closeToTrayWanted = document.getElementById('closeToTrayToggle').checked;
  const startupWanted = document.getElementById('startupToggle').checked;

  const focusInvalid = (secIdx, el, cardEl) => {
    show_settings_section(secIdx);
    if (cardEl && !cardEl.classList.contains('expanded')) {
      cardEl.classList.add('expanded');
      const trig = cardEl.querySelector('.schedule-card-trigger');
      if (trig) trig.setAttribute('aria-expanded', 'true');
    }
    if (el && typeof el.focus === 'function') {
      setTimeout(() => el.focus(), 10);
    }
  };

  // Validate + collect payloads per account.
  const payloads = [];
  for (const card of cards) {
    if (card.dataset.unreadable === 'true') continue;
    const id = card.dataset.id;
    const enabled = card.querySelector('.schedule-enabled').checked;
    const advancedScheduling = card.querySelector('.schedule-advanced').checked;
    const pcEl = card.querySelector('.schedule-queries-pc');
    const mobileEl = card.querySelector('.schedule-queries-mobile');
    const durEl = card.querySelector('.schedule-run-duration');
    const qphEl = card.querySelector('.schedule-queries-per-hour');
    const timeEl = card.querySelector('.schedule-run-time');
    const pc = parseInt(pcEl.value, 10);
    const mobile = parseInt(mobileEl.value, 10);
    const runDuration = parseInt(durEl.value, 10);
    const queriesPerHour = parseInt(qphEl.value, 10);
    const runTime = timeEl.value;
    const dashEl = card.querySelector('.schedule-dashboard');
    const dashboardVariant = dashEl && ['auto', 'legacy', 'new'].includes(dashEl.value)
      ? dashEl.value : 'auto';
    const profileEl = card.querySelector('.schedule-search-profile');
    const searchProfile = profileEl ? profileEl.value : '';

    if (enabled) {
      if (isNaN(pc) || pc < 0 || pc > 130) {
        focusInvalid(5, pcEl, card);
        show_toast('PC queries must be between 0 and 130.', 'warning');
        return;
      }
      if (isNaN(mobile) || mobile < 0 || mobile > 99) {
        focusInvalid(5, mobileEl, card);
        show_toast('Mobile queries must be between 0 and 99.', 'warning');
        return;
      }
      if ((pc || 0) + (mobile || 0) === 0) {
        focusInvalid(5, pcEl, card);
        show_toast('Set at least one of PC or Mobile queries above 0.', 'warning');
        return;
      }
      if (!/^([01]\d|2[0-3]):[0-5]\d$/.test(runTime || '')) {
        focusInvalid(5, timeEl, card);
        show_toast('Daily run time must be a valid HH:MM value.', 'warning');
        return;
      }
      if (advancedScheduling) {
        if (isNaN(runDuration) || runDuration < 1 || runDuration > 24) {
          focusInvalid(5, durEl, card);
          show_toast('Run duration must be between 1 and 24 hours.', 'warning');
          return;
        }
        if (isNaN(queriesPerHour) || queriesPerHour < 1 || queriesPerHour > 99) {
          focusInvalid(5, qphEl, card);
          show_toast('Queries per hour must be between 1 and 99.', 'warning');
          return;
        }
      }
    }

    payloads.push({
      id: id,
      dashboardVariant: dashboardVariant,
      searchProfile: searchProfile,
      payload: {
        enabled: enabled,
        advancedScheduling: advancedScheduling,
        queries_pc: isNaN(pc) ? 30 : pc,
        queries_mobile: isNaN(mobile) ? 20 : mobile,
        runDuration: isNaN(runDuration) ? 3 : runDuration,
        queriesPerHour: isNaN(queriesPerHour) ? 10 : queriesPerHour,
        run_time: /^([01]\d|2[0-3]):[0-5]\d$/.test(runTime || '') ? runTime : '09:00',
      },
    });
  }

  // Manual search pace (seconds). Mirrors the backend's bounds.
  const delayMinEl = document.getElementById('searchDelayMin');
  const delayMaxEl = document.getElementById('searchDelayMax');
  const delayMinValue = parseFloat(delayMinEl.value);
  const delayMaxValue = parseFloat(delayMaxEl.value);
  if (!Number.isFinite(delayMinValue) || !Number.isFinite(delayMaxValue)
      || delayMinValue < 0 || delayMaxValue > 1800 || delayMinValue > delayMaxValue) {
    focusInvalid(2, delayMinEl);
    show_toast('Search delay must be 0–1800 s, with minimum ≤ maximum.', 'warning');
    return;
  }

  const batchPacing = read_batch_pacing_fields();
  if (batchPacing.error) {
    focusInvalid(3, document.getElementById(batchPacing.fieldId || 'batchGapMin'));
    show_toast(batchPacing.error, 'warning');
    return;
  }

  const providerValue = document.getElementById('llmProvider').value;
  const baseUrlEl = document.getElementById('llmBaseUrl');
  const modelEl = document.getElementById('llmModel');
  const baseUrlValue = baseUrlEl.value.trim();
  const llmEnabled = Boolean(document.getElementById('llmToggle').checked);
  if (llmEnabled && providerValue === 'openai-compatible' && !/^https?:\/\/\S+$/i.test(baseUrlValue)) {
    focusInvalid(4, baseUrlEl);
    show_toast('Enter the Base URL of your OpenAI-compatible endpoint (http:// or https://).', 'warning');
    return;
  }
  if (llmEnabled && providerValue === 'openai-compatible'
      && !modelEl.value.trim()) {
    focusInvalid(4, modelEl);
    show_toast('OpenAI-compatible endpoints need a model name.', 'warning');
    return;
  }

  const failed = [];
  const runSave = async (name, fn) => {
    try {
      const ok = await fn();
      if (ok === false) failed.push(name);
    } catch (err) {
      console.error(`save_settings (${name}) failed:`, err);
      failed.push(name);
    }
  };

  const changedDash = payloads.filter(p => {
    const prevRaw = _initialSchedulesById[p.id];
    if (!prevRaw) return true;
    return (JSON.parse(prevRaw).dashboardVariant || 'auto') !== p.dashboardVariant;
  });
  if (changedDash.length > 0) {
    await runSave('dashboard', async () => {
      const results = await Promise.all(changedDash.map(p =>
        pywebview.api.set_dashboard_variant(p.id, p.dashboardVariant)
      ));
      return !results.some(ok => ok === false);
    });
  }

  const changedProfiles = payloads.filter(p => {
    if (!p.searchProfile) return false;
    const prevRaw = _initialSchedulesById[p.id];
    if (!prevRaw) return true;
    return (JSON.parse(prevRaw).searchProfile || 'auto') !== p.searchProfile;
  });
  if (changedProfiles.length > 0) {
    await runSave('search interests', async () => {
      const results = await Promise.all(changedProfiles.map(p =>
        pywebview.api.set_search_profile(p.id, p.searchProfile)
      ));
      return !results.some(ok => ok === false);
    });
  }

  const enableDailyTasksEl = document.getElementById('enableDailyTasksToggle');
  const enableVisualSearchEl = document.getElementById('enableVisualSearchToggle');
  await runSave('Daily tasks', () => pywebview.api.set_enable_daily_tasks(
    Boolean(enableDailyTasksEl && enableDailyTasksEl.checked)
  ));
  await runSave('Visual search', () => pywebview.api.set_enable_visual_search(
    Boolean(enableVisualSearchEl && enableVisualSearchEl.checked)
  ));

  // Persist the force toggles together with Save so Cancel reverts them.
  await runSave('force options', () => save_force_task_controls());

  const dailyFirstEl = document.getElementById('dailyFirstToggle');
  await runSave('Daily Set order', () => pywebview.api.set_daily_first(
    Boolean(dailyFirstEl && dailyFirstEl.checked)
  ));

  await runSave('LLM settings', () => pywebview.api.set_llm_config(
    llmEnabled,
    providerValue,
    document.getElementById('llmModel').value,
    document.getElementById('llmApiKey').value,
    document.getElementById('llmLocale').value,
    baseUrlValue
  ));

  await runSave('search delay', () => pywebview.api.set_manual_search_delay(delayMinValue, delayMaxValue));
  await runSave('search behavior', () => pywebview.api.set_behavior_options(
    Boolean(document.getElementById('randomPausesToggle').checked),
    Boolean(document.getElementById('showCursorToggle').checked)
  ));
  await runSave('batch pacing', () => pywebview.api.set_batch_pacing(batchPacing.pacing));

  // Only send set_schedule for accounts whose schedule fields really changed.
  const changedPayloads = payloads.filter(p => {
    const prevRaw = _initialSchedulesById[p.id];
    if (!prevRaw) return true;
    const prev = JSON.parse(prevRaw).schedule || {};
    const cur = p.payload;
    return Boolean(prev.enabled) !== Boolean(cur.enabled)
      || Boolean(prev.advancedScheduling) !== Boolean(cur.advancedScheduling)
      || Number(prev.queries_pc) !== Number(cur.queries_pc)
      || Number(prev.queries_mobile) !== Number(cur.queries_mobile)
      || Number(prev.runDuration) !== Number(cur.runDuration)
      || Number(prev.queriesPerHour) !== Number(cur.queriesPerHour)
      || String(prev.run_time || '09:00') !== String(cur.run_time);
  });
  if (changedPayloads.length > 0) {
    await runSave('schedules', async () => {
      const scheduleResults = await Promise.all(
        changedPayloads.map(p => pywebview.api.set_schedule(p.id, p.payload))
      );
      return !scheduleResults.some(ok => !ok);
    });
  }

  await runSave('startup', async () => {
    const startupInfo = await pywebview.api.get_launch_on_startup();
    if (startupInfo && startupInfo.supported && startupInfo.enabled !== startupWanted) {
      return pywebview.api.set_launch_on_startup(startupWanted);
    }
    return true;
  });

  await runSave('close to tray', () => pywebview.api.set_close_to_tray(closeToTrayWanted));

  if (failed.length > 0) {
    show_toast(`Could not save: ${failed.join(', ')}.`, 'error');
    return;
  }
  show_toast('Settings saved.', 'success');
  close_settings_modal();
}

// =========================================================================
// Master UI refresh
// =========================================================================

function refresh_account_ui() {
  if (!window.pywebview || !pywebview.api) return;

  pywebview.api.list_accounts().then(accounts => {
    accountsCache = Array.isArray(accounts) ? accounts : [];
    currentAccountId = null;
    for (const acc of accountsCache) {
      if (acc.is_current) { currentAccountId = acc.id; break; }
    }

    _lastKnownDate = local_iso_date();
    _follow_active_page();
    sync_scene_state();

    // Empty state overlay.
    const emptyState = document.getElementById('empty_state');
    if (accountsCache.length === 0) {
      emptyState.hidden = false;
      clear_scene_pointer();
    } else {
      emptyState.hidden = true;
    }

    // Start button.
    const startBtn = document.getElementById('start_btn');
    const busy = driverWarmingUp || balanceFetching;
    const controls = get_control_state();
    const label = startBtn.querySelector('.btn-label');
    if (!batchRunning && (!label || label.textContent === 'Start run' || label.textContent === 'Loading…')) {
      startBtn.disabled = !controls.canStartSelected;
      if (label) label.textContent = busy ? 'Loading…' : 'Start run';
    }

    const batchBtn = document.getElementById('batch_run_btn');
    if (batchBtn && !batchRunning) {
      batchBtn.disabled = !controls.canRunAll;
    }

    update_status_indicator();

    // Stats are per-account — refresh the compact card for the new selection.
    refresh_stats_ui();

    // Re-render the accounts management modal list if open.
    if (typeof render_accounts_section === 'function') {
      render_accounts_section(accountsCache);
    }
  }).catch(err => {
    console.error('refresh_account_ui failed:', err);
  });
}

// =========================================================================
// Driver warmup loader
// =========================================================================

let loaderInterval;

function start_loader() {
  clearInterval(loaderInterval);

  // Block Start until the warmup finishes.
  driverWarmingUp = true;
  // The account list may resolve before or after warm-up. Rendering both
  // dispatch actions from the same state prevents a stale batch button.
  set_batch_controls(batchRunning);
  const startBtn = document.getElementById('start_btn');
  if (startBtn) {
    startBtn.disabled = true;
    const label = startBtn.querySelector('.btn-label');
    if (label && (label.textContent === 'Start run' || label.textContent === 'Loading…')) {
      label.textContent = 'Loading…';
    }
  }

  const tryShowLoader = () => {
    pywebview.api.check_driver_status().then(isLoading => {
      if (isLoading === true && !document.getElementById('inline_loader')) {
        const logDiv = document.getElementById('log_area');
        const loader = document.createElement('div');
        loader.id = 'inline_loader';
        loader.className = 'loader-line';
        loader.innerHTML = '<span class="spinner"></span><span>Preparing the browser driver…</span>';
        logDiv.appendChild(loader);
        logDiv.scrollTop = logDiv.scrollHeight;
      }
      if (isLoading === false) stop_loader();
    }).catch(err => {
      console.error('Failed to check driver status:', err);
      stop_loader();
    });
  };

  tryShowLoader();
  loaderInterval = setInterval(tryShowLoader, 500);
}

function stop_loader() {
  clearInterval(loaderInterval);
  driverWarmingUp = false;

  const inline = document.getElementById('inline_loader');
  if (inline) inline.remove();

  const startBtn = document.getElementById('start_btn');
  const current = accountsCache.find(a => a.id === currentAccountId);
  if (startBtn) {
    const label = startBtn.querySelector('.btn-label');
    const txt = label ? label.textContent : startBtn.textContent;
    if (txt === 'Start run' || txt === 'Loading…') {
      startBtn.disabled = !(current && current.first_setup_done);
      if (label) label.textContent = 'Start run';
    }
  }
  set_batch_controls(batchRunning);
  update_status_indicator();
}

// =========================================================================
// Boot
// =========================================================================

document.addEventListener('DOMContentLoaded', function() {
  const browserVisibility = document.getElementById('browser_visibility_btn');
  if (browserVisibility) browserVisibility.addEventListener('click', toggle_browser_visibility);

  // Empty-state CTA.
  const cta = document.getElementById('empty_cta');
  if (cta) cta.addEventListener('click', prompt_and_create_account);

  // Escape closes the topmost open modal; Tab traps inside modals.
  document.addEventListener('keydown', (e) => {
    const appModal = document.getElementById('app_modal');
    const settingsModalEl = document.getElementById('settings_modal');
    const accountsModalEl = document.getElementById('accounts_modal');
    if (e.key === 'Tab') {
      if (appModal && !appModal.hidden) _trap_modal_focus(appModal, e);
      else if (settingsModalEl && !settingsModalEl.hidden) _trap_modal_focus(settingsModalEl, e);
      else if (accountsModalEl && !accountsModalEl.hidden) _trap_modal_focus(accountsModalEl, e);
      return;
    }
    if (e.key === 'Escape') {
      if (appModal && !appModal.hidden) close_modal(null);
      else if (settingsModalEl && !settingsModalEl.hidden) close_settings_modal();
      else if (accountsModalEl && !accountsModalEl.hidden) close_accounts_modal();
    }
  });

  // Project link in Settings -> General opens in external browser.
  const githubLink = document.getElementById('githubLink');
  if (githubLink) {
    githubLink.addEventListener('click', (e) => {
      e.preventDefault();
      if (window.pywebview && pywebview.api && typeof pywebview.api.open_link === 'function') {
        pywebview.api.open_link(githubLink.href);
      }
    });
  }

  // Detect local midnight rollover while app stays open in tray/window.
  document.addEventListener('visibilitychange', () => {
    if (!document.hidden) check_date_rollover();
  });
  window.setInterval(() => check_date_rollover(), 60000);

  // Header "manage accounts" button.
  const manageBtn = document.getElementById('manageBtn');
  if (manageBtn) manageBtn.addEventListener('click', open_accounts_modal);

  // Header settings button.
  const settingsBtn = document.getElementById('settingsBtn');
  if (settingsBtn) settingsBtn.addEventListener('click', open_settings_modal);

  // Settings modal close + save.
  const settingsClose = document.getElementById('settingsModalClose');
  if (settingsClose) settingsClose.addEventListener('click', close_settings_modal);
  const settingsCancel = document.getElementById('settingsCancel');
  if (settingsCancel) settingsCancel.addEventListener('click', close_settings_modal);
  const settingsSave = document.getElementById('settingsSave');
  if (settingsSave) settingsSave.addEventListener('click', save_settings);

  ['forceDailyToggle', 'forceVisualToggle'].forEach((id) => {
    const toggle = document.getElementById(id);
    if (!toggle) return;
    // Save with Save button so Cancel reverts Force switches (D4).
    toggle.addEventListener('change', () => {
      sync_force_task_controls();
    });
  });

  const batchPacingToggle = document.getElementById('batchPacingToggle');
  if (batchPacingToggle) batchPacingToggle.addEventListener('change', apply_batch_pacing_state);

  // LLM feature toggle dims/undims its config fields live.
  const llmToggle = document.getElementById('llmToggle');
  if (llmToggle) llmToggle.addEventListener('change', apply_llm_field_state);
  const llmProvider = document.getElementById('llmProvider');
  if (llmProvider) llmProvider.addEventListener('change', apply_llm_provider_state);

  // Header background logs button.
  const logsBtn = document.getElementById('logsBtn');
  if (logsBtn) logsBtn.addEventListener('click', open_background_logs);
  const settingsModal = document.getElementById('settings_modal');
  if (settingsModal) {
    settingsModal.addEventListener('click', (e) => {
      if (e.target === settingsModal) close_settings_modal();
    });
  }
  // Accounts modal close.
  const accountsModalClose = document.getElementById('accountsModalClose');
  if (accountsModalClose) accountsModalClose.addEventListener('click', close_accounts_modal);
  const accountsModal = document.getElementById('accounts_modal');
  if (accountsModal) {
    accountsModal.addEventListener('click', (e) => {
      if (e.target === accountsModal) close_accounts_modal();
    });
  }

  // Generic modal wiring.
  const modalConfirm = document.getElementById('modal_confirm');
  const modalCancel = document.getElementById('modal_cancel');
  const modalInput = document.getElementById('modal_input');
  const modalBackdrop = document.getElementById('app_modal');

  if (modalConfirm) {
    modalConfirm.addEventListener('click', () => {
      const input = document.getElementById('modal_input');
      const value = input.hidden ? true : input.value;
      close_modal(value);
    });
  }
  if (modalCancel) modalCancel.addEventListener('click', () => close_modal(null));
  if (modalInput) {
    modalInput.addEventListener('keydown', (e) => {
      if (e.key === 'Enter') { e.preventDefault(); modalConfirm.click(); }
      else if (e.key === 'Escape') modalCancel.click();
    });
  }
  if (modalBackdrop) {
    modalBackdrop.addEventListener('click', (e) => {
      if (e.target === modalBackdrop) close_modal(null);
    });
  }
  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape' && modalBackdrop && !modalBackdrop.hidden) close_modal(null);
  });
});

// Also called by the backend when settings.json was locked at start and these
// values were only defaults.
function load_saved_choices() {
  pywebview.api.get_settings().then(function(settings) {
    set_browser_visibility_ui(Boolean(settings.hide_browser));
    const batchToggle = document.getElementById('batchDailyTasksToggle');
    if (batchToggle) {
      set_switch_on(batchToggle, Boolean(settings.batch_include_daily_tasks));
    }
    sync_scene_state();
  });

  // Load saved query counts from global settings.
  pywebview.api.get_queries_counts().then(function(counts) {
    const pcField = document.getElementById('count_pc');
    const mobileField = document.getElementById('count_mobile');
    if (pcField) pcField.value = counts.queries_pc;
    if (mobileField) mobileField.value = counts.queries_mobile;
  }).catch(err => {
    console.error('Failed to load query counts:', err);
  });
}

window.addEventListener('pywebviewready', function() {
  // Report the OS/browser language so LLM query generation can default to it.
  try {
    if (navigator && navigator.language &&
        typeof pywebview.api.set_detected_locale === 'function') {
      pywebview.api.set_detected_locale(navigator.language);
    }
  } catch (e) {
    console.error('Failed to report locale:', e);
  }

  load_saved_choices();
  refresh_account_ui();
  start_loader();
  if (typeof pywebview.api.mark_ui_ready === 'function') {
    pywebview.api.mark_ui_ready();
  }
});
