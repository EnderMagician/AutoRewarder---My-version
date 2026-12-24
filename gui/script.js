// =========================================================================
// AutoRewarder — UI script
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
  const duration = (opts && opts.duration) || (kind === 'error' ? 5000 : 3500);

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
  confirmBtn.className = 'btn-primary' + (opts.danger ? ' danger' : '');

  backdrop.hidden = false;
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
// Avatars
// =========================================================================

const AVATAR_PALETTE = [
  '#5b8eff', '#e879a0', '#f59e0b', '#34d399',
  '#a78bfa', '#fbbf24', '#fb7185', '#22d3ee',
];

function avatar_color(id) {
  if (!id) return AVATAR_PALETTE[0];
  let h = 0;
  for (let i = 0; i < id.length; i++) h = (h * 31 + id.charCodeAt(i)) | 0;
  return AVATAR_PALETTE[Math.abs(h) % AVATAR_PALETTE.length];
}

function avatar_initials(label) {
  const s = (label || '?').trim();
  if (!s) return '?';
  const parts = s.split(/\s+/).filter(Boolean);
  if (parts.length === 1) return parts[0].slice(0, 2);
  return (parts[0][0] + parts[parts.length - 1][0]);
}

function make_avatar(account, size) {
  const el = document.createElement('span');
  el.className = 'avatar' + (size ? ' avatar-' + size : '');
  el.style.backgroundColor = avatar_color(account ? account.id : '');
  el.textContent = account ? avatar_initials(account.label) : '?';
  return el;
}

// Backwards compat alias.
function create_avatar(account, size) { return make_avatar(account, size); }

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

  const indicator = document.getElementById('coffee_break_indicator');
  const divider = document.getElementById('coffee_break_divider');
  if (indicator) indicator.hidden = true;
  if (divider) divider.hidden = true;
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
  const startedAt = performance.now();
  const render = function () {
    const elapsed = Math.min((performance.now() - startedAt) / 1000, duration);
    const percent = Math.round((elapsed / duration) * 100);
    const remaining = Math.max(0, Math.ceil(duration - elapsed));
    progress.style.transform = `scaleX(${percent / 100})`;
    track.setAttribute('aria-valuenow', String(percent));
    text.textContent = remaining > 0 ? `${format_countdown(remaining)} remaining` : 'Resuming…';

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

function update_log(message) {
  const logDiv = document.getElementById('log_area');
  if (!logDiv) return;

  // A backend message may contain several lines. Render each as an
  // individually scannable activity row while retaining literal text.
  String(message).split(/\r?\n/).forEach(function (entry) {
    if (entry) {
      update_coffee_break(entry);
      logDiv.appendChild(_new_log_line(entry));
    }
  });
  logDiv.scrollTop = logDiv.scrollHeight;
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

  logDiv.appendChild(line);
  logDiv.scrollTop = logDiv.scrollHeight;
}

const _loggedOnce = new Set();
function update_log_once(message) {
  if (_loggedOnce.has(message)) return;
  _loggedOnce.add(message);
  update_log(message);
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

  const dailyOnly = Boolean(document.getElementById('dailyOnlyToggle')?.checked);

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

  const btn = document.getElementById('start_btn');
  btn.disabled = true;
  const label = btn.querySelector('.btn-label');
  if (label) label.textContent = 'Running…';

  const stopBtn = document.getElementById('stop_btn');
  if (stopBtn) stopBtn.disabled = false;

  // Save the query counts to global settings before running.
  if (!dailyOnly) {
    pywebview.api.set_queries_counts(pc, mobile).then(ok => {
      if (!ok) console.error('Failed to save query counts (backend returned false).');
    }).catch(err => {
      console.error('Failed to save query counts:', err);
    });
  }

  update_status_indicator('executing');
  pywebview.api.main(pc, mobile, dailyOnly);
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
  });
}

function set_batch_controls(running) {
  batchRunning = Boolean(running);
  const current = accountsCache.find(account => account.id === currentAccountId);
  const controls = get_control_state();

  if (batchRunning) {
    toggle_account_menu(false);
    close_accounts_modal();
    close_settings_modal();
  }

  const startBtn = document.getElementById('start_btn');
  if (startBtn) {
    startBtn.disabled = !controls.canStartSelected;
  }

  const batchBtn = document.getElementById('batch_run_btn');
  if (batchBtn) {
    batchBtn.disabled = !controls.canRunAll;
    const label = batchBtn.querySelector('.batch-btn-label');
    if (!batchRunning && label) label.textContent = 'Run all accounts';
  }

  const batchToggle = document.getElementById('batchDailyTasksToggle');
  if (batchToggle) batchToggle.disabled = batchRunning;

  const dailyOnlyToggle = document.getElementById('dailyOnlyToggle');
  if (dailyOnlyToggle) dailyOnlyToggle.disabled = batchRunning;
  const pcField = document.getElementById('count_pc');
  const mobileField = document.getElementById('count_mobile');
  const dailyOnly = Boolean(dailyOnlyToggle && dailyOnlyToggle.checked);
  if (pcField) pcField.disabled = batchRunning || dailyOnly;
  if (mobileField) mobileField.disabled = batchRunning || dailyOnly;

  const trigger = document.getElementById('account_trigger');
  if (trigger) trigger.disabled = batchRunning || !current;
  const manageBtn = document.getElementById('manageBtn');
  if (manageBtn) manageBtn.disabled = batchRunning;
  const settingsBtn = document.getElementById('settingsBtn');
  if (settingsBtn) settingsBtn.disabled = batchRunning;

  const stopBtn = document.getElementById('stop_btn');
  if (stopBtn) {
    stopBtn.disabled = !batchRunning;
    const stopLabel = stopBtn.querySelector('.stop-label');
    if (!batchRunning && stopLabel) stopLabel.textContent = 'Stop';
  }
}

function update_batch_run_ui(state, account, completed, total, skipped, waitSeconds) {
  const waiting = state === 'waiting';
  const running = state === 'running' || waiting;
  set_batch_controls(running);

  const batchBtn = document.getElementById('batch_run_btn');
  const label = batchBtn && batchBtn.querySelector('.batch-btn-label');
  if (label) label.textContent = 'Run all accounts';

  const progress = document.getElementById('batch_progress');
  const progressText = document.getElementById('batch_progress_text');
  const accountName = document.getElementById('batch_account_name');
  const runnableTotal = Number(total || 0);
  const skippedCount = Number(skipped || 0);
  if (running && account && runnableTotal > 0) {
    const current = Math.min(Number(completed || 0) + 1, runnableTotal);
    if (progress) progress.hidden = false;
    if (progressText) {
      progressText.textContent =
        `${current} of ${runnableTotal} remaining · ${skippedCount} skipped today`;
    }
    if (accountName) {
      accountName.textContent = waiting ? `Up next: ${account}` : `Running ${account}`;
    }
    if (waiting) start_coffee_break(waitSeconds, 'Next account');
  } else if (!running) {
    clear_coffee_break();
    clear_batch_eta();
    if (progress) progress.hidden = true;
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
  const includeDailyTasks = Boolean(toggle && toggle.checked);
  set_batch_controls(true);
  update_status_indicator('executing');

  try {
    await pywebview.api.set_batch_include_daily_tasks(includeDailyTasks);
    const result = await pywebview.api.run_all_accounts(includeDailyTasks);
    if (!result) return;

    const count = (result.completed_account_ids || []).length;
    const skipped = (result.skipped_account_ids || []).length;
    const dailyTaskFailureAccounts = result.daily_task_failure_accounts || [];
    if (result.status === 'completed') {
      if (dailyTaskFailureAccounts.length) {
        const labels = dailyTaskFailureAccounts.map((account) => account.label).join(', ');
        show_toast(
          `Batch completed: ${count} account${count === 1 ? '' : 's'} run, ${skipped} skipped. Daily Tasks need attention for: ${labels}.`,
          'warning'
        );
      } else {
        show_toast(
          `Batch completed: ${count} account${count === 1 ? '' : 's'} run, ${skipped} skipped.`,
          'success'
        );
      }
    } else if (result.status === 'stopped') {
      show_toast('Batch stopped. Completed accounts will be skipped on retry.', 'warning');
    } else if (result.status === 'busy') {
      show_toast('Another AutoRewarder run is active. Try again after it finishes.', 'warning');
    } else {
      show_toast(
        `Batch stopped at an account: ${result.error || 'unknown error'}.`,
        'error'
      );
    }
  } catch (err) {
    console.error('run_all_accounts failed:', err);
    show_toast('Could not start the multi-account run.', 'error');
    set_batch_controls(false);
    update_status_indicator();
  }
}

function _sync_daily_only_ui() {
  const toggle = document.getElementById('dailyOnlyToggle');
  const pcField = document.getElementById('count_pc');
  const mobileField = document.getElementById('count_mobile');
  if (!toggle) return;
  const searchesDisabled = toggle.checked || batchRunning;
  if (pcField) pcField.disabled = searchesDisabled;
  if (mobileField) mobileField.disabled = searchesDisabled;
}

document.addEventListener('DOMContentLoaded', function () {
  const toggle = document.getElementById('dailyOnlyToggle');
  if (toggle) toggle.addEventListener('change', _sync_daily_only_ui);
  _sync_daily_only_ui();

  // Auto-save query counts when they change (on blur).
  const pcField = document.getElementById('count_pc');
  const mobileField = document.getElementById('count_mobile');
  const save_counts = () => {
    if (pcField && mobileField) {
      const pc = parseInt(pcField.value, 10);
      const mobile = parseInt(mobileField.value, 10);
      if (!isNaN(pc) && !isNaN(mobile) && pc >= 0 && pc <= 130 && mobile >= 0 && mobile <= 99) {
        pywebview.api.set_queries_counts(pc, mobile).then(ok => {
          if (!ok) console.error('Failed to auto-save query counts (backend returned false).');
        }).catch(err => {
          console.error('Failed to auto-save query counts:', err);
        });
      }
    }
  };
  if (pcField) pcField.addEventListener('blur', save_counts);
  if (mobileField) mobileField.addEventListener('blur', save_counts);

  const batchToggle = document.getElementById('batchDailyTasksToggle');
  if (batchToggle) {
    batchToggle.addEventListener('change', () => {
      pywebview.api.set_batch_include_daily_tasks(Boolean(batchToggle.checked))
        .catch(err => console.error('Failed to save batch Daily tasks setting:', err));
    });
  }
});

function enable_start_button() {
  clear_coffee_break();
  if (batchRunning) {
    set_batch_controls(true);
    return;
  }
  const btn = document.getElementById('start_btn');
  const label = btn.querySelector('.btn-label');
  if (label) label.textContent = 'Start run';
  const current = accountsCache.find(a => a.id === currentAccountId);
  btn.disabled = !(current && current.first_setup_done) || driverWarmingUp || balanceFetching;

  // Stop button is meaningful only while a run is in progress.
  const stopBtn = document.getElementById('stop_btn');
  if (stopBtn) {
    stopBtn.disabled = true;
    const stopLabel = stopBtn.querySelector('.stop-label');
    if (stopLabel) stopLabel.textContent = 'Stop';
  }
  update_status_indicator();
}

function stop_bot() {
  if (!window.pywebview || !pywebview.api || !pywebview.api.stop) return;
  const stopBtn = document.getElementById('stop_btn');
  if (stopBtn) {
    stopBtn.disabled = true;
    const stopLabel = stopBtn.querySelector('.stop-label');
    if (stopLabel) stopLabel.textContent = 'Stopping…';
  }
  clear_coffee_break();
  pywebview.api.stop().catch(err => console.error('stop failed:', err));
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
  // Update notices can embed a link in the log. Let that link keep its own
  // destination instead of opening the History window as well.
  if (event && event.target && event.target.closest('a')) return;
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
  if (txt === 'Running…') return;  // a run owns the button; leave it alone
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
  button.classList.toggle('is-hidden', Boolean(hidden));
  button.setAttribute('aria-pressed', String(Boolean(hidden)));
  button.setAttribute('aria-label', hidden ? 'Browser hidden' : 'Browser visible');
  button.title = hidden ? 'Browser hidden' : 'Browser visible';
  if (label) label.textContent = hidden ? 'Browser hidden' : 'Browser visible';
  if (hint) hint.textContent = hidden ? 'Click to show it during runs' : 'Click to hide it during runs';
}

function toggle_browser_visibility() {
  const button = document.getElementById('browser_visibility_btn');
  if (!button || button.disabled) return;
  const hidden = button.getAttribute('aria-pressed') !== 'true';
  set_browser_visibility_ui(hidden);
  pywebview.api.set_hide_browser(hidden).catch(err => {
    console.error('Failed to save browser visibility:', err);
    set_browser_visibility_ui(!hidden);
  });
}

// =========================================================================
// Custom account dropdown
// =========================================================================

function toggle_account_menu(force) {
  const trigger = document.getElementById('account_trigger');
  const menu = document.getElementById('account_menu');
  if (!trigger || !menu) return;

  const shouldOpen = force === undefined ? menu.hidden : force;
  menu.hidden = !shouldOpen;
  trigger.setAttribute('aria-expanded', String(shouldOpen));
}

function render_account_menu() {
  const menu = document.getElementById('account_menu');
  if (!menu) return;

  menu.innerHTML = '';

  if (accountsCache.length === 0) {
    const empty = document.createElement('div');
    empty.className = 'accounts-empty';
    empty.textContent = 'No accounts yet';
    menu.appendChild(empty);
  } else {
    for (const acc of accountsCache) {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'account-option' + (acc.is_current ? ' current' : '');
      btn.setAttribute('role', 'option');

      btn.appendChild(make_avatar(acc));

      const info = document.createElement('span');
      info.className = 'account-option-info';
      const name = document.createElement('span');
      name.className = 'account-option-name';
      name.textContent = acc.label;
      const meta = document.createElement('span');
      meta.className = 'account-option-meta';
      meta.textContent = acc.first_setup_done ? 'Ready' : 'Setup pending';
      info.appendChild(name);
      info.appendChild(meta);
      btn.appendChild(info);

      const check = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
      check.setAttribute('class', 'account-option-check');
      check.setAttribute('width', '14');
      check.setAttribute('height', '14');
      check.setAttribute('viewBox', '0 0 24 24');
      check.setAttribute('fill', 'none');
      check.setAttribute('stroke', 'currentColor');
      check.setAttribute('stroke-width', '2.5');
      check.setAttribute('stroke-linecap', 'round');
      check.setAttribute('stroke-linejoin', 'round');
      check.innerHTML = '<polyline points="20 6 9 17 4 12"></polyline>';
      btn.appendChild(check);
      btn.disabled = batchRunning;

      btn.addEventListener('click', () => {
        if (batchRunning) return;
        toggle_account_menu(false);
        if (acc.id !== currentAccountId) {
          pywebview.api.switch_account(acc.id).then(ok => {
            if (!ok) show_toast('Could not switch account. Is the bot running?', 'warning');
          });
        }
      });

      menu.appendChild(btn);
    }
  }

  // Divider + actions.
  if (accountsCache.length > 0) {
    const divider = document.createElement('div');
    divider.className = 'menu-divider';
    menu.appendChild(divider);
  }

  const addBtn = document.createElement('button');
  addBtn.type = 'button';
  addBtn.className = 'menu-action';
  addBtn.disabled = batchRunning;
  addBtn.innerHTML =
    '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><line x1="12" y1="5" x2="12" y2="19"/><line x1="5" y1="12" x2="19" y2="12"/></svg>' +
    '<span>Add account</span>';
  addBtn.addEventListener('click', () => {
    if (batchRunning) return;
    toggle_account_menu(false);
    prompt_and_create_account();
  });
  menu.appendChild(addBtn);

  if (accountsCache.length > 0) {
    const manageBtn = document.createElement('button');
    manageBtn.type = 'button';
    manageBtn.className = 'menu-action';
    manageBtn.disabled = batchRunning;
    manageBtn.style.color = 'var(--text-muted)';
    manageBtn.innerHTML =
      '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6z"/><path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06A1.65 1.65 0 0 0 4.6 15a1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06A1.65 1.65 0 0 0 9 4.6a1.65 1.65 0 0 0 1-1.51V3a2 2 0 1 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06A1.65 1.65 0 0 0 19.4 9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 1 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z"/></svg>' +
      '<span>Manage accounts…</span>';
    manageBtn.addEventListener('click', () => {
      if (batchRunning) return;
      toggle_account_menu(false);
      open_accounts_modal();
    });
    menu.appendChild(manageBtn);
  }
}

function render_account_trigger() {
  const avatarEl = document.getElementById('current_avatar');
  const labelEl = document.getElementById('current_label');
  const metaEl = document.getElementById('current_meta');
  const trigger = document.getElementById('account_trigger');
  if (!avatarEl || !labelEl || !metaEl || !trigger) return;

  const current = accountsCache.find(a => a.id === currentAccountId);

  if (current) {
    avatarEl.textContent = avatar_initials(current.label);
    avatarEl.style.backgroundColor = avatar_color(current.id);
    labelEl.textContent = current.label;
    metaEl.textContent = current.first_setup_done ? 'Ready to run' : 'Setup pending';
    trigger.disabled = batchRunning;
  } else {
    avatarEl.textContent = '+';
    avatarEl.style.backgroundColor = 'var(--surface-3)';
    labelEl.textContent = 'No account yet';
    metaEl.textContent = accountsCache.length ? 'Select one below' : 'Add your first account';
    trigger.disabled = batchRunning; // keep empty-state picker clickable otherwise
  }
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
  const trimmed = String(label).trim() || defaultLabel;

  show_toast(`Opening browser for "${trimmed}". Log in, then close the window.`, 'info', { duration: 6000 });

  pywebview.api.create_account(trimmed).then(result => {
    if (!result || !result.ok) {
      if (result && result.error === 'bot_running') {
        show_toast('Cannot add an account while the bot is running.', 'warning');
      } else if (result && result.error === 'setup_failed') {
        show_toast('Setup cancelled — account not created.', 'warning');
      } else {
        show_toast('Could not create account.', 'error');
      }
    } else {
      show_toast(`Account "${result.label}" is ready.`, 'success');
    }
    refresh_account_ui();
  });
}

// =========================================================================
// Accounts management modal (opens from the header button or dropdown action)
// =========================================================================

function open_accounts_modal() {
  if (batchRunning) {
    show_toast('Account changes are disabled while the batch is running.', 'warning');
    return;
  }
  const backdrop = document.getElementById('accounts_modal');
  if (!backdrop) return;
  backdrop.hidden = false;
  if (typeof render_accounts_section === 'function') {
    render_accounts_section(accountsCache);
  }
}

function close_accounts_modal() {
  const backdrop = document.getElementById('accounts_modal');
  if (backdrop) backdrop.hidden = true;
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
  await pywebview.api.set_force_tasks(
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

  Promise.all([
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
  ]).then(([schedules, startup, closeToTray, llmConfig, enableDailyTasks, enableVisualSearch, forceTasks, dailyFirst, searchDelay, batchPacing, profiles, behavior]) => {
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
      startupHint.textContent = "Automatically run AutoRewarder in the background at each account's scheduled time.";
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
  }).catch(err => {
    console.error('Failed to load settings:', err);
    show_toast('Could not load settings.', 'error');
  });

  backdrop.hidden = false;
}

function close_settings_modal() {
  const backdrop = document.getElementById('settings_modal');
  if (backdrop) backdrop.hidden = true;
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

  const inRange = (value, max) => Number.isFinite(value) && value >= 0 && value <= max;
  if (!inRange(pacing.account_gap_min, 240) || !inRange(pacing.account_gap_max, 240)
      || pacing.account_gap_min > pacing.account_gap_max) {
    return { error: 'Pause between accounts must be 0–240 minutes, with minimum ≤ maximum.' };
  }
  if (!inRange(pacing.phase_gap_min, 1800) || !inRange(pacing.phase_gap_max, 1800)
      || pacing.phase_gap_min > pacing.phase_gap_max) {
    return { error: 'Pause between PC and Mobile must be 0–1800 s, with minimum ≤ maximum.' };
  }
  if (!Number.isInteger(pacing.count_variance) || !inRange(pacing.count_variance, 50)) {
    return { error: 'Extra searches must be a whole number from 0 to 50 %.' };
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
  fields.classList.toggle('dim', !(toggle && toggle.checked));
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
  const prefix = item.first_setup_done ? '' : 'Setup pending · ';
  if (!enabled) return prefix + 'Schedule off';
  const pc = sched.queries_pc != null ? sched.queries_pc : 30;
  const mobile = sched.queries_mobile != null ? sched.queries_mobile : 20;
  const time = (sched.run_time && /^\d{2}:\d{2}$/.test(sched.run_time)) ? sched.run_time : '09:00';
  if (sched.advancedScheduling) {
    const dur = sched.runDuration != null ? sched.runDuration : 3;
    const qph = sched.queriesPerHour != null ? sched.queriesPerHour : 10;
    return `${prefix}${time} · PC ${pc} / Mobile ${mobile} · ${dur}h @ ${qph}/h`;
  }
  return `${prefix}${time} · PC ${pc} / Mobile ${mobile}`;
}

function build_schedule_card(item, allSchedules) {
  const acc = { id: item.id, label: item.label };
  const sched = item.schedule || {};

  const card = document.createElement('div');
  card.className = 'schedule-card' + (sched.enabled ? '' : ' disabled');
  card.dataset.id = item.id;

  // Header: accordion trigger (avatar + info + chevron) + enable toggle.
  const header = document.createElement('div');
  header.className = 'schedule-card-header';

  const trigger = document.createElement('button');
  trigger.type = 'button';
  trigger.className = 'schedule-card-trigger';
  trigger.setAttribute('aria-expanded', 'false');

  trigger.appendChild(make_avatar(acc));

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

  const toggleWrap = document.createElement('label');
  toggleWrap.className = 'toggle-compact';
  toggleWrap.title = 'Enable schedule';
  const toggleInput = document.createElement('input');
  toggleInput.type = 'checkbox';
  toggleInput.className = 'schedule-enabled';
  toggleInput.checked = Boolean(sched.enabled);
  toggleInput.setAttribute('aria-label', 'Enable schedule for ' + acc.label);
  const togglePill = document.createElement('span');
  togglePill.className = 'toggle-pill';
  toggleWrap.appendChild(toggleInput);
  toggleWrap.appendChild(togglePill);
  header.appendChild(toggleWrap);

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

  // Advanced scheduling sub-toggle row.
  const advRow = document.createElement('label');
  advRow.className = 'sched-adv-row';
  const advInput = document.createElement('input');
  advInput.type = 'checkbox';
  advInput.className = 'schedule-advanced';
  advInput.checked = Boolean(sched.advancedScheduling);
  const advPill = document.createElement('span');
  advPill.className = 'toggle-pill';
  const advLabel = document.createElement('span');
  advLabel.className = 'sched-adv-label';
  advLabel.textContent = 'Advanced scheduling (drip-feed across duration)';
  const advWrap = document.createElement('span');
  advWrap.className = 'toggle-compact';
  advWrap.appendChild(advInput);
  advWrap.appendChild(advPill);
  advRow.appendChild(advWrap);
  advRow.appendChild(advLabel);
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
    refreshSummary();
  });
  advInput.addEventListener('change', () => {
    rowAdv.classList.toggle('dim', !advInput.checked);
    refreshSummary();
  });
  body.querySelectorAll('input[type="number"], input[type="time"]').forEach(f => {
    f.addEventListener('input', refreshSummary);
  });

  return card;
}

function make_select_field(labelText, className, value, options) {
  const wrap = document.createElement('div');
  wrap.className = 'form-field';

  const label = document.createElement('label');
  label.textContent = labelText;
  wrap.appendChild(label);

  const select = document.createElement('select');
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

  const label = document.createElement('label');
  label.textContent = labelText;
  wrap.appendChild(label);

  const input = document.createElement('input');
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
  const cards = Array.from(document.querySelectorAll('#schedule_accounts_list .schedule-card'));
  const closeToTrayWanted = document.getElementById('closeToTrayToggle').checked;
  const startupWanted = document.getElementById('startupToggle').checked;

  // Validate + collect payloads per account.
  const payloads = [];
  for (const card of cards) {
    const id = card.dataset.id;
    const enabled = card.querySelector('.schedule-enabled').checked;
    const advancedScheduling = card.querySelector('.schedule-advanced').checked;
    const pc = parseInt(card.querySelector('.schedule-queries-pc').value, 10);
    const mobile = parseInt(card.querySelector('.schedule-queries-mobile').value, 10);
    const runDuration = parseInt(card.querySelector('.schedule-run-duration').value, 10);
    const queriesPerHour = parseInt(card.querySelector('.schedule-queries-per-hour').value, 10);
    const runTime = card.querySelector('.schedule-run-time').value;
    const dashEl = card.querySelector('.schedule-dashboard');
    const dashboardVariant = dashEl && ['auto', 'legacy', 'new'].includes(dashEl.value)
      ? dashEl.value : 'auto';
    const profileEl = card.querySelector('.schedule-search-profile');
    const searchProfile = profileEl ? profileEl.value : '';

    if (enabled) {
      if (isNaN(pc) || pc < 0 || pc > 130) {
        show_toast('PC queries must be between 0 and 130.', 'warning');
        return;
      }
      if (isNaN(mobile) || mobile < 0 || mobile > 99) {
        show_toast('Mobile queries must be between 0 and 99.', 'warning');
        return;
      }
      if ((pc || 0) + (mobile || 0) === 0) {
        show_toast('Set at least one of PC or Mobile queries above 0.', 'warning');
        return;
      }
      if (!/^([01]\d|2[0-3]):[0-5]\d$/.test(runTime || '')) {
        show_toast('Daily run time must be a valid HH:MM value.', 'warning');
        return;
      }
      if (advancedScheduling) {
        if (isNaN(runDuration) || runDuration < 1 || runDuration > 24) {
          show_toast('Run duration must be between 1 and 24 hours.', 'warning');
          return;
        }
        if (isNaN(queriesPerHour) || queriesPerHour < 1 || queriesPerHour > 99) {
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
  const delayMinValue = parseFloat(document.getElementById('searchDelayMin').value);
  const delayMaxValue = parseFloat(document.getElementById('searchDelayMax').value);
  if (!Number.isFinite(delayMinValue) || !Number.isFinite(delayMaxValue)
      || delayMinValue < 0 || delayMaxValue > 1800 || delayMinValue > delayMaxValue) {
    show_toast('Search delay must be 0–1800 s, with minimum ≤ maximum.', 'warning');
    return;
  }

  const batchPacing = read_batch_pacing_fields();
  if (batchPacing.error) {
    show_toast(batchPacing.error, 'warning');
    return;
  }

  const providerValue = document.getElementById('llmProvider').value;
  const baseUrlValue = document.getElementById('llmBaseUrl').value.trim();
  const llmEnabled = Boolean(document.getElementById('llmToggle').checked);
  if (llmEnabled && providerValue === 'openai-compatible' && !/^https?:\/\/\S+$/i.test(baseUrlValue)) {
    show_toast('Enter the Base URL of your OpenAI-compatible endpoint (http:// or https://).', 'warning');
    return;
  }
  if (llmEnabled && providerValue === 'openai-compatible'
      && !document.getElementById('llmModel').value.trim()) {
    show_toast('OpenAI-compatible endpoints need a model name.', 'warning');
    return;
  }

  try {
    // Persist each account's dashboard choice first (independent of the
    // schedule payload; kept out of the results[] slicing below).
    await Promise.all(payloads.map(p =>
      pywebview.api.set_dashboard_variant(p.id, p.dashboardVariant)
    ));

    // Persist each account's search interests the same way.
    const profileResults = await Promise.all(payloads
      .filter(p => p.searchProfile)
      .map(p => pywebview.api.set_search_profile(p.id, p.searchProfile)));
    if (profileResults.some(ok => ok === false)) {
      show_toast('Could not save the search interests for an account.', 'error');
    }

    // Persist the enable/disable toggles for Daily Tasks and Visual Search.
    const enableDailyTasksEl = document.getElementById('enableDailyTasksToggle');
    const enableVisualSearchEl = document.getElementById('enableVisualSearchToggle');

    await pywebview.api.set_enable_daily_tasks(
      Boolean(enableDailyTasksEl && enableDailyTasksEl.checked)
    );

    await pywebview.api.set_enable_visual_search(
      Boolean(enableVisualSearchEl && enableVisualSearchEl.checked)
    );

    // Persist the force toggles (independent of the schedule slicing).
    await save_force_task_controls();

    // Persist the Daily Set ordering (independent of the schedule slicing).
    const dailyFirstEl = document.getElementById('dailyFirstToggle');
    await pywebview.api.set_daily_first(Boolean(dailyFirstEl && dailyFirstEl.checked));

    // Persist LLM search-term config (independent of the schedule slicing).
    await pywebview.api.set_llm_config(
      llmEnabled,
      providerValue,
      document.getElementById('llmModel').value,
      document.getElementById('llmApiKey').value,
      document.getElementById('llmLocale').value,
      baseUrlValue
    );

    const delaySaved = await pywebview.api.set_manual_search_delay(delayMinValue, delayMaxValue);
    if (delaySaved === false) {
      show_toast('Could not save the search delay.', 'error');
    }

    const behaviorSaved = await pywebview.api.set_behavior_options(
      Boolean(document.getElementById('randomPausesToggle').checked),
      Boolean(document.getElementById('showCursorToggle').checked)
    );
    if (behaviorSaved === false) {
      show_toast('Could not save the search behavior options.', 'error');
    }

    const pacingSaved = await pywebview.api.set_batch_pacing(batchPacing.pacing);
    if (pacingSaved === false) {
      show_toast('Could not save the Run all accounts pacing.', 'error');
    }

    const scheduleCalls = payloads.map(p =>
      pywebview.api.set_schedule(p.id, p.payload)
    );

    const startupInfo = await pywebview.api.get_launch_on_startup();
    let startupCall = Promise.resolve(true);
    if (startupInfo && startupInfo.supported && startupInfo.enabled !== startupWanted) {
      startupCall = pywebview.api.set_launch_on_startup(startupWanted);
    }

    // Close-to-tray: persist unconditionally. The backend reads it at next
    // app launch, so saving each time is cheap and avoids a stale state.
    const closeToTrayCall = pywebview.api.set_close_to_tray(closeToTrayWanted);

    const results = await Promise.all([...scheduleCalls, startupCall, closeToTrayCall]);
    const startupOk = results[results.length - 2];
    const scheduleResults = results.slice(0, -2);
    const failures = scheduleResults.filter(ok => !ok).length;

    if (failures > 0) {
      show_toast(`${failures} schedule${failures > 1 ? 's' : ''} failed to save.`, 'error');
      return;
    }
    if (!startupOk && startupInfo && startupInfo.supported) {
      show_toast('Schedules saved, but startup setting failed.', 'warning');
    } else {
      show_toast('Settings saved.', 'success');
    }
    close_settings_modal();
  } catch (err) {
    console.error('save_settings failed:', err);
    show_toast('Save failed.', 'error');
  }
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

    render_account_trigger();
    render_account_menu();

    // Empty state overlay.
    const emptyState = document.getElementById('empty_state');
    if (accountsCache.length === 0) {
      emptyState.hidden = false;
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

  // Account trigger opens the custom dropdown.
  const trigger = document.getElementById('account_trigger');
  if (trigger) {
    trigger.addEventListener('click', (e) => {
      e.stopPropagation();
      toggle_account_menu();
    });
  }

  // Click outside closes the dropdown.
  document.addEventListener('click', (e) => {
    const picker = document.getElementById('account_picker');
    if (picker && !picker.contains(e.target)) toggle_account_menu(false);
  });

  // Escape closes the dropdown.
  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') toggle_account_menu(false);
  });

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
    toggle.addEventListener('change', async () => {
      sync_force_task_controls();
      try {
        await save_force_task_controls();
      } catch (err) {
        console.error('Failed to save force task settings:', err);
        show_toast('Could not save task override.', 'error');
      }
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

  pywebview.api.get_settings().then(function(settings) {
    set_browser_visibility_ui(Boolean(settings.hide_browser));
    const batchToggle = document.getElementById('batchDailyTasksToggle');
    if (batchToggle) {
      batchToggle.checked = Boolean(settings.batch_include_daily_tasks);
    }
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

  refresh_account_ui();
  start_loader();
});
