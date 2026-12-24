"use strict";

function createWorkspaceReminders({ request, expired, localDate, ownId = () => undefined, busy = () => false }) {
  const sidebarSettings = document.querySelector("#sidebar-settings");
  const workspaceMenu = document.querySelector("#workspace-menu");
  const toggle = document.querySelector("#toggle-reminders");
  const status = document.querySelector("#reminders-status");
  const popup = document.querySelector("#reminder-popup");
  const settings = document.querySelector("#reminder-settings");
  const category = document.querySelector("#reminder-category");
  const priority = document.querySelector("#reminder-task-priority");
  const lead = document.querySelector("#reminder-lead");
  const duration = document.querySelector("#reminder-snooze");
  const taskLead = document.querySelector("#reminder-task-lead");
  const list = document.querySelector("#reminder-items");
  const overflow = document.querySelector("#reminder-overflow");
  const snooze = document.querySelector("#snooze-reminders");
  const dismiss = document.querySelector("#dismiss-reminders");
  const notifyToggle = document.querySelector("#toggle-reminder-notifications");
  const workspaces = new Map();
  // Background notifications (0103) carry constant text: lock screens and the
  // notification history must never show a title, a count, or a workspace.
  const NOTICE_TITLE = "FlowPilot";
  const NOTICE_BODY = "You have a reminder. Open FlowPilot to see it.";
  const NOTICE_TAG = "flowpilot-reminder";
  const WORKER = "/api/v2/workspace-sw.js";
  const SCOPE = "/api/v2/workspace";
  const defaults = { category: "both", priority: "all", lead: "15", duration: "5", taskLead: "0" };
  // Due dates are calendar dates; format them in UTC so the day never shifts.
  const dueFormat = new Intl.DateTimeFormat(undefined, {
    weekday: "long", month: "long", day: "numeric", timeZone: "UTC",
  });
  // Reminder choices and acknowledgements are saved in this browser only (0089). The
  // entry holds opaque IDs, keys, setting values and times, never titles or tokens. It
  // can only hide reminders the server has already authorized.
  const PREFIX = "flowpilot.reminders.v1.";
  const MAX_BYTES = 32_768;
  const MAX_WORKSPACES = 20;
  const MAX_KEYS = 100;
  const MAX_SNOOZE = 30 * 60_000;
  const UUID = "[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}";
  const WORKSPACE_ID = new RegExp(`^${UUID}$`);
  const TASK_KEY = new RegExp(`^task:${UUID}:(\\d{4})-(\\d{2})-(\\d{2})(:before)?$`);
  const EVENT_KEY = new RegExp(`^event:${UUID}:(.{1,40})$`);
  const UNSAVED = "Reminders work on this page, but this browser isn't saving your reminder choices.";
  let workspace;
  let session;
  let state;
  let owner;
  let saving = true;
  // The session whose saved entry was removed by Sign out in another tab. This page
  // keeps working in memory but must not write the entry back.
  let detached;
  let generation = 0;
  let timer;
  let expiryTimer;
  let pending;
  let shown = [];
  // Occurrence keys this tab has already shown on screen or announced. A snooze
  // removes its key, so the reminder can be announced again when it returns.
  const seen = new Set();
  let wakeTimer;
  // Each armWake call gets a token, so two overlapping calls never leave a timer
  // that clearTimeout can no longer reach.
  let wakeToken = 0;
  // Set when the last woken poll failed, so the next wake retries sooner.
  let wakeFailed = false;
  // A device clock a little ahead of the server's can wake before the server lists
  // an event. Retry briefly while such an event is still unannounced.
  const SKEW_WINDOW = 2 * 60_000;
  const SKEW_RETRY = 20_000;
  const FAILURE_RETRY = 5 * 60_000;

  function notificationsSupported() {
    return window.isSecureContext && "Notification" in window && "serviceWorker" in navigator;
  }

  function notifying() {
    return Boolean(workspace && state?.enabled && state.notify && notificationsSupported()
      && Notification.permission === "granted");
  }

  function registration() {
    return navigator.serviceWorker.getRegistration(SCOPE);
  }

  // Announce reminders that are new to this tab, once, while nobody is looking.
  function announce(items, background) {
    const fresh = items.filter(item => !seen.has(item.key));
    for (const item of items) seen.add(item.key);
    if (!fresh.length || !background || !notifying()) return;
    void registration().then(worker => worker?.showNotification(NOTICE_TITLE, {
      body: NOTICE_BODY, tag: NOTICE_TAG, renotify: false,
    })).catch(() => {});
  }

  function closeNotifications() {
    if (!notificationsSupported()) return;
    void registration().then(worker => worker?.getNotifications({ tag: NOTICE_TAG }))
      .then(notices => notices?.forEach(notice => notice.close())).catch(() => {});
  }

  function announcedOrSuppressed(prefix) {
    const match = key => key.startsWith(prefix);
    return [...seen].some(match) || [...state.dismissed].some(match)
      || [...state.snoozed.keys()].some(match);
  }

  // A hidden tab does not poll (0042). It waits once for the next moment a reminder
  // can appear: an event entering its lead time, a snooze ending, or local midnight,
  // when tasks become due and heads-ups start.
  async function armWake() {
    clearTimeout(wakeTimer);
    const token = ++wakeToken;
    if (!notifying() || !document.hidden || !session) return;
    const version = generation;
    const now = Date.now();
    const times = [...state.snoozed.values()].filter(until => until > now);
    if (wakeFailed) times.push(now + FAILURE_RETRY);
    if (state.preferences.category !== "events") {
      const today = new Date(now);
      times.push(new Date(today.getFullYear(), today.getMonth(), today.getDate() + 1).getTime());
    }
    if (state.preferences.category !== "tasks") {
      try {
        // The list starts with events already under way, so read as many as allowed.
        const page = await request("workspaces/" + encodeURIComponent(workspace)
          + "/work-events?limit=100", { headers: { "X-CSRF-Token": session.csrf_token } });
        if (token !== wakeToken || version !== generation || !document.hidden || !notifying()) return;
        const leadTime = Number(state.preferences.lead) * 60_000;
        const instant = Date.now();
        for (const event of page.items) {
          const starts = Date.parse(event.data.starts_at);
          const opens = starts - leadTime;
          if (opens > instant) times.push(opens);
          else if (instant - opens < SKEW_WINDOW && starts > instant
            && !announcedOrSuppressed(`event:${event.id}:`)) {
            times.push(instant + SKEW_RETRY);
          }
        }
        // Unlisted events start no earlier than the last listed one. Wake by the time
        // the first of them could open, or after 15 minutes if that has passed.
        const last = page.items.at(-1);
        if (page.has_more && last) {
          const earliest = Date.parse(last.data.starts_at) - leadTime;
          times.push(earliest > Date.now() ? earliest : Date.now() + 15 * 60_000);
        }
      } catch (failure) {
        if (token !== wakeToken || version !== generation || expired(failure)) return;
        if (failure === 403 || failure === 404) {
          unavailable();
          return;
        }
        times.push(Date.now() + FAILURE_RETRY);
      }
    }
    if (token !== wakeToken || !times.length) return;
    clearTimeout(wakeTimer);
    const next = Math.min(...times);
    if (next >= session.expires_at * 1000) return;
    // Wake just after the moment, so the server already includes the reminder.
    wakeTimer = setTimeout(() => void poll(true), Math.max(1_000, next - Date.now() + 1_000));
  }

  function unavailable() {
    display([], false);
    clearTimeout(wakeTimer);
    closeNotifications();
    state.enabled = false;
    syncSettings();
    forgetWorkspace(workspace);
    status.textContent = "Reminders are unavailable for this workspace.";
  }

  function clearPopup() {
    clearTimeout(expiryTimer);
    // Don't strand keyboard focus on a removed reminder button.
    if (popup.contains(document.activeElement)) restoreReminderFocus();
    popup.hidden = true;
    list.replaceChildren();
    overflow.hidden = true;
    shown = [];
  }

  function stop() {
    generation += 1;
    clearTimeout(timer);
    clearTimeout(wakeTimer);
    pending?.abort();
    pending = undefined;
    clearPopup();
  }

  function utcDay(value) {
    const [year, month, day] = value.split("-").map(Number);
    return Date.UTC(year, month - 1, day);
  }

  // A task due after the polled day is a heads-up with its own key, so dismissing
  // it still leaves the due-day reminder (0090).
  function taskItem(task, day) {
    const days = Math.round((utcDay(task.due_date) - utcDay(day)) / 86_400_000);
    const label = days <= 0 ? "Due today" : days === 1 ? "Due tomorrow"
      : "Due " + dueFormat.format(utcDay(task.due_date));
    return {
      id: task.id, title: task.title, due_date: task.due_date, label,
      key: `task:${task.id}:${task.due_date}` + (days > 0 ? ":before" : ""),
    };
  }

  function render(page, day, background) {
    const now = Date.now();
    const upcoming = page.events.filter(event => Date.parse(event.starts_at) > now);
    const items = [
      ...page.tasks.filter(task => task.due_date >= day).map(task => taskItem(task, day)),
      ...upcoming.map(event => ({
        ...event,
        key: `event:${event.id}:${event.starts_at}`,
        label: "Starts " + new Intl.DateTimeFormat(undefined, {
          hour: "numeric", minute: "2-digit", timeZoneName: "short",
        }).format(new Date(event.starts_at)),
      })),
    ];
    for (const [key, until] of state.snoozed) {
      if (until <= now) state.snoozed.delete(key);
    }
    const visible = items.filter(item => !suppressed(item.key));
    announce(visible, background);
    display(visible, page.has_more);
  }

  function suppressed(key) {
    return state.dismissed.has(key) || state.snoozed.get(key) > Date.now();
  }

  // When an occurrence stops mattering: the end of its due day (a heads-up: the
  // start of its due day), or an event's start.
  function keyEnd(key) {
    const task = TASK_KEY.exec(key);
    if (task) {
      const end = Number(task[3]) + (task[4] ? 0 : 1);
      return new Date(Number(task[1]), Number(task[2]) - 1, end).getTime();
    }
    const event = EVENT_KEY.exec(key);
    return event ? Date.parse(event[1]) : NaN;
  }

  function live(key, now) {
    return typeof key === "string" && keyEnd(key) > now;
  }

  function allowed(control, value) {
    return typeof value === "string" && [...control.options].some(option => option.value === value);
  }

  function storage() {
    try {
      return window.localStorage;
    } catch {
      return null;
    }
  }

  function readAll() {
    if (!owner) return {};
    try {
      const raw = storage()?.getItem(PREFIX + owner);
      if (!raw || raw.length > MAX_BYTES) return {};
      const parsed = JSON.parse(raw)?.workspaces;
      return parsed && typeof parsed === "object" && !Array.isArray(parsed) ? parsed : {};
    } catch {
      return {};
    }
  }

  // Treat the stored entry as untrusted: keep only known values and live keys.
  function sanitize(entry, now = Date.now()) {
    const data = entry && typeof entry === "object" && !Array.isArray(entry) ? entry : {};
    const stored = data.preferences && typeof data.preferences === "object" ? data.preferences : {};
    const controls = { category, priority, lead, duration, taskLead };
    const preferences = {};
    for (const [name, control] of Object.entries(controls)) {
      preferences[name] = allowed(control, stored[name]) ? stored[name] : defaults[name];
    }
    const dismissed = new Set((Array.isArray(data.dismissed) ? data.dismissed : [])
      .slice(0, MAX_KEYS).filter(key => live(key, now)));
    const snoozed = new Map();
    const snoozes = data.snoozed && typeof data.snoozed === "object" && !Array.isArray(data.snoozed)
      ? Object.entries(data.snoozed).slice(0, MAX_KEYS) : [];
    for (const [key, until] of snoozes) {
      if (live(key, now) && Number.isFinite(until) && until > now) {
        snoozed.set(key, Math.min(until, now + MAX_SNOOZE));
      }
    }
    const touched = Number.isFinite(data.touched) ? Math.min(data.touched, now) : 0;
    return {
      enabled: data.enabled === true, notify: data.notify === true, preferences, dismissed, snoozed,
      touched,
    };
  }

  function serialize(entry, touched) {
    const now = Date.now();
    return {
      enabled: entry.enabled,
      notify: entry.notify === true,
      preferences: { ...entry.preferences },
      dismissed: [...entry.dismissed].filter(key => live(key, now)).slice(-MAX_KEYS),
      snoozed: Object.fromEntries([...entry.snoozed]
        .filter(([key, until]) => live(key, now) && until > now).slice(-MAX_KEYS)),
      touched,
    };
  }

  function writeAll(entries) {
    try {
      const store = storage();
      if (!store) throw new Error("unavailable");
      // Keep the most recently used workspaces that fit.
      const ids = Object.keys(entries)
        .sort((a, b) => entries[b].touched - entries[a].touched).slice(0, MAX_WORKSPACES);
      let value;
      do {
        value = JSON.stringify({ workspaces: Object.fromEntries(ids.map(id => [id, entries[id]])) });
      } while (value.length > MAX_BYTES && ids.pop());
      store.setItem(PREFIX + owner, value);
      saving = true;
    } catch {
      saving = false;
    }
  }

  function persist() {
    if (!owner || !workspace || !state || (detached && detached === session)) return;
    const now = Date.now();
    const entries = {};
    for (const [id, entry] of Object.entries(readAll())) {
      if (!WORKSPACE_ID.test(id) || id === workspace) continue;
      const kept = sanitize(entry, now);
      entries[id] = serialize(kept, kept.touched);
    }
    // Another tab may have acknowledged reminders since this one last read.
    const stored = sanitize(readAll()[workspace], now);
    for (const key of stored.dismissed) state.dismissed.add(key);
    for (const [key, until] of stored.snoozed) {
      if (!(state.snoozed.get(key) >= until)) state.snoozed.set(key, until);
    }
    entries[workspace] = serialize(state, now);
    writeAll(entries);
  }

  function forgetWorkspace(id) {
    if (!owner) return;
    const entries = readAll();
    if (!(id in entries)) return;
    delete entries[id];
    for (const [key, entry] of Object.entries(entries)) {
      const kept = sanitize(entry);
      if (WORKSPACE_ID.test(key)) entries[key] = serialize(kept, kept.touched);
      else delete entries[key];
    }
    writeAll(entries);
  }

  function load(id) {
    const entry = owner ? readAll()[id] : undefined;
    if (entry === undefined) return workspaces.get(id);
    const loaded = sanitize(entry);
    workspaces.set(id, loaded);
    return loaded;
  }

  function note(message) {
    const text = saving ? message : [message, UNSAVED].filter(Boolean).join(" ");
    // Rewriting the same status would make screen readers announce it on every poll.
    if (status.textContent !== text) status.textContent = text;
  }

  function display(next, hasMore) {
    // Leave the live region alone on polls that didn't change the visible items.
    if (next.length !== shown.length || next.some((item, index) =>
      item.key !== shown[index].key || item.title !== shown[index].title || item.label !== shown[index].label
    )) {
      const focused = document.activeElement;
      const oldIndex = list.contains(focused) ? shown.findIndex(item =>
        item.key === focused.closest("li")?.dataset.key) : -1;
      const action = focused?.dataset.reminderAction;
      const groupFocused = focused === snooze || focused === dismiss;
      list.replaceChildren(...next.map(item => {
        const row = document.createElement("li");
        row.dataset.key = item.key;
        const title = document.createElement("strong");
        const label = document.createElement("span");
        title.textContent = item.title;
        label.textContent = item.label;
        const actions = document.createElement("div");
        actions.className = "actions";
        for (const name of ["Snooze", "Dismiss"]) {
          const button = document.createElement("button");
          button.type = "button";
          button.textContent = name;
          button.className = "btn-quiet";
          button.setAttribute("aria-label", name + " " + item.title);
          button.dataset.reminderAction = name;
          button.addEventListener("click", () => {
            if (row.isConnected) applyAction(name, item.key);
          });
          actions.append(button);
        }
        const event = item.key.startsWith("event:");
        // Yellow means due today; a heads-up for a later day is not (0090).
        const tone = event ? "event" : item.key.endsWith(":before") ? "" : "due";
        row.append(stripHolder(event ? "calendar" : "work", tone), title, label, actions);
        return row;
      }));
      if (oldIndex >= 0 && action && next.length) {
        const retained = next.findIndex(item => item.key === shown[oldIndex].key);
        const index = retained >= 0 ? retained : Math.min(oldIndex, next.length - 1);
        list.children[index].querySelector(`[data-reminder-action="${action}"]`).focus();
      } else if (!next.length && (oldIndex >= 0 || groupFocused)) {
        restoreReminderFocus();
      }
    }
    shown = next;
    overflow.hidden = !hasMore;
    popup.hidden = !shown.length;
    scheduleExpiry();
  }

  function scheduleExpiry() {
    clearTimeout(expiryTimer);
    const now = new Date();
    const midnight = new Date(now.getFullYear(), now.getMonth(), now.getDate() + 1).getTime();
    const cutoffs = shown.map(item => item.starts_at ? Date.parse(item.starts_at) : midnight);
    if (!cutoffs.length) return;
    // End an occurrence on time even when the network request takes longer.
    expiryTimer = setTimeout(() => {
      const day = localDate();
      const instant = Date.now();
      // At midnight, drop yesterday's tasks and relabel and rekey the heads-ups.
      display(shown
        .filter(item => item.starts_at ? Date.parse(item.starts_at) > instant : item.due_date >= day)
        .map(item => item.starts_at ? item : taskItem(item, day))
        .filter(item => !suppressed(item.key)), !overflow.hidden);
      if (!pending) {
        clearTimeout(timer);
        void poll();
      }
    }, Math.max(1, Math.min(...cutoffs) - now.getTime()));
  }

  function restoreReminderFocus() {
    // Reminders may appear before the person opens Settings or the phone menu.
    const settingsControl = sidebarSettings.open ? toggle : sidebarSettings.querySelector("summary");
    if (settingsControl.getClientRects().length) settingsControl.focus();
    else if (workspaceMenu.getClientRects().length) workspaceMenu.focus();
    else document.querySelector("#toggle-rail").focus();
  }

  function syncSettings() {
    const preferences = state?.preferences ?? defaults;
    sidebarSettings.hidden = !workspace;
    toggle.setAttribute("aria-pressed", String(Boolean(state?.enabled)));
    category.value = preferences.category;
    priority.value = preferences.priority;
    priority.disabled = preferences.category === "events";
    taskLead.value = preferences.taskLead;
    taskLead.disabled = preferences.category === "events";
    lead.value = preferences.lead;
    lead.disabled = preferences.category === "tasks";
    duration.value = preferences.duration;
    snooze.textContent = `Snooze ${preferences.duration} minutes`;
    notifyToggle.disabled = !state?.enabled || !notificationsSupported();
    notifyToggle.setAttribute("aria-pressed", String(notifying()));
  }

  // `woken` is a hidden tab's single timed check (0103); otherwise only a visible tab polls.
  async function poll(woken = false) {
    if (!workspace || !state?.enabled || (document.hidden && !woken) || pending) return;
    if (session.expires_at * 1000 <= Date.now()) {
      expired(401);
      return;
    }
    if (!woken && busy()) {
      clearTimeout(timer);
      timer = setTimeout(poll, 500);
      return;
    }
    const version = generation;
    const controller = new AbortController();
    pending = controller;
    const timeout = setTimeout(() => controller.abort(), 20_000);
    const day = localDate();
    const preferences = state.preferences;
    const query = new URLSearchParams({ local_date: day });
    if (preferences.category !== defaults.category) query.set("category", preferences.category);
    if (preferences.category !== "events" && preferences.priority !== defaults.priority) {
      query.set("task_priority", preferences.priority);
    }
    if (preferences.category !== "events" && preferences.taskLead !== defaults.taskLead) {
      query.set("task_lead_days", preferences.taskLead);
    }
    if (preferences.category !== "tasks" && preferences.lead !== defaults.lead) {
      query.set("event_lead_minutes", preferences.lead);
    }
    let delay = 30_000;
    try {
      const page = await request("workspaces/" + encodeURIComponent(workspace)
        + "/reminders?" + query, {
        headers: { "X-CSRF-Token": session.csrf_token }, signal: controller.signal,
      });
      if (version !== generation || (document.hidden && !woken)) return;
      if (session.expires_at * 1000 <= Date.now()) {
        expired(401);
        return;
      }
      if (woken) wakeFailed = false;
      if (day === localDate()) {
        render(page, day, woken || document.hidden || !document.hasFocus());
        note("");
      } else {
        display([], false);
        delay = 1;
      }
    } catch (failure) {
      if (version !== generation || expired(failure)) return;
      display([], false);
      if (failure === 403 || failure === 404) {
        unavailable();
      } else {
        if (woken) wakeFailed = true;
        status.textContent = "Reminders could not refresh. Retrying shortly.";
      }
    } finally {
      clearTimeout(timeout);
      if (version === generation) {
        pending = undefined;
        if (state.enabled && !document.hidden) timer = setTimeout(poll, delay);
        else if (state.enabled && document.hidden) void armWake();
      }
    }
  }

  function select(id, currentSession) {
    const nextOwner = id ? ownId() : undefined;
    if (id === workspace && currentSession === session && nextOwner === owner) return;
    stop();
    if (id !== workspace) seen.clear();
    workspace = id;
    session = currentSession;
    owner = nextOwner;
    state = id ? load(id) : undefined;
    if (notifying()) void navigator.serviceWorker.register(WORKER, { scope: SCOPE }).catch(() => {});
    settings.open = false;
    syncSettings();
    status.textContent = "";
    wakeFailed = false;
    // A tab opened or restored while hidden checks once if notifications are on, so
    // reminders already due are announced; after that it only wakes (0103).
    if (!document.hidden) void poll();
    else if (notifying()) void poll(true);
  }

  function ensureState() {
    if (!state) {
      state = {
        enabled: false, notify: false, preferences: { ...defaults }, dismissed: new Set(),
        snoozed: new Map(),
      };
      workspaces.set(workspace, state);
    }
  }

  function applyEnabled() {
    syncSettings();
    note(state.enabled ? "Checking for reminders…" : "Reminders off.");
    if (state.enabled) void poll();
    else {
      stop();
      closeNotifications();
    }
  }

  // Restart polling only when the request would change.
  function applyPreferences(previous) {
    syncSettings();
    const current = state.preferences;
    if (previous.category === current.category && previous.priority === current.priority
      && previous.lead === current.lead && previous.taskLead === current.taskLead) return;
    stop();
    note(state.enabled ? "Checking for reminders…" : "");
    void poll();
  }

  toggle.addEventListener("click", () => {
    if (!workspace) return;
    ensureState();
    state.enabled = !state.enabled;
    persist();
    applyEnabled();
  });

  notifyToggle.addEventListener("click", async () => {
    if (!workspace || !state?.enabled) return;
    const id = workspace;
    // Follow what the button shows: if the browser's permission was withdrawn, a click
    // asks again instead of turning off a choice that no longer works.
    if (notifying()) {
      state.notify = false;
      persist();
      clearTimeout(wakeTimer);
      closeNotifications();
      syncSettings();
      note("Background notifications off.");
      return;
    }
    if (!notificationsSupported()) {
      syncSettings();
      note("Background notifications aren't available in this browser. In-app reminders still work.");
      return;
    }
    // Ask inside the click: browsers allow the prompt only after a person's action.
    const permission = Notification.permission === "default"
      ? await Notification.requestPermission() : Notification.permission;
    if (id !== workspace || !state?.enabled) return;
    if (permission !== "granted") {
      if (state.notify) {
        state.notify = false;
        persist();
      }
      syncSettings();
      note("Your browser blocks FlowPilot notifications. Allow them in this site's browser settings.");
      return;
    }
    try {
      await navigator.serviceWorker.register(WORKER, { scope: SCOPE });
    } catch {
      if (id !== workspace) return;
      syncSettings();
      note("Background notifications aren't available in this browser. In-app reminders still work.");
      return;
    }
    if (id !== workspace || !state?.enabled) return;
    state.notify = true;
    persist();
    syncSettings();
    note("Background notifications on. They appear only while FlowPilot is open in a tab.");
  });

  sidebarSettings.addEventListener("toggle", () => {
    // The expanded form may stretch past the top of the viewport.
    if (sidebarSettings.open) sidebarSettings.scrollIntoView({ block: "nearest" });
  });

  settings.addEventListener("change", () => {
    if (!workspace) return;
    ensureState();
    const previous = state.preferences;
    state.preferences = {
      category: category.value, priority: priority.value, lead: lead.value, duration: duration.value,
      taskLead: taskLead.value,
    };
    persist();
    applyPreferences(previous);
  });

  // Copy what another tab saved into this one; return the earlier choices.
  function adoptStored() {
    const stored = sanitize(readAll()[workspace]);
    ensureState();
    const previous = { enabled: state.enabled, preferences: state.preferences };
    state.enabled = stored.enabled;
    state.notify = stored.notify;
    state.preferences = stored.preferences;
    state.dismissed = stored.dismissed;
    state.snoozed = stored.snoozed;
    return previous;
  }

  // The storage event fires in the other tabs of this browser, not the one that wrote.
  window.addEventListener("storage", event => {
    if (!owner || !workspace || (event.key !== null && event.key !== PREFIX + owner)) return;
    // Sign out in another tab removed the entry: stop saving from this page.
    const removed = event.key === null || event.newValue === null;
    if (removed) detached = session;
    const previous = adoptStored();
    if (!notifying()) {
      clearTimeout(wakeTimer);
      if (removed) closeNotifications();
    }
    if (previous.enabled !== state.enabled) applyEnabled();
    else if (state.enabled) {
      applyPreferences(previous.preferences);
      if (!popup.hidden) display(shown.filter(item => !suppressed(item.key)), !overflow.hidden);
    } else syncSettings();
    // A hidden tab does not poll, so choices from another tab re-arm its single wake.
    if (document.hidden) void armWake();
  });

  function applyAction(name, key) {
    const affected = key ? shown.filter(item => item.key === key) : shown;
    if (!affected.length) return;
    const subject = key ? "Reminder" : "Reminders";
    if (name === "Snooze") {
      const minutes = state.preferences.duration;
      const until = Date.now() + Number(minutes) * 60_000;
      for (const item of affected) {
        state.snoozed.set(item.key, until);
        seen.delete(item.key);
      }
      status.textContent = `${subject} snoozed for ${minutes} minutes.`;
    } else {
      for (const item of affected) state.dismissed.add(item.key);
      status.textContent = `${subject} dismissed.`;
    }
    persist();
    note(status.textContent);
    display(key ? shown.filter(item => item.key !== key) : [], !overflow.hidden);
  }

  snooze.addEventListener("click", () => applyAction("Snooze"));
  dismiss.addEventListener("click", () => applyAction("Dismiss"));

  document.addEventListener("visibilitychange", () => {
    if (document.hidden) {
      stop();
      status.textContent = "";
      void armWake();
    } else {
      clearTimeout(wakeTimer);
      // Pick up anything another tab saved while this one was hidden.
      if (owner && workspace && readAll()[workspace] !== undefined) {
        adoptStored();
        syncSettings();
      }
      void poll();
    }
  });

  return {
    select,
    clear() {
      workspaces.clear();
      select(undefined, undefined);
    },
    // Sign out and Reset session remove every saved reminder entry in this browser.
    forget() {
      clearTimeout(wakeTimer);
      if (notificationsSupported()) {
        void registration().then(async worker => {
          (await worker?.getNotifications({ tag: NOTICE_TAG }))?.forEach(notice => notice.close());
          await worker?.unregister();
        }).catch(() => {});
      }
      try {
        const store = storage();
        if (!store) return;
        for (let index = store.length - 1; index >= 0; index -= 1) {
          const key = store.key(index);
          if (key?.startsWith(PREFIX)) store.removeItem(key);
        }
      } catch {
        // Nothing to remove when storage is unavailable.
      }
    },
  };
}
