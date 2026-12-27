// =========================================================================
// Outer Islands Accounts overlay — floating island per account with crystal
// by state, outlined pixel SVG buttons, dragon on selected account.
// =========================================================================

const ACCOUNT_ICONS = {
  rename: '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 20h9"/><path d="M16.5 3.5a2.121 2.121 0 1 1 3 3L7 19l-4 1 1-4 12.5-12.5z"/></svg>',
  setup:  '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="23 4 23 10 17 10"/><path d="M20.49 15A9 9 0 1 1 18 5.3L23 10"/></svg>',
  trash:  '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="3 6 5 6 21 6"/><path d="M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/><path d="M10 11v6"/><path d="M14 11v6"/><path d="M9 6V4a2 2 0 0 1 2-2h2a2 2 0 0 1 2 2v2"/></svg>',
};

function _draw_accounts_backdrop() {
  const cv = document.getElementById('accounts_bg');
  if (!cv || !window.EndSprites) return;
  const g = cv.getContext('2d');
  window.EndSprites.drawWindowSky(g, 320, 400, 11);
  window.EndSprites.drawGround(g, 320, 400, 14);
  window.EndSprites.island(g, 160, 353, 180, 30, 20);
  window.EndSprites.chorus(g, 26, 372, 22, 5);
  window.EndSprites.chorus(g, 294, 374, 30, 8);
}

function _account_visual_state(acc) {
  if (typeof get_account_visual_state === 'function') {
    return get_account_visual_state(acc);
  }
  if (!acc.first_setup_done && !acc.unreadable) return 'setup';
  if (acc.unreadable) return 'failed';
  if (acc.completed_today) return 'done';
  return 'ready';
}

function render_accounts_section(accounts) {
  const list = document.getElementById('accounts_list');
  if (!list) return;

  _draw_accounts_backdrop();
  list.innerHTML = '';

  if (!accounts || accounts.length === 0) {
    const empty = document.createElement('li');
    empty.className = 'accounts-empty';
    empty.textContent = 'No accounts yet. Click “Add account” to create your first one.';
    list.appendChild(empty);
    return;
  }

  for (const acc of accounts) {
    const vstate = _account_visual_state(acc);
    const item = document.createElement('li');
    item.className = 'account-item' + (acc.is_current ? ' current' : '') + (vstate === 'failed' ? ' state-failed' : '');

    if (window.EndSprites) {
      const cv = document.createElement('canvas');
      cv.className = 'isl-bg';
      cv.width = 250;
      cv.height = 52;
      const g = cv.getContext('2d');
      window.EndSprites.island(g, 125, 30, 242, 20, 8);
      const glow = window.EndSprites.GL[vstate] || window.EndSprites.GL.ready;
      for (let y = 16; y < 31; y += 2) {
        for (let x = 0; x < 12; x += 2) {
          const n = window.EndSprites.hs(x + acc.id.length, y);
          window.EndSprites.R(g, x === 0 ? '#3d2b66' : n > 0.8 ? '#6a3fa8' : '#1a1130', 14 + x, y, 2, 2);
        }
      }
      window.EndSprites.drawGem(g, 20, 8, glow[0], glow[1], 7);
      if (acc.is_current) {
        window.EndSprites.putDragon(g, 3, 212, 11, 1, true, 1);
      }
      item.appendChild(cv);
    }

    const info = document.createElement('div');
    info.className = 'account-item-info';
    const name = document.createElement('div');
    name.className = 'account-item-name';
    name.textContent = acc.label;
    const meta = document.createElement('div');
    meta.className = 'account-item-meta';
    const reason = (typeof get_account_failure_reason === 'function')
      ? get_account_failure_reason(acc)
      : '';
    const stateLabel =
      acc.unreadable ? 'Needs attention: data unreadable'
      : !acc.first_setup_done ? 'Setup not finished'
      : vstate === 'failed' ? (reason ? `Needs attention: ${reason}` : 'Needs attention')
      : vstate === 'done' ? 'Done today'
      : vstate === 'running' ? 'Running…'
      : 'Ready';
    meta.textContent = (acc.is_current ? 'Selected · ' : '') + stateLabel;
    info.appendChild(name);
    info.appendChild(meta);
    item.appendChild(info);

    const actions = document.createElement('div');
    actions.className = 'account-actions';

    const renameBtn = document.createElement('button');
    renameBtn.type = 'button';
    renameBtn.className = 'icon-btn';
    renameBtn.title = 'Rename';
    renameBtn.setAttribute('aria-label', `Rename ${acc.label}`);
    renameBtn.innerHTML = ACCOUNT_ICONS.rename;
    renameBtn.disabled = batchRunning;
    renameBtn.addEventListener('click', async () => {
      if (batchRunning) return;
      const newLabel = await prompt_modal(
        'Rename account',
        `Enter a new name for "${acc.label}".`,
        acc.label,
        { confirmLabel: 'Rename' }
      );
      if (newLabel === null || batchRunning) return;
      const trimmed = String(newLabel).trim();
      if (!trimmed) return;
      renameBtn.disabled = true;
      Promise.resolve()
        .then(() => pywebview.api.rename_account(acc.id, trimmed))
        .then(ok => {
          if (!ok) show_toast('Rename failed.', 'error');
          else show_toast(`Renamed to "${trimmed}".`, 'success');
        })
        .catch(err => {
          console.error('rename_account failed:', err);
          show_toast('Rename failed.', 'error');
        })
        .finally(() => { renameBtn.disabled = batchRunning; });
    });

    const resetupBtn = document.createElement('button');
    resetupBtn.type = 'button';
    resetupBtn.className = 'icon-btn';
    resetupBtn.title = acc.first_setup_done ? 'Run setup again' : 'Finish setup';
    resetupBtn.setAttribute('aria-label', `${resetupBtn.title} ${acc.label}`);
    resetupBtn.innerHTML = ACCOUNT_ICONS.setup;
    resetupBtn.disabled = batchRunning;
    resetupBtn.addEventListener('click', () => {
      if (batchRunning) return;
      resetupBtn.disabled = true;
      show_toast(`Opening browser to set up "${acc.label}"…`, 'info', { duration: 6000 });
      Promise.resolve()
        .then(() => pywebview.api.rerun_setup(acc.id))
        .then(ok => {
          if (!ok) show_toast('Setup could not be started.', 'error');
        })
        .catch(err => {
          console.error('rerun_setup failed:', err);
          show_toast('Setup could not be started.', 'error');
        })
        .finally(() => { resetupBtn.disabled = batchRunning; });
    });

    const deleteBtn = document.createElement('button');
    deleteBtn.type = 'button';
    deleteBtn.className = 'icon-btn danger';
    deleteBtn.title = 'Delete';
    deleteBtn.setAttribute('aria-label', `Delete ${acc.label}`);
    deleteBtn.innerHTML = ACCOUNT_ICONS.trash;
    deleteBtn.disabled = batchRunning;
    deleteBtn.addEventListener('click', async () => {
      if (batchRunning) return;
      const confirmed = await confirm_modal(
        `Delete "${acc.label}"?`,
        'This removes its browser profile, history, and daily-set status. This cannot be undone.',
        { confirmLabel: 'Delete', danger: true }
      );
      if (!confirmed || batchRunning) return;
      deleteBtn.disabled = true;
      Promise.resolve()
        .then(() => pywebview.api.delete_account(acc.id))
        .then(success => {
          if (!success) show_toast('Delete failed.', 'error');
          else show_toast(`"${acc.label}" deleted.`, 'success');
        })
        .catch(err => {
          console.error('delete_account failed:', err);
          show_toast('Delete failed.', 'error');
        })
        .finally(() => { deleteBtn.disabled = batchRunning; });
    });

    actions.appendChild(resetupBtn);
    actions.appendChild(renameBtn);
    actions.appendChild(deleteBtn);
    item.appendChild(actions);

    list.appendChild(item);
  }
}

document.addEventListener('DOMContentLoaded', () => {
  const addBtn = document.getElementById('addAccountBtn');
  if (addBtn) {
    addBtn.addEventListener('click', () => {
      if (batchRunning) return;
      prompt_and_create_account();
    });
  }
});
