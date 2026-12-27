(function () {
  if (window.__arFakeApiInstalled) return;
  window.__arFakeApiInstalled = true;
  window.__arApiCalls = [];
  window.__arConsoleErrors = [];
  window.addEventListener('error', function (e) {
    window.__arConsoleErrors.push(String(e.message || e.error || 'error'));
  });
  window.addEventListener('unhandledrejection', function (e) {
    window.__arConsoleErrors.push(String(e.reason || 'unhandledrejection'));
  });

  const baseAccounts = [
    { id: 'acc1', label: 'Ender', first_setup_done: true, is_current: true, created_at: '2026-01-01T00:00:00', completed_today: true, unreadable: false },
    { id: 'acc2', label: 'Naruto', first_setup_done: true, is_current: false, created_at: '2026-01-02T00:00:00', completed_today: false, unreadable: false },
    { id: 'acc3', label: 'Cờ Lon', first_setup_done: false, is_current: false, created_at: '2026-01-03T00:00:00', completed_today: false, unreadable: false },
  ];

  const baseState = {
    accounts: baseAccounts,
    current_account: baseAccounts[0],
    settings: { hide_browser: false, batch_include_daily_tasks: true, close_to_tray: true },
    counts: { queries_pc: 30, queries_mobile: 20 },
    hide_browser: false,
    batch_include_daily_tasks: true,
    daily_tasks_enabled: true,
    visual_search_enabled: true,
    daily_first: false,
    force_tasks: { force_daily_tasks: false, force_visual_search: false },
    behavior_options: { random_search_pauses: true, show_cursor: false },
    manual_search_delay: { minimum: 4, maximum: 10 },
    batch_pacing: {
      enabled: true,
      shuffle_accounts: false,
      randomize_phase_order: false,
      account_gap_min_minutes: 4,
      account_gap_max_minutes: 15,
      phase_gap_min_seconds: 30,
      phase_gap_max_seconds: 180,
      count_variance_percent: 15,
    },
    llm_config: {
      use_llm_queries: false,
      llm_provider: 'gemini',
      llm_model: '',
      llm_base_url: '',
      llm_api_key: '',
      search_locale: 'auto',
      effective_locale: 'en-US',
    },
    launch_on_startup: { supported: true, enabled: false },
    close_to_tray: true,
    dashboard_variant: 'auto',
    search_profile: 'auto',
    search_profiles: [
      { id: 'auto', name: 'Automatic' },
      { id: 'random', name: 'Random' },
      { id: 'tech', name: 'Technology' },
    ],
    schedules: [
      { id: 'acc1', label: 'Ender', first_setup_done: true, unreadable: false, dashboard_variant: 'auto', search_profile: 'auto', schedule: { enabled: true, advancedScheduling: false, runDuration: 3, queriesPerHour: 10, queries_pc: 30, queries_mobile: 20, run_time: '09:00', last_triggered_date: null } },
      { id: 'acc2', label: 'Naruto', first_setup_done: true, unreadable: false, dashboard_variant: 'auto', search_profile: 'auto', schedule: { enabled: false, advancedScheduling: false, runDuration: 3, queriesPerHour: 10, queries_pc: 30, queries_mobile: 20, run_time: '10:30', last_triggered_date: null } },
      { id: 'acc3', label: 'Cờ Lon', first_setup_done: false, unreadable: false, dashboard_variant: 'auto', search_profile: 'auto', schedule: { enabled: false, advancedScheduling: false, runDuration: 3, queriesPerHour: 10, queries_pc: 30, queries_mobile: 20, run_time: '11:00', last_triggered_date: null } },
    ],
    stats: {
      account: { id: 'acc1', label: 'Ender' },
      balance: { current: 12480, updated_at: '2026-12-27T09:42:00' },
      derived: { total_points: 12480, is_estimate: false, session_points: 215, session_is_estimate: false },
      last_run: { points_delta: 215, pc: 30, mobile: 20, cards: 4, earn: 0, quests: 0, status: 'completed' },
      lifetime: { pc: 1840, mobile: 1110, cards: 176, earn: 64, quests: 12, runs: 61 },
      daily: {
        '2026-12-25': { pc: 30, mobile: 20, cards: 3, earn: 0, quests: 0, points_delta: 205 },
        '2026-12-26': { pc: 30, mobile: 20, cards: 4, earn: 1, quests: 0, points_delta: 215 },
        '2026-12-27': { pc: 30, mobile: 20, cards: 4, earn: 0, quests: 1, points_delta: 230 },
      },
      recent_runs: [],
    },
    all_stats: [
      { id: 'acc1', label: 'Ender', balance: 12480, runs: 61, searches: 2950, is_current: true },
      { id: 'acc2', label: 'Naruto', balance: 8200, runs: 40, searches: 1920, is_current: false },
    ],
    history: [
      { timestamp: '2026-12-27T09:42:00', status: 'completed', pc: 30, mobile: 20, cards: 4, earn: 1, quests: 0, points_delta: 215, points_estimate: 210, error: null },
      { timestamp: '2026-12-26T21:15:00', status: 'failed', pc: 30, mobile: 15, cards: 3, earn: 0, quests: 0, points_delta: 150, points_estimate: 165, error: '5 Mobile searches missing' },
    ],
    background_logs: '2026-12-27 09:00:02 Ender: scheduled run started\n2026-12-27 09:38:29 Ender: finished\n',
    driver_ready: false,
    batch_result: { status: 'completed', completed_account_ids: ['acc1'], skipped_account_ids: [], failed_accounts: [], daily_task_failure_accounts: [], retried_account_ids: [], failed_account_id: null },
  };

  window.__arState = baseState;
  const overrides = window.__arTestApiOverrides || {};

  function record(name, args) {
    window.__arApiCalls.push({ name: name, args: Array.from(args) });
  }

  function call(name, args, fallback) {
    record(name, args);
    if (Object.prototype.hasOwnProperty.call(overrides, name)) {
      const fn = overrides[name];
      return typeof fn === 'function' ? Promise.resolve().then(() => fn.apply(null, args)) : Promise.resolve(fn);
    }
    return Promise.resolve(fallback());
  }

  const api = {
    check_driver_status: function () { return call('check_driver_status', arguments, () => baseState.driver_ready); },
    set_detected_locale: function () { return call('set_detected_locale', arguments, () => true); },
    is_settings_readable: function () { return call('is_settings_readable', arguments, () => true); },
    get_settings: function () { return call('get_settings', arguments, () => Object.assign({}, baseState.settings)); },
    list_accounts: function () { return call('list_accounts', arguments, () => baseState.accounts.map(a => Object.assign({}, a))); },
    get_current_account: function () { return call('get_current_account', arguments, () => baseState.current_account ? Object.assign({}, baseState.current_account) : null); },
    switch_account: function (id) {
      return call('switch_account', arguments, () => {
        baseState.accounts.forEach(a => { a.is_current = (a.id === id); });
        baseState.current_account = baseState.accounts.find(a => a.id === id) || null;
        return { ok: true };
      });
    },
    create_account: function (label) {
      return call('create_account', arguments, () => {
        const acc = { id: 'new_' + (baseState.accounts.length + 1), label: label, first_setup_done: false, is_current: false, completed_today: false, unreadable: false };
        baseState.accounts.push(acc);
        return acc;
      });
    },
    rename_account: function (id, label) { return call('rename_account', arguments, () => ({ ok: true })); },
    delete_account: function (id) { return call('delete_account', arguments, () => ({ ok: true })); },
    rerun_setup: function (id) { return call('rerun_setup', arguments, () => ({ ok: true })); },
    get_queries_counts: function () { return call('get_queries_counts', arguments, () => Object.assign({}, baseState.counts)); },
    set_queries_counts: function (pc, mobile) { return call('set_queries_counts', arguments, () => { baseState.counts = { queries_pc: pc, queries_mobile: mobile }; return true; }); },
    set_hide_browser: function (val) { return call('set_hide_browser', arguments, () => { baseState.hide_browser = !!val; baseState.settings.hide_browser = !!val; return true; }); },
    set_batch_include_daily_tasks: function (val) { return call('set_batch_include_daily_tasks', arguments, () => { baseState.batch_include_daily_tasks = !!val; baseState.settings.batch_include_daily_tasks = !!val; return true; }); },
    get_enable_daily_tasks: function () { return call('get_enable_daily_tasks', arguments, () => baseState.daily_tasks_enabled); },
    set_enable_daily_tasks: function (val) { return call('set_enable_daily_tasks', arguments, () => { baseState.daily_tasks_enabled = !!val; return true; }); },
    get_enable_visual_search: function () { return call('get_enable_visual_search', arguments, () => baseState.visual_search_enabled); },
    set_enable_visual_search: function (val) { return call('set_enable_visual_search', arguments, () => { baseState.visual_search_enabled = !!val; return true; }); },
    get_daily_first: function () { return call('get_daily_first', arguments, () => baseState.daily_first); },
    set_daily_first: function (val) { return call('set_daily_first', arguments, () => { baseState.daily_first = !!val; return true; }); },
    get_force_tasks: function () { return call('get_force_tasks', arguments, () => Object.assign({}, baseState.force_tasks)); },
    set_force_tasks: function (d, v) { return call('set_force_tasks', arguments, () => { baseState.force_tasks = { force_daily_tasks: !!d, force_visual_search: !!v }; return true; }); },
    get_behavior_options: function () { return call('get_behavior_options', arguments, () => Object.assign({}, baseState.behavior_options)); },
    set_behavior_options: function (opts) { return call('set_behavior_options', arguments, () => true); },
    get_manual_search_delay: function () { return call('get_manual_search_delay', arguments, () => Object.assign({}, baseState.manual_search_delay)); },
    set_manual_search_delay: function (mn, mx) { return call('set_manual_search_delay', arguments, () => true); },
    get_batch_pacing: function () { return call('get_batch_pacing', arguments, () => Object.assign({}, baseState.batch_pacing)); },
    set_batch_pacing: function (cfg) { return call('set_batch_pacing', arguments, () => true); },
    get_llm_config: function () { return call('get_llm_config', arguments, () => Object.assign({}, baseState.llm_config)); },
    set_llm_config: function (cfg) { return call('set_llm_config', arguments, () => true); },
    get_launch_on_startup: function () { return call('get_launch_on_startup', arguments, () => Object.assign({}, baseState.launch_on_startup)); },
    set_launch_on_startup: function (enabled) { return call('set_launch_on_startup', arguments, () => true); },
    get_close_to_tray: function () { return call('get_close_to_tray', arguments, () => baseState.close_to_tray); },
    set_close_to_tray: function (val) { return call('set_close_to_tray', arguments, () => { baseState.close_to_tray = !!val; return true; }); },
    set_dashboard_variant: function (id, v) { return call('set_dashboard_variant', arguments, () => true); },
    set_search_profile: function (id, p) { return call('set_search_profile', arguments, () => true); },
    get_search_profiles: function () { return call('get_search_profiles', arguments, () => baseState.search_profiles.slice()); },
    get_all_schedules: function () { return call('get_all_schedules', arguments, () => JSON.parse(JSON.stringify(baseState.schedules))); },
    set_schedule: function (id, s) { return call('set_schedule', arguments, () => true); },
    get_stats: function () { return call('get_stats', arguments, () => JSON.parse(JSON.stringify(baseState.stats))); },
    get_all_stats: function () { return call('get_all_stats', arguments, () => JSON.parse(JSON.stringify(baseState.all_stats))); },
    refresh_balance: function () { return call('refresh_balance', arguments, () => ({ ok: true, stats: JSON.parse(JSON.stringify(baseState.stats)) })); },
    get_run_history: function () { return call('get_run_history', arguments, () => JSON.parse(JSON.stringify(baseState.history))); },
    get_background_logs: function () { return call('get_background_logs', arguments, () => baseState.background_logs); },
    open_stats_window: function () { return call('open_stats_window', arguments, () => true); },
    open_history_window: function () { return call('open_history_window', arguments, () => true); },
    open_background_logs_window: function () { return call('open_background_logs_window', arguments, () => true); },
    open_link: function (url) { return call('open_link', arguments, () => true); },
    main: function (pc, mobile, dailyOnly) { return call('main', arguments, () => ({ completed: true, stopped: false })); },
    run_all_accounts: function (includeDaily) { return call('run_all_accounts', arguments, () => baseState.batch_result); },
    stop: function () { return call('stop', arguments, () => true); },
    mark_ui_ready: function () { return call('mark_ui_ready', arguments, () => true); },
  };

  window.pywebview = { api: api };
})();
