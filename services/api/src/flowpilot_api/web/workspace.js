"use strict";

const paletteControl = document.querySelector("#workspace-palette");
// A cached shell from the previous release may not include the chooser yet.
if (paletteControl) {
  const paletteStorageKey = "flowpilot.appearance.palette";
  const defaultPalette = "rose-mint";

  function applyWorkspacePalette(value) {
    const allowed = [...paletteControl.options].some(option => option.value === value);
    const palette = allowed ? value : defaultPalette;
    paletteControl.value = palette;
    if (palette === defaultPalette) delete document.documentElement.dataset.palette;
    else document.documentElement.dataset.palette = palette;
  }

  try {
    applyWorkspacePalette(localStorage.getItem(paletteStorageKey));
  } catch {
    applyWorkspacePalette(defaultPalette);
  }

  paletteControl.addEventListener("change", () => {
    applyWorkspacePalette(paletteControl.value);
    try {
      if (paletteControl.value === defaultPalette) localStorage.removeItem(paletteStorageKey);
      else localStorage.setItem(paletteStorageKey, paletteControl.value);
    } catch {
      // Storage may be blocked. The chosen palette still works for this page.
    }
  });
  paletteControl.closest(".appearance-setting").hidden = false;
}

const sessionStatus = document.querySelector("#session-status");
const writeLimitStatus = document.querySelector("#write-limit-status");
// The server's exact detail for the account-wide write limit (0077). Feedback
// and AI keep their own messages for their own 429 limits.
const WRITE_LIMIT_DETAIL = "Too many changes in a short time. Wait a moment and try again.";
const signIn = document.querySelector("#sign-in");
const signOut = document.querySelector("#sign-out");
const resetSession = document.querySelector("#reset-session");
const signedInAccount = document.querySelector("#signed-in-account");
const firstRun = document.querySelector("#first-run");
const accountSubject = document.querySelector("#account-subject");
// Fixed provider sign-out URL from server configuration; absent when local-only.
const providerLogout = document.body.dataset.providerLogout;
const retrySession = document.querySelector("#retry-session");
const workspace = document.querySelector("#workspace");
const select = document.querySelector("#workspace-select");
const workspaceStatus = document.querySelector("#workspace-status");
const refreshWorkspaces = document.querySelector("#refresh-workspaces");
const form = document.querySelector("#create-workspace");
const newWorkspace = document.querySelector("#new-workspace");
const workTools = document.querySelector("#work-tools");
const filterSummary = document.querySelector("#filter-summary");
const nameInput = document.querySelector("#workspace-name");
const createButton = form.querySelector("button");
const createStatus = document.querySelector("#create-status");
const showToday = document.querySelector("#show-today");
const showWork = document.querySelector("#show-work");
const showInbox = document.querySelector("#show-inbox");
const showNotes = document.querySelector("#show-notes");
const showAccess = document.querySelector("#show-access");
const showCalendar = document.querySelector("#show-calendar");
const monthToggle = document.querySelector("#schedule-month-toggle");
const showData = document.querySelector("#show-data");
const dataPanel = document.querySelector("#data-panel");
const inboxPanel = document.querySelector("#inbox-panel");
const notesPanel = document.querySelector("#notes-panel");
const accessPanel = document.querySelector("#access-panel");
const invitationsPanel = document.querySelector("#invitations-panel");
const goToInvitations = document.querySelector("#go-to-invitations");
const workPanel = document.querySelector("#work-panel");
const viewNav = document.querySelector("#workspace-views");
const workHeading = document.querySelector("#work-heading");
const todayReviews = document.querySelector("#today-reviews");
const todayEvents = document.querySelector("#today-events");
const eventsStatus = document.querySelector("#today-events-status");
const eventItems = document.querySelector("#today-event-items");
const retryEvents = document.querySelector("#retry-today-events");
const openEvents = document.querySelector("#open-events");
const openBlockedTasks = document.querySelector("#open-blocked-tasks");
const openSchedule = document.querySelector("#open-schedule");
const scheduleDeadlines = document.querySelector("#schedule-deadlines");
const scheduleDeadlinesStatus = document.querySelector("#schedule-deadlines-status");
const scheduleDeadlineItems = document.querySelector("#schedule-deadline-items");
const retryScheduleDeadlines = document.querySelector("#retry-schedule-deadlines");
const moreScheduleDeadlines = document.querySelector("#more-schedule-deadlines");
const deadlineFilter = document.querySelector("#schedule-deadline-filter");
const deadlineFromDate = document.querySelector("#deadline-from-date");
const openDueTasks = document.querySelector("#open-due-tasks");
const scheduleEventsHeading = document.querySelector("#schedule-events-heading");
const scheduleLayoutGroup = document.querySelector("#schedule-layout");
const scheduleListButton = document.querySelector("#schedule-list");
const scheduleWeekButton = document.querySelector("#schedule-week-toggle");
const reviewsStatus = document.querySelector("#today-reviews-status");
const reviewItems = document.querySelector("#today-review-items");
const retryReviews = document.querySelector("#retry-today-reviews");
const reviewInInbox = document.querySelector("#review-in-inbox");
const workViewLabel = document.querySelector("#work-view-label");
const workView = document.querySelector("#work-view");
const workQuick = document.querySelector("#work-quick");
const workQuickDue = document.querySelector("#work-quick-due");
const workQuickPriority = document.querySelector("#work-quick-priority");
const savedTaskOption = new Option("Saved task", "saved-task");
const taskStatusFilter = document.querySelector("#task-status-filter");
const workTaskStatus = document.querySelector("#work-task-status");
// Work items hides completed and canceled work by default but keeps events (0105a).
const DEFAULT_TASK_STATUS = "unfinished_work";
const workPriority = document.querySelector("#work-priority");
const workSort = document.querySelector("#work-sort");
const workGroup = document.querySelector("#work-group");
const projectFilter = document.querySelector("#project-filter");
const projectCreate = document.querySelector("#project-create");
const workProject = document.querySelector("#work-project");
const createProject = document.querySelector("#create-project");
const projectName = document.querySelector("#project-name");
const saveProject = document.querySelector("#save-project");
const projectFeedback = document.querySelector("#project-feedback");
const workSearch = document.querySelector("#work-search");
const workSearchTitle = document.querySelector("#work-search-title");
const submitWorkSearch = document.querySelector("#submit-work-search");
const clearWorkSearch = document.querySelector("#clear-work-search");
const dueDateFilter = document.querySelector("#due-date-filter");
const dueFromDate = document.querySelector("#due-from-date");
const applyDueDate = document.querySelector("#apply-due-date");
const clearDueDate = document.querySelector("#clear-due-date");
const workStatus = document.querySelector("#work-status");
const items = document.querySelector("#work-items");
const more = document.querySelector("#more-work");
const retryWork = document.querySelector("#retry-work");
const newTask = document.querySelector("#new-task");
const taskEditor = document.querySelector("#task-editor");
const taskHeading = document.querySelector("#task-editor-heading");
const taskTitle = document.querySelector("#task-title");
const taskDescription = document.querySelector("#task-description");
const taskDueDate = document.querySelector("#task-due-date");
const taskProject = document.querySelector("#task-project");
const taskPriority = document.querySelector("#task-priority");
const taskRepeat = document.querySelector("#task-repeat");
const taskOptions = document.querySelector("#task-options");
const taskOptionsSummary = document.querySelector("#task-options-summary");
const taskRepeatInterval = document.querySelector("#task-repeat-interval");
const saveTask = document.querySelector("#save-task");
const cancelTask = document.querySelector("#cancel-task");
const taskFeedback = document.querySelector("#task-feedback");
const undoTaskStatus = document.querySelector("#undo-task-status");
const taskNotice = undoTaskStatus.parentElement;
const pageTitle = document.querySelector("#workspace-page-title");
const aboutFlowPilot = document.querySelector("#about-flowpilot");
const loginEnabled = document.body.dataset.loginEnabled === "true";
const taskTransitions = JSON.parse(document.body.dataset.taskTransitions);
// The 409 detail for a new rule on a task whose series already continued (0066).
const seriesContinuedDetail =
  "This task already created its next occurrence. Change the repeat rule on that task.";
const deadlineDateFormat = new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeZone: "UTC" });

let session;
let sessionVersion = 0;
let workVersion = 0;
let workFocusPending = false;
let reviewVersion = 0;
let eventVersion = 0;
// Today shows View blocked tasks only after a one-row check finds a visible blocked
// task (0087). The version drops late answers from an earlier workspace or view.
let blockedVersion = 0;
let blockedShortcut = false;
let scheduleDeadlineVersion = 0;
let scheduleDeadlineDate = "";
let nextDeadlineCursor;
let expiresTimer;
let nextCursor;
let loadingDueMore = false;
let workQuery = "";
let quickWorkView;
let dueFilterDate = "";
let ownId;
let editingTask;
let taskOpener;
let loadedTitle;
let loadedDescription;
let editorVersion = 0;
let taskUpdate;
// The canceled private item whose delete confirmation is open (0092): { row, actions, group, opener }.
let deleteConfirm;
// The last completion, so "Undo completion" can reopen it: { workspace, id, version, hadRepeat }.
let undoState;
// Changes made with the circles while their rows stay in place (0142):
// { saving, last, result, failed, reload, timer }.
let held;
// The last press on a circle, or on the Undo after it: { id, keyboard, at }.
let quickPress;
// Which list the rows on screen belong to, and whether they only wait for its next answer.
let shownList;
let keptRows = false;
// Set while the list closes its gaps, so the message and Undo stay as they are.
let keepNotice = false;
let workspaceView = "work";
// Schedule's layout (0067): "list" or "week". Kept for this tab only; reset on sign-out.
let scheduleLayout = "list";
let inboxSaving = false;
let notesBusy = false;
let accessSaving = false;
let invitationSaving = false;
let dataSaving = false;
let workspaceSelectionBusy = false;
// True until a load lists a workspace, and again after a load lists none or fails
// (the select is then empty): the views stay hidden and only the setup shows (0079).
let noWorkspaces = true;
let suggestedWorkspaceName = false;
let projects = [];
let projectsWorkspace = "";
let projectVersion = 0;
let projectSaving = false;

const inbox = createWorkspaceInbox({
  request,
  expired,
  writeLimitProblem,
  writeAdmitted,
  lockWorkNavigation(locked) {
    inboxSaving = locked;
    syncWorkControls();
  },
  denyWrites: clearWorkspaceWriteHint,
  openWork(workId) {
    openWorkItems("", workId);
  },
});

const notes = createWorkspaceNotes({
  request,
  expired,
  openReview(proposal) { switchWorkspaceView("inbox", proposal); },
  lockNavigation(locked) {
    notesBusy = locked;
    syncWorkControls();
  },
  denyWrites: clearWorkspaceWriteHint,
});

const events = createWorkspaceEvents({
  request,
  expired,
  context() {
    if (!canWriteWork() || workspaceSelectionBusy) return;
    return { path: "workspaces/" + encodeURIComponent(select.value), csrf: session.csrf_token };
  },
  day: () => week.selectedDay(),
  reload(message, restoreFocus, finished) {
    if (isAgendaView()) {
      loadWorkView();
      events.showFeedback(message);
      workHeading.focus();
      return;
    }
    // A canceled event leaves the default list; say where it went (0105a).
    if (finished && selectedTaskStatus() === DEFAULT_TASK_STATUS) {
      message += " To see it, choose Any status in Task status.";
    }
    void loadWork(false, "", message, "", restoreFocus ? focusWorkResult : undefined);
  },
  offerReload() { retryWork.hidden = false; },
  focusRetry: focusRetryWork,
  focusLost,
  deny(status) {
    clearDeniedWork(status);
    events.showFeedback("You no longer have permission to save this event.");
  },
  syncControls: syncWorkControls,
});

const reminders = createWorkspaceReminders({
  // The panel is above the list, so it waits while finished rows are held in place (0142).
  request, expired, localDate, ownId: () => ownId, busy: () => Boolean(held) || keptRows,
});
const place = createWorkspacePlace();
// A reopen that could not run yet (no profile or workspace list) waits for the next
// successful load, unless the person chooses where to be first (#117 audit F2, FP-078).
let placePending = false;
// Every control that is such a choice. The due date filter, the Schedule layout and Today's
// shortcuts are not listed: they appear only after one of these.
const PLACE_CHOICES = {
  change: "#workspace-select, #work-view, #task-status-filter select",
  click: "#workspace-views button, #manage-access, #show-data, #project-destinations button,"
    + " #work-quick button, #reset-scope, #clear-work-search",
  submit: "#quick-search-form, #work-search",
};
for (const [type, controls] of Object.entries(PLACE_CHOICES)) {
  // Capture, so the choice counts before the control's own handler loads anything.
  workspace.addEventListener(type, event => {
    if (event.target.closest(controls)) placePending = false;
  }, true);
}
const PLACE_VIEWS = ["today", "work", "inbox", "notes"];

const week = createWorkspaceWeek({
  request,
  expired,
  context() {
    // Not gated on workspaceSelectionBusy: loadWorkspaces renders the new selection while busy.
    if (!session || !select.value || !isAgendaView()) return;
    return "workspaces/" + encodeURIComponent(select.value);
  },
  denied: clearDeniedFocus,
  openItem: openSavedItem,
  openDueFrom(date) {
    dueFilterDate = dueFromDate.value = date;
    workView.value = "due";
    loadWorkView();
    workView.focus();
  },
});

const sharing = createWorkspaceSharing({
  request,
  expired,
  focusLost,
  context() {
    const option = select.selectedOptions[0];
    if (!canWriteWork() || workspaceSelectionBusy || workspaceView !== "work") return;
    return { path: "workspaces/" + encodeURIComponent(option.value), name: option.textContent };
  },
  syncControls: syncWorkControls,
  reload(message) { void loadWork(false, "", "", message); },
  offerReload() { retryWork.hidden = false; },
  deny(status) {
    clearDeniedWork(status);
    sharing.showFeedback("You no longer have permission to share this item.");
  },
});

const checklist = createWorkspaceChecklist({
  request,
  expired,
  focusLost,
  focusRetry: focusRetryWork,
  context() {
    if (!session || !select.value || workspaceSelectionBusy) return;
    return "workspaces/" + encodeURIComponent(select.value);
  },
  ownId: () => ownId,
  canWrite: canWriteWork,
  locked: () => Boolean(taskUpdate) || !taskEditor.hidden || events.locked() || sharing.locked(),
  syncControls: syncWorkControls,
  deny(status) {
    clearDeniedWork(status);
    taskFeedback.textContent = "You no longer have permission to change this checklist.";
  },
  offerReload() { retryWork.hidden = false; },
  detached(message) {
    taskFeedback.textContent = message;
    retryWork.hidden = false;
  },
});

const access = createWorkspaceAccess({
  request,
  expired,
  lockNavigation(locked) {
    accessSaving = locked;
    syncWorkControls();
  },
  deny: clearWorkspaceWriteHint,
  async refreshContext(message, member) {
    const option = select.selectedOptions[0];
    if (member?.active) {
      option.dataset.role = member.role;
      loadSelectedWorkspaceView();
      access.showFeedback(message);
      return;
    }
    if (member) option.remove();
    else clearWorkspaceWriteHint();
    const version = sessionVersion;
    const loading = loadWorkspaces();
    access.showFeedback(message);
    const loaded = await loading;
    if (version !== sessionVersion) return;
    access.showFeedback(message);
    // Losing the last workspace, or a failed reload, hides the access panel (0079).
    // Report the change next to the workspace status instead, as Your data does.
    if (accessPanel.hidden) {
      workspaceStatus.textContent = loaded ? message : `${message} Could not load workspaces.`;
      (select.disabled ? nameInput : select).focus();
    }
  },
});

const data = createWorkspaceData({
  request,
  expired,
  lockNavigation(locked) {
    dataSaving = locked;
    syncWorkControls();
  },
  async workspaceRemoved(id, message) {
    const version = sessionVersion;
    // An earlier "Invitation accepted." would sit next to the removal (2026-12-14 live check).
    invitations.showFeedback("");
    for (const option of select.options) if (option.value === id) option.remove();
    workspaceView = "work";
    syncWorkspaceNavigation();
    const loaded = await loadWorkspaces();
    if (version !== sessionVersion) return;
    // Keep a failed reload visible next to the confirmed removal.
    workspaceStatus.textContent = loaded ? message : `${message} Could not load workspaces.`;
    // With no workspace left the select is disabled; focus the create form instead.
    (select.disabled ? nameInput : select).focus();
  },
});

const invitations = createWorkspaceInvitations({
  request,
  expired,
  lockNavigation(locked) {
    invitationSaving = locked;
    syncWorkControls();
  },
  registered(id) {
    ownId = id;
    invitations.show(id, session.can_write);
    loadSelectedWorkspaceView();
  },
  async refreshWorkspace(preferred, message) {
    const version = sessionVersion;
    const loading = loadWorkspaces(undefined, preferred);
    invitations.showFeedback(message);
    const loaded = await loading;
    if (version !== sessionVersion) return;
    invitations.showFeedback(message);
    // A failed reload keeps the panel as it was, so re-read the list: the decided
    // invitation must not come back with live Accept and Decline buttons.
    if (loaded === false) invitations.reload();
  },
});

// Anything is imported into the open workspace, and only with write access to it.
const importTarget = () => (canWriteWork() && select.value ? select.value : undefined);
const gmail = createWorkspaceConnection({
  name: "gmail",
  label: "Gmail",
  words: GMAIL_WORDS,
  request,
  expired,
  target: importTarget,
  imported: () => inbox.reload(),
});
// Events are loaded when the person opens Today or Work items, so nothing reloads here.
const calendar = createWorkspaceConnection({
  name: "calendar",
  label: "Google Calendar",
  words: CALENDAR_WORDS,
  request,
  expired,
  target: importTarget,
});
// Ending Slack access also deletes its imported messages, so the inbox reloads.
const slack = createWorkspaceConnection({
  name: "slack",
  label: "Slack",
  words: SLACK_WORDS,
  request,
  expired,
  target: importTarget,
  imported: () => inbox.reload(),
  ended: () => inbox.reload(),
});
const pilotFeedback = createWorkspaceFeedback({
  request,
  expired,
  writeLimitProblem,
  writeAdmitted,
  currentScreen: () => (select.value ? workspaceView : "start"),
});

function clearWorkspaceWriteHint() {
  const option = select.selectedOptions[0];
  if (option) delete option.dataset.role;
}

function waitText(seconds) {
  if (!Number.isFinite(seconds) || seconds <= 0) return "a moment";
  const [size, unit] = seconds < 60 ? [1, "second"] : seconds < 3600 ? [60, "minute"] : [3600, "hour"];
  const count = Math.ceil(seconds / size);
  return `about ${count} ${unit}${count === 1 ? "" : "s"}`;
}

// The friendly text when a response is the account-wide write limit, else undefined.
async function writeLimitProblem(response) {
  if (response.status !== 429) return undefined;
  const error = await response.clone().json().catch(() => null);
  if (error?.detail !== WRITE_LIMIT_DETAIL) return undefined;
  const wait = waitText(Number(response.headers.get("Retry-After")));
  return `You're making changes faster than FlowPilot allows. Wait ${wait}, then try again.`;
}

// A successful counted change ends the account-wide limit notice.
function writeAdmitted() {
  writeLimitStatus.textContent = "";
}

async function request(path, options, onProblem) {
  const headers = new Headers(options?.headers);
  if (session && !headers.has("X-CSRF-Token")) headers.set("X-CSRF-Token", session.csrf_token);
  const response = await fetch("/api/v2/" + path, {
    credentials: "same-origin",
    cache: "no-store",
    ...options,
    headers,
  });
  if ((response.status === 409 || response.status === 422) && onProblem) {
    const error = await response.json().catch(() => null);
    onProblem(error?.detail);
  }
  if (response.status === 429) {
    const limited = await writeLimitProblem(response);
    if (limited) writeLimitStatus.textContent = limited;
  } else if (response.ok && (options?.method ?? "GET") !== "GET" && !path.endsWith("/search")) {
    // The title searches are read-only POSTs that the limit does not count.
    writeAdmitted();
  }
  if (!response.ok) throw response.status;
  if (response.status !== 204) return response.json();
}

function closeTaskEditor() {
  editorVersion += 1;
  editingTask = undefined;
  taskOpener = undefined;
  loadedTitle = loadedDescription = undefined;
  taskEditor.reset();
  taskOptionsSummary.textContent = "";
  taskOptions.open = false;
  taskEditor.hidden = true;
  delete taskEditor.dataset.mode;
  saveTask.disabled = false;
  cancelTask.disabled = false;
  taskTitle.readOnly = taskDescription.readOnly = taskDueDate.readOnly = false;
  // A message with Undo outlives the editor, and comes back when it closes.
  if (!keepNotice) taskFeedback.textContent = undoState?.message ?? "";
  if (undoState) floatNotice(true);
  syncWorkControls();
}

// With keep, the rows stay on screen until the next answer replaces them (0142).
function clearWork(keep = false) {
  workVersion += 1;
  workFocusPending = false;
  clearTimeout(held?.timer);
  held = undefined;
  loadingDueMore = false;
  keptRows = keep;
  retryWork.hidden = true;
  more.disabled = false;
  if (keep) {
    // They show what was before a change, so nothing in them works meanwhile.
    for (const entry of items.querySelectorAll(":scope > li > .work-entry[open]")) entry.open = false;
    for (const row of items.children) row.inert = true;
  } else {
    shownList = nextCursor = undefined;
    items.replaceChildren();
    workStatus.textContent = "";
    more.hidden = newTask.hidden = true;
  }
  taskUpdate = deleteConfirm = undefined;
  hideUndo();
  checklist.clear();
  events.clear();
  sharing.clear();
  closeTaskEditor();
}

function clearSession() {
  searchDialog.close();
  searchInput.value = "";
  sessionVersion += 1;
  reminders.clear();
  session = undefined;
  ownId = undefined;
  placePending = false;
  workspaceSelectionBusy = false;
  noWorkspaces = true;
  writeLimitStatus.textContent = "";
  clearTimeout(expiresTimer);
  inbox.signedOut();
  notes.clear();
  access.clear();
  data.clear();
  invitations.clear();
  pilotFeedback.clear();
  gmail.clear();
  calendar.clear();
  slack.clear();
  clearTodayLists();
  clearScheduleDeadlines();
  week.clear();
  scheduleLayout = "list";
  workspaceView = "work";
  resetWorkFilters();
  syncWorkspaceNavigation();
  clearWork();
  select.replaceChildren();
  syncWorkControls();
  workView.value = "all";
  workView.disabled = true;
  workspaceStatus.textContent = createStatus.textContent = "";
  form.reset();
  workTools.open = false;
  document.querySelector("#project-tools").open = false;
  showWorkspaceForm(true);
  newWorkspace.hidden = true;
  workspace.hidden = signOut.hidden = signIn.hidden = aboutFlowPilot.hidden = true;
  pageTitle.textContent = "Workspaces";
  retrySession.hidden = resetSession.hidden = true;
  signedInAccount.hidden = true;
  accountSubject.textContent = "";
  firstRun.hidden = true;
}

function signedOut(message) {
  clearSession();
  sessionStatus.textContent = message;
  signIn.hidden = aboutFlowPilot.hidden = !loginEnabled;
  if (loginEnabled) pageTitle.textContent = "Sign in to FlowPilot";
  // With provider sign-out, an expired session still offers ending the
  // provider session, which outlives FlowPilot's 15-minute session.
  if (providerLogout) signOut.hidden = false;
  else resetSession.hidden = false;
}

function expired(status) {
  if (status !== 401) return false;
  signedOut("Your session is unavailable. Sign in to open a workspace.");
  return true;
}

function canWriteWork() {
  const role = select.selectedOptions[0]?.dataset.role;
  return Boolean(session?.can_write && ownId && (role === "owner" || role === "member"));
}

function syncWorkspaceNavigation() {
  placeRail();
  const today = workspaceView === "today";
  viewNav.hidden = noWorkspaces;
  workPanel.hidden = noWorkspaces || (!today && workspaceView !== "work");
  inboxPanel.hidden = noWorkspaces || workspaceView !== "inbox";
  notesPanel.hidden = noWorkspaces || workspaceView !== "notes";
  accessPanel.hidden = noWorkspaces || workspaceView !== "access";
  dataPanel.hidden = noWorkspaces || workspaceView !== "data";
  syncCalendarNavigation();
  todayReviews.hidden = !today;
  syncBlockedShortcut();
  todayEvents.hidden = !today;
  workViewLabel.hidden = workView.hidden = today;
  showToday.setAttribute("aria-pressed", String(today));

  showInbox.setAttribute("aria-pressed", String(workspaceView === "inbox"));
  showNotes.setAttribute("aria-pressed", String(workspaceView === "notes"));
  showAccess.setAttribute("aria-pressed", String(workspaceView === "access"));
  showData.setAttribute("aria-pressed", String(workspaceView === "data"));
}

function loadSelectedWorkspaceView(review) {
  gmail.select();
  calendar.select();
  slack.select();
  reminders.select(session ? select.value || undefined : undefined, session);
  inbox.clear();
  notes.clear();
  access.clear();
  data.clear();
  clearTodayLists();
  clearScheduleDeadlines();
  week.clear();
  // Only task-bearing lists request the project catalog alongside their rows.
  const loadsProjectsWithRows = workspaceView === "today"
    || (workspaceView === "work" && !["events", "schedule"].includes(workView.value));
  if (session && select.value && !loadsProjectsWithRows) {
    const id = select.value;
    void loadProjects().catch(() => {
      if (select.value === id) projectFeedback.textContent = "Projects are unavailable.";
    });
  }
  if (workspaceView === "data") {
    clearWork();
    if (session && select.value) data.show(select.value, session.csrf_token, session.can_write);
  } else if (workspaceView === "inbox") {
    clearWork();
    if (session && select.value) inbox.show(select.value, session.csrf_token, canWriteWork(), review);
  } else if (workspaceView === "notes") {
    clearWork();
    if (session && select.value) notes.show(select.value, session.csrf_token, canWriteWork());
  } else if (workspaceView === "access") {
    clearWork();
    if (session && select.value) {
      access.show({
        id: ownId,
        role: select.selectedOptions[0]?.dataset.role,
        canWrite: session.can_write,
        path: "workspaces/" + encodeURIComponent(select.value),
      });
    }
  } else {
    loadWorkView();
    if (workspaceView === "today") {
      void loadTodayReviews();
      void loadTodayEvents();
    }
  }
  rememberPlace();
}

// Save where this person is, so the next load opens here (0105b). Workspace access,
// Your data and a saved-task view keep the last ordinary place instead.
function rememberPlace() {
  if (!session || !ownId || !select.value || workspaceSelectionBusy || placePending) return;
  const work = workView.value === "saved-task" ? undefined : {
    view: workView.value, status: workTaskStatus.value, priority: workPriority.value, sort: workSort.value,
  };
  if (work?.view === "schedule" && scheduleLayout !== "list") work.layout = scheduleLayout;
  place.remember(ownId, {
    workspace: select.value, view: PLACE_VIEWS.includes(workspaceView) ? workspaceView : undefined, work,
  });
}

// Apply a saved place to a listed workspace. Only offered option values are used.
function restorePlace(saved) {
  if (saved.view) workspaceView = saved.view;
  if (saved.work.view === "schedule" && ["week", "month"].includes(saved.work.layout)) {
    scheduleLayout = saved.work.layout;
  }
  const controls = { view: workView, status: workTaskStatus, priority: workPriority, sort: workSort };
  for (const [field, control] of Object.entries(controls)) {
    const value = saved.work[field];
    if (value !== undefined && value !== "saved-task"
      && [...control.options].some(option => option.value === value)) {
      control.value = value;
    }
  }
}

function switchWorkspaceView(view, review) {
  if (workspaceView === view) return;
  if (view !== "work") savedTaskOption.remove();
  quickWorkView = undefined;
  workspaceView = view;
  syncWorkspaceNavigation();
  loadSelectedWorkspaceView(review);
}

function syncWorkTools() {
  workTools.hidden = taskStatusFilter.hidden && workSearch.hidden;
  const labels = [];
  if (!taskStatusFilter.hidden) {
    labels.push(workTaskStatus.selectedOptions[0].textContent);
    if (workPriority.value) labels.push(workPriority.selectedOptions[0].textContent + " priority");
    if (workSort.value) labels.push("By " + workSort.selectedOptions[0].textContent.toLowerCase());
    if (workProject.value) labels.push(workProject.selectedOptions[0].textContent);
  }
  if (!workSearch.hidden && workQuery) labels.push("Search: " + workQuery);
  filterSummary.textContent = labels.join(" \u00b7 ");
}

function syncCalendarNavigation() {
  const month = isScheduleView() && scheduleLayout === "month";
  workHeading.textContent = month ? "Calendar" : workspaceView === "today" ? "Today" : "Work items";
  showWork.setAttribute("aria-pressed", String(workspaceView === "work" && !month));
  showCalendar.setAttribute("aria-pressed", String(month));
  monthToggle.setAttribute("aria-pressed", String(scheduleLayout === "month"));
}

function syncWorkControls() {
  syncCalendarNavigation();
  const eventLocked = events.locked();
  const sharingLocked = sharing.locked();
  const editorOpen = !taskEditor.hidden || eventLocked || sharingLocked;
  const workspaceLocked = workspaceSelectionBusy || projectSaving || notesBusy || eventLocked || sharingLocked
    || accessSaving || invitationSaving || dataSaving;
  select.disabled = workspaceLocked || !select.options.length;
  newWorkspace.disabled = createButton.disabled = refreshWorkspaces.disabled = workspaceLocked;
  nameInput.disabled = notesBusy || eventLocked || sharingLocked || accessSaving || invitationSaving;
  notesPanel.inert = accessPanel.inert = dataPanel.inert = workspaceSelectionBusy || invitationSaving;
  inboxPanel.inert = workPanel.inert = invitationSaving;
  const checklistPending = checklist.pending();
  invitationsPanel.inert = workspaceSelectionBusy || accessSaving || dataSaving || notesBusy || editorOpen
    || inboxSaving || taskUpdate === "pending" || checklistPending;
  goToInvitations.disabled = invitationsPanel.inert;
  workView.disabled = editorOpen || projectSaving || taskUpdate === "pending" || checklistPending
    || !select.value;
  const savedTask = workView.value === "saved-task";
  retryWork.textContent = savedTask ? "Retry " + savedItemNoun() : "Retry work list";
  workQuick.hidden = workspaceView !== "work" || workView.value !== "all";
  workQuickDue.disabled = workQuickPriority.disabled = workView.disabled || workspaceSelectionBusy
    || Boolean(taskUpdate) || Boolean(deleteConfirm) || loadingDueMore;
  workQuickDue.setAttribute("aria-pressed", String(quickWorkView?.kind === "due"));
  workQuickPriority.setAttribute("aria-pressed", String(quickWorkView?.kind === "priority"));
  workSearch.hidden = workspaceView !== "work" || isDueView() || isScheduleView() || savedTask
    || Boolean(quickWorkView);
  scheduleEventsHeading.hidden = !isScheduleView() || isAgendaView();
  scheduleLayoutGroup.hidden = !isScheduleView();
  scheduleListButton.setAttribute("aria-pressed", String(scheduleLayout === "list"));
  scheduleWeekButton.setAttribute("aria-pressed", String(scheduleLayout === "week"));
  workSearchTitle.disabled = submitWorkSearch.disabled = clearWorkSearch.disabled =
    workView.disabled || workspaceSelectionBusy;
  dueDateFilter.hidden = workspaceView !== "work" || workView.value !== "due";
  dueFromDate.disabled = applyDueDate.disabled = clearDueDate.disabled =
    workView.disabled || workspaceSelectionBusy;
  taskStatusFilter.hidden = !supportsTaskStatus();
  syncWorkTools();
  workTaskStatus.disabled = workPriority.disabled = workSort.disabled = submitWorkSearch.disabled;
  if (workGroup) workGroup.disabled = workSort.disabled;
  projectFilter.hidden = projectCreate.hidden = !supportsTaskStatus();
  createProject.hidden = !canWriteWork();
  workProject.disabled = saveProject.disabled = projectName.disabled =
    submitWorkSearch.disabled || !projectsWorkspace;
  taskProject.disabled = taskEditor.hidden || saveTask.disabled || !projectsWorkspace;
  taskPriority.disabled = taskEditor.hidden || saveTask.disabled;
  // A repeat rule needs a due date (the due-date listener also clears the rule).
  taskRepeat.disabled = taskPriority.disabled || !taskDueDate.value;
  taskRepeatInterval.disabled = taskRepeat.disabled || !taskRepeat.value;
  const navigationLocked = workView.disabled || inboxSaving || notesBusy || accessSaving || invitationSaving
    || dataSaving;
  showToday.disabled = showWork.disabled = showInbox.disabled = showNotes.disabled = navigationLocked;
  showCalendar.disabled = showAccess.disabled = showData.disabled = navigationLocked;
  reviewInInbox.disabled = showInbox.disabled;
  for (const button of reviewItems.querySelectorAll("button")) button.disabled = navigationLocked;
  openEvents.disabled = openSchedule.disabled = navigationLocked;
  monthToggle.disabled = scheduleListButton.disabled = scheduleWeekButton.disabled = navigationLocked;
  week.sync(navigationLocked);
  syncRail(navigationLocked);
  openDueTasks.disabled = navigationLocked || workspaceSelectionBusy;
  openBlockedTasks.disabled = navigationLocked || workspaceSelectionBusy;
  // An open delete confirmation locks the list like an open editor.
  const rowsLocked = checklist.blocked() || editorOpen || projectSaving || loadingDueMore
    || Boolean(deleteConfirm);
  newTask.disabled = Boolean(taskUpdate) || rowsLocked;
  undoTaskStatus.disabled = newTask.disabled || navigationLocked;
  events.disableCreate(newTask.disabled || workspaceSelectionBusy);
  retryWork.inert = eventLocked || sharingLocked;
  more.inert = retryWork.inert || ((isDueTasksView() || quickWorkView?.kind === "due")
    && (editorOpen || Boolean(taskUpdate)));
  for (const button of items.querySelectorAll("button")) {
    if (deleteConfirm?.group.contains(button)) {
      button.disabled = taskUpdate === "pending";
      continue;
    }
    // While one circle saves, the other circles keep working.
    if (held?.saving && button.matches(".row-action")) {
      button.disabled = rowsLocked || held.failed !== undefined || "saving" in button.dataset;
      continue;
    }
    button.disabled = newTask.disabled || Boolean(button.closest(".event-actions") && events.paused())
      || Boolean(button.closest(".sharing-actions") && sharing.paused())
      || Boolean(button.closest(".checklist") && checklist.blocked());
  }
  // Checkboxes and step fields are inputs, so the button loop above misses them.
  checklist.sync();
}

function openTaskEditor(task, opener = newTask) {
  if (!canWriteWork() || newTask.disabled || (!task && newTask.hidden)) return;
  closeTaskEditor();
  // The editor's own messages belong above it.
  floatNotice(false);
  editingTask = task;
  taskEditor.dataset.mode = task ? "edit" : "create";
  taskOpener = opener;
  taskHeading.textContent = task ? "Edit task" : "New task";
  saveTask.textContent = task ? "Save changes" : "Create task";
  taskTitle.value = task?.data.title ?? "";
  taskDescription.value = task?.data.description ?? "";
  // A task started from Today is due today, so it appears where it was created (FP-075).
  taskDueDate.value = task ? task.data.due_date ?? "" : workspaceView === "today" ? localDate() : "";
  selectTaskProject(task ? task.project_id ?? "" : selectedProject());
  taskPriority.value = task ? task.priority ?? "normal" : (selectedPriority() || "normal");
  taskRepeat.value = task?.repeat?.unit ?? "";
  taskRepeatInterval.value = String(task?.repeat?.interval ?? 1);
  taskOptions.open = Boolean(task || taskProject.value || taskPriority.value !== "normal");
  updateTaskOptions();
  // Textareas normalize line endings. Keep the saved text when it was left alone.
  loadedTitle = taskTitle.value;
  loadedDescription = taskDescription.value;
  taskEditor.hidden = false;
  syncWorkControls();
  taskTitle.focus();
}

// The circles (0142). A task done with its circle keeps its place, shown as completed, so
// the circles a person is already aiming at do not move. The list reloads and closes the
// gaps after HOLD_MS without a change, or when anything else reloads it.
const HOLD_MS = 3000;
// A second press this soon was aimed at what the page showed before.
const SAME_PRESS_MS = 500;
const LOOK_MS = 100;

// What was where (0142). A mouse or finger completes a task only if that task's circle has
// been under the same point for SAME_PRESS_MS. The page does not try to know what can move a
// row: it notes where every circle is ten times a second, and again at each press.
// Each look is { at, circles: Map of id to box, cover: the box of the message over the list }.
let looks = [];
// How far the person scrolled. Boxes include it, so scrolling is no movement, while a row
// that the page moved, or that a shorter page let slide, is.
let scrolledBy = 0;
let scrollSeen = { at: -Infinity, y: 0, height: 0, dragging: false };
// When the last mouse button or finger went down, and whether it still is.
let press = { at: -Infinity, down: false };

function countScrolling(now) {
  const y = window.scrollY;
  const height = document.documentElement.scrollHeight;
  const distance = y - scrollSeen.y;
  // The browser scrolls by itself when the page gets shorter than the scroll position.
  const cutShort = height < scrollSeen.height && y + window.innerHeight >= height - 1;
  // A flick or a smooth scroll goes on after the last input, so scrolling extends itself.
  if (distance && !cutShort && (scrollSeen.dragging || now - scrollSeen.at < 250)) {
    scrolledBy += distance;
    scrollSeen.at = now;
  }
  scrollSeen.y = y;
  scrollSeen.height = height;
}

function look() {
  const now = performance.now();
  countScrolling(now);
  if (document.hidden || !items.childElementCount) {
    looks = [];
    return;
  }
  const circles = new Map();
  // Nothing under an open dialog can be meant.
  if (!searchDialog.open) {
    // Only the rows within a screen of the visible part: a long list costs no more.
    const rows = items.children;
    const above = -window.innerHeight;
    const below = 2 * window.innerHeight;
    let first = 0;
    for (let end = rows.length; first < end;) {
      const middle = (first + end) >> 1;
      if (rows[middle].getBoundingClientRect().bottom < above) first = middle + 1;
      else end = middle;
    }
    for (let index = first; index < rows.length; index++) {
      const circle = rows[index].querySelector(".row-action");
      if (!circle) continue;
      const box = circle.getBoundingClientRect();
      if (box.top > below) break;
      circles.set(rows[index].dataset.workId, {
        left: box.left, right: box.right, top: box.top + scrolledBy, bottom: box.bottom + scrolledBy,
      });
    }
  }
  const cover = taskNotice.classList.contains("floating") ? taskNotice.getBoundingClientRect() : undefined;
  looks.push({ at: now, circles, cover });
  while (looks.length > 1 && looks[1].at < now - 3 * SAME_PRESS_MS) looks.shift();
}

function within(box, x, y) {
  return x >= box.left && x < box.right && y >= box.top && y < box.bottom;
}

// Whether this task's circle was under this point from half a second before the press on.
function wasSettled(id, { clientX: x, clientY: y, timeStamp }) {
  look();
  const began = Math.min(timeStamp, Math.max(press.at, timeStamp - 2 * SAME_PRESS_MS));
  for (const { at, circles, cover } of looks.slice().reverse()) {
    const box = circles.get(id);
    if (!box || !within(box, x, y + scrolledBy) || (cover && within(cover, x, y))) return false;
    if (at <= began - SAME_PRESS_MS) return true;
  }
  return false;
}

function circleWasHere({ clientX: x, clientY: y, timeStamp }) {
  return looks.some(({ at, circles }) => at >= timeStamp - SAME_PRESS_MS
    && Array.from(circles.values()).some(box => within(box, x, y + scrolledBy)));
}

setInterval(look, LOOK_MS);
for (const type of ["wheel", "touchmove"]) {
  document.addEventListener(type, () => { scrollSeen.at = performance.now(); }, { passive: true, capture: true });
}
document.addEventListener("keydown", event => {
  if (/^(Arrow|Page|Home$|End$|Tab$| $)/.test(event.key)) scrollSeen.at = performance.now();
}, true);
document.addEventListener("pointerdown", event => {
  // A press on the page's scroll bar reports the page itself.
  scrollSeen.dragging = event.target === document.documentElement;
  press = { at: event.timeStamp, down: true };
  look();
}, true);
for (const type of ["pointerup", "pointercancel"]) {
  document.addEventListener(type, () => {
    scrollSeen.dragging = press.down = false;
  }, true);
}
items.addEventListener("click", event => {
  // Keyboards and most assistive technology send no click count. They act on the focus.
  if (!event.detail) return;
  const circle = event.target.closest(".row-action");
  if (!circle && !event.target.closest(".work-entry > summary")) return;
  // A title may also have just taken a circle's place.
  if (circle ? wasSettled(circle.parentElement.dataset.workId, event) : !circleWasHere(event)) return;
  event.preventDefault();
  event.stopPropagation();
}, true);

// A click needs its row until the button or finger is up again.
async function pressEnds() {
  while (press.down && performance.now() - press.at < 2 * SAME_PRESS_MS) {
    await new Promise(resolve => setTimeout(resolve, 50));
  }
}

function tooSoon(event, since) {
  return event.timeStamp - since < SAME_PRESS_MS;
}

// Holding Enter down is one press: focus moves to Undo while the key still repeats.
document.addEventListener("keydown", event => {
  if (event.repeat && event.key === "Enter"
    && event.target.closest?.(".row-action, #undo-task-status")) event.preventDefault();
}, true);

// The message and Undo float over the page, so showing them moves no row.
function floatNotice(on) {
  taskNotice.classList.toggle("floating", on);
}

function requestTransition(workspaceId, id, version, target) {
  const path = "workspaces/" + encodeURIComponent(workspaceId) + "/work/"
    + encodeURIComponent(id) + "/transitions";
  return request(path, {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-CSRF-Token": session.csrf_token },
    body: JSON.stringify({ expected_version: version, target }),
  });
}

// The same task again, by a double click or a slip.
function pressedAgain(event, id) {
  return quickPress?.id === id && (event.detail > 1 || tooSoon(event, quickPress.at));
}

async function pressCircle(event, item, target, row) {
  const circle = event.currentTarget;
  // The same task again: resumed, then completed by one double click.
  if (pressedAgain(event, item.id)) return;
  if (!canWriteWork() || (taskUpdate && !held?.saving) || circle.disabled || !row.isConnected) return;
  quickPress = { id: item.id, keyboard: !event.detail, at: performance.now() };
  // The list was about to be replaced by an older answer: drop it, and ask again later.
  const dropped = dropReload();
  const batch = held ??= { saving: 0, reload: false };
  batch.reload ||= dropped;
  clearTimeout(batch.timer);
  batch.saving += 1;
  batch.last = item.id;
  circle.dataset.saving = "";
  taskUpdate = "pending";
  hideUndo();
  floatNotice(true);
  syncWorkControls();
  taskFeedback.textContent = "Updating task\u2026";
  const workspaceId = select.value;
  try {
    const updated = await requestTransition(workspaceId, item.id, item.version, target);
    // Another list, view, workspace or person replaced these rows.
    if (held !== batch) return;
    holdRow(row, updated);
    batch.reload ||= Boolean(updated.next_occurrence) || isDueView()
      || !statusShown(updated.data.status, selectedTaskStatus());
    if (batch.last === item.id) batch.result = { item, target, updated, workspaceId };
  } catch (status) {
    if (held !== batch || expired(status)) return;
    if (status === 403 || status === 404) {
      clearDeniedWork(status);
      taskFeedback.textContent = "You no longer have permission to update this task.";
      return;
    }
    batch.failed = status;
  }
  batch.saving -= 1;
  if (batch.saving) syncWorkControls();
  else finishCircles(batch);
}

// Swap in the changed task without moving any other row.
function holdRow(row, updated) {
  const today = workspaceView === "today" ? localDate()
    : quickWorkView?.kind === "due" ? quickWorkView.from : undefined;
  const fresh = renderItem(updated, today, row.dataset.order);
  const label = row.querySelector(".group-label");
  if (label) fresh.prepend(label);
  // Same height and columns as before, whatever the new status adds to the row.
  fresh.dataset.held = row.dataset.held ?? row.dataset.status;
  fresh.style.height = row.getBoundingClientRect().height + "px";
  row.replaceWith(fresh);
}

function dropReload() {
  if (!keptRows) return false;
  keptRows = workFocusPending = more.disabled = false;
  workVersion += 1;
  return true;
}

function releaseRows() {
  for (const row of items.querySelectorAll(":scope > [data-held]")) {
    delete row.dataset.held;
    row.style.height = "";
  }
}

// Every pressed circle has its answer.
function finishCircles(batch) {
  if (batch.failed !== undefined) {
    // As after any refused change, the rows stay locked until the list is refreshed.
    taskUpdate = "refresh";
    syncWorkControls();
    taskFeedback.textContent = unconfirmedMessage(batch.failed);
    retryWork.hidden = false;
    focusRetryWork();
    return;
  }
  const { item, target, updated, workspaceId } = batch.result;
  taskUpdate = undefined;
  syncWorkControls();
  taskFeedback.textContent = statusMessage(item, target, updated);
  quickPress.at = performance.now();
  if (target === "completed") {
    showUndo({
      workspace: workspaceId, id: item.id, version: updated.version, hadRepeat: Boolean(item.repeat),
      quick: true,
    });
  } else {
    focusWorkResult(item.id, true);
  }
  holdStill();
}

function holdStill(reload = false) {
  held ??= { saving: 0, reload };
  clearTimeout(held.timer);
  held.timer = setTimeout(closeGaps, HOLD_MS);
}

// Someone reads, edits or changes something in the list.
function inUse() {
  return Boolean(taskUpdate) || !taskEditor.hidden || newTask.disabled
    || Boolean(items.querySelector("details[open]"));
}

// The person paused: show the list as the server has it, without taking away what they use.
function closeGaps() {
  const batch = held;
  if (!batch) return;
  if (inUse() || more.disabled) {
    holdStill();
    return;
  }
  const hadFocus = focusLost() ? undefined : document.activeElement;
  const id = hadFocus?.closest("#work-items > li")?.dataset.workId;
  const action = hadFocus?.matches(".row-action") ? hadFocus.title : undefined;
  const restore = () => {
    // Undo pressed while the list reloads places focus itself when it settles.
    if (!hadFocus || !focusLost() || taskUpdate === "pending") return;
    const row = id && Array.from(items.children).find(child => child.dataset.workId === id);
    // Back to the circle only if it still does what it did, for a key already on its way.
    const circle = action && row?.querySelector(".row-action");
    (circle?.title === action && circle || row?.querySelector("summary") || workHeading).focus({ preventScroll: true });
  };
  if (!batch.reload) {
    held = undefined;
    if (!undoState) floatNotice(false);
    releaseRows();
    groupWorkRows();
    restore();
    return;
  }
  void reloadHeldList(restore);
}

function reloadHeldList(restore) {
  keepNotice = Boolean(undoState);
  const loaded = loadWork(false, taskFeedback.textContent, "", "", restore, true);
  keepNotice = false;
  return loaded;
}

function unconfirmedMessage(status) {
  return status === 409
    ? "This task changed. Refresh the work list to see its current status."
    : "Could not confirm the update. Refresh the work list before trying again.";
}

// What a saved change did, and where the task went if this list hides it.
function statusMessage(item, target, updated) {
  // A long title would push the rest of the message out of the box.
  const letters = Array.from(item.data.title.trim());
  const title = letters.length > 80 ? letters.slice(0, 79).join("") + "\u2026" : letters.join("");
  let message = target === "completed" ? "Completed: " + title : "Task status updated.";
  const addSentence = text => {
    message += (/[.!?\u2026]$/.test(message) ? " " : ". ") + text;
  };
  if (updated.next_occurrence) {
    addSentence("The next one is due " + updated.next_occurrence.data.due_date + ".");
  } else if (target === "open") {
    message = reopenedMessage(Boolean(item.repeat), updated);
  }
  // Only the default list hides work a person did not filter out themselves, and a
  // repeating task's next occurrence stays on screen, so only then add the hint.
  const { status } = updated.data;
  const filter = selectedTaskStatus();
  if (filter === DEFAULT_TASK_STATUS && !statusShown(status, filter) && !updated.next_occurrence) {
    addSentence("To see it, choose Any status or " + status[0].toUpperCase() + status.slice(1)
      + " in Task status.");
  }
  return message;
}

async function changeTaskStatus(item, target, row) {
  if (!canWriteWork() || taskUpdate || checklist.blocked() || !taskEditor.hidden || !row.isConnected) {
    return;
  }
  if (target === "canceled"
    && !window.confirm("Cancel this task? You can reopen it later from Work items.")) return;
  // Another status change replaces any earlier undo.
  hideUndo();
  taskUpdate = "pending";
  syncWorkControls();
  taskFeedback.textContent = "Updating task…";
  const workspaceId = select.value;
  try {
    const updated = await requestTransition(workspaceId, item.id, item.version, target);
    if (!row.isConnected) return;
    const completed = target === "completed";
    const message = statusMessage(item, target, updated);
    // Reloading clears the work list, its pending state, and every checklist panel.
    const leaves = !statusShown(updated.data.status, selectedTaskStatus());
    if (updated.next_occurrence || isDueView() || leaves) {
      row.querySelector(".work-entry").open = false;
      holdRow(row, updated);
      void loadWork(false, message, "", "", () => focusWorkResult(item.id));
    } else {
      row.replaceWith(renderItem(updated, undefined, row.dataset.order));
      groupWorkRows();
      taskUpdate = undefined;
      syncWorkControls();
      taskFeedback.textContent = message;
      if (!completed) focusWorkResult(item.id);
    }
    // Show Undo after any reload: loadWork clears the list (and Undo) before its first await.
    if (completed) {
      showUndo({
        workspace: workspaceId, id: item.id, version: updated.version, hadRepeat: Boolean(item.repeat),
      });
    }
  } catch (status) {
    if (!row.isConnected || expired(status)) return;
    if (status === 403 || status === 404) {
      clearDeniedWork(status);
      taskFeedback.textContent = "You no longer have permission to update this task.";
      return;
    } else {
      taskUpdate = "refresh";
      syncWorkControls();
      taskFeedback.textContent = unconfirmedMessage(status);
    }
    retryWork.hidden = false;
    focusRetryWork();
  }
}

function reopenedMessage(hadRepeat, updated) {
  return hadRepeat && !updated.repeat
    ? "Task reopened. Its next occurrence stays in your list, so this one no longer repeats."
    : "Task reopened.";
}

function hideUndo() {
  if (keepNotice) return;
  floatNotice(false);
  undoState = undefined;
  undoTaskStatus.hidden = true;
}

function showUndo(state) {
  undoState = { ...state, message: taskFeedback.textContent };
  floatNotice(true);
  undoTaskStatus.hidden = false;
  syncWorkControls();
  // The pressed circle or "Complete task" button left with its row; keep keyboard focus nearby.
  if (focusLost()) undoTaskStatus.focus();
}

// Reopen the last completed task without needing its row, which a reload may have removed.
async function reopenTask() {
  const state = undoState;
  if (!state || !session || undoTaskStatus.hidden || undoTaskStatus.disabled) return;
  if (state.workspace !== select.value) {
    hideUndo();
    return;
  }
  if (!canWriteWork() || taskUpdate || checklist.blocked() || !taskEditor.hidden) return;
  taskUpdate = "pending";
  syncWorkControls();
  taskFeedback.textContent = "Reopening task…";
  try {
    const updated = await requestTransition(state.workspace, state.id, state.version, "open");
    // Clearing the list, switching workspace or view, or signing out drops undoState.
    if (undoState !== state) return;
    const row = held && Array.from(items.children).find(child => child.dataset.workId === state.id);
    if (row) {
      // Its row is still in place: reopen it there, and let the list settle as before.
      holdRow(row, updated);
      hideUndo();
      floatNotice(true);
      taskUpdate = undefined;
      syncWorkControls();
      taskFeedback.textContent = reopenedMessage(state.hadRepeat, updated);
      if (quickPress) quickPress.at = performance.now();
      focusWorkResult(state.id, true);
      holdStill();
      return;
    }
    void loadWork(false, reopenedMessage(state.hadRepeat, updated), "", "",
      () => focusWorkResult(state.id, state.quick ? "title" : ""));
    // Leave the message where Undo was, so a second click there reaches no row.
    floatNotice(true);
    holdStill();
  } catch (status) {
    if (undoState !== state || expired(status)) return;
    if (status === 403 || status === 404) {
      clearDeniedWork(status);
      taskFeedback.textContent = "You no longer have permission to update this task.";
      return;
    }
    hideUndo();
    taskUpdate = "refresh";
    syncWorkControls();
    taskFeedback.textContent = unconfirmedMessage(status);
    retryWork.hidden = false;
    focusRetryWork();
  }
}

function addTaskEvidence(row, workId, menu) {
  const actions = document.createElement("div");
  actions.className = "actions task-actions";
  const button = document.createElement("button");
  button.type = "button";
  button.textContent = "View source evidence";
  button.className = "btn-secondary";
  button.setAttribute("aria-expanded", "false");
  const panel = document.createElement("div");
  panel.id = "task-evidence-" + workId;
  panel.hidden = true;
  button.setAttribute("aria-controls", panel.id);
  const feedback = document.createElement("p");
  feedback.setAttribute("role", "status");
  const evidence = document.createElement("ul");
  evidence.setAttribute("aria-label", "Source evidence");
  panel.append(feedback, evidence);
  actions.append(button);
  menu.append(actions);
  row.append(panel);

  let version = 0;
  button.addEventListener("click", async () => {
    if (!row.isConnected || !session || !select.value) return;
    const current = ++version;
    panel.hidden = !panel.hidden;
    button.textContent = panel.hidden ? "View source evidence" : "Hide source evidence";
    button.setAttribute("aria-expanded", String(!panel.hidden));
    evidence.replaceChildren();
    feedback.textContent = "";
    if (panel.hidden) return;

    const path = "workspaces/" + encodeURIComponent(select.value) + "/work/"
      + encodeURIComponent(workId) + "/evidence";
    feedback.textContent = "Loading source evidence…";
    try {
      const projections = await request(path);
      if (current !== version || !row.isConnected) return;
      for (const projection of projections) {
        const entry = document.createElement("li");
        const summary = document.createElement("strong");
        summary.textContent = projection.summary;
        entry.append(summary);
        if (projection.excerpt !== undefined) {
          const excerpt = document.createElement("p");
          excerpt.textContent = projection.excerpt;
          entry.append(excerpt);
        }
        evidence.append(entry);
      }
      feedback.textContent = projections.length ? "" : "No source evidence available.";
    } catch (status) {
      if (current !== version || !row.isConnected || expired(status)) return;
      if (status === 403) {
        clearDeniedWork(status);
        workStatus.textContent = "Work is unavailable. Refresh your workspaces to try again.";
      } else {
        feedback.textContent = status === 404 ? "This task is unavailable."
          : "Could not load source evidence. Close and reopen it to retry.";
      }
    }
  });
}

// The colored end of a strip. The row's own words say the same, so it stays out of the
// accessibility tree.
function stripHolder(icon, tone = "") {
  const holder = document.createElement("div");
  holder.className = "strip-holder";
  holder.setAttribute("aria-hidden", "true");
  if (tone) holder.dataset.tone = tone;
  const image = document.querySelector("#find-work svg").cloneNode(true);
  image.querySelector("use").setAttribute("href", "#i-" + icon);
  holder.append(image);
  return holder;
}

// Group only the loaded rows. Keep their original server order and the cursor
// independent of the visible groups, including after a local status change.
function groupWorkRows() {
  const group = supportsTaskStatus() ? workGroup?.value : "";
  const rows = Array.from(items.children).sort((a, b) => a.dataset.order - b.dataset.order);
  const groups = new Map();
  for (const row of rows) {
    row.querySelector(".group-label")?.remove();
    const key = group === "project" ? row.dataset.projectId : group ? row.dataset[group] : "";
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push(row);
  }
  let index = 0;
  for (const members of groups.values()) {
    if (group) {
      const first = members[0].dataset;
      const name = group === "project" && first.projectId ? "Project: " + first.project : first[group];
      const label = document.createElement("div");
      label.className = "group-label";
      label.setAttribute("role", "heading");
      label.setAttribute("aria-level", "3");
      label.textContent = name + " (" + members.length + ")";
      members[0].prepend(label);
    }
    for (const row of members) {
      if (items.children[index] !== row) items.insertBefore(row, items.children[index]);
      index++;
    }
  }
}
workGroup?.addEventListener("change", groupWorkRows);

function renderItem(item, today, order = 0) {
  const row = document.createElement("li");
  row.dataset.workId = item.id;
  row.dataset.kind = item.data.kind;
  row.dataset.order = order;
  row.dataset.status = item.data.status;
  row.dataset.priority = item.data.kind === "task" ? item.priority ?? "normal" : "No priority";
  const project = projects.find(p => p.id === item.project_id);
  row.dataset.projectId = item.project_id ?? "";
  row.dataset.project = project?.name ?? (item.project_id ? "Unavailable project" : "No project");
  const title = document.createElement("strong");
  const detail = document.createElement("span");
  detail.className = "chips";
  title.textContent = item.data.title;
  const statusTones = { active: "active", blocked: "warn", completed: "done", scheduled: "info" };
  function renderFacts(container, entries) {
    container.replaceChildren();
    entries.forEach(([text, tone, kind], index) => {
      if (index) {
        const separator = document.createElement("span");
        separator.className = "visually-hidden";
        separator.textContent = " \u00b7 ";
        container.append(separator);
      }
      const chip = document.createElement("span");
      chip.className = tone ? "chip chip-" + tone : "chip";
      chip.textContent = text;
      if (text === item.data.status) chip.dataset.label = "Status";
      if (text === "Private" || text === "Shared with workspace") chip.dataset.label = "Visibility";
      if (text.startsWith("Due ") || text.startsWith("Overdue ")) chip.dataset.label = "Deadline";
      if (kind === "checklist") {
        const bar = document.createElement("progress");
        bar.max = item.checklist_total;
        bar.value = item.checklist_done ?? 0;
        bar.setAttribute("aria-hidden", "true");
        chip.append(bar);
      }
      container.append(chip);
    });
  }

  const entry = document.createElement("details");
  entry.className = "work-entry";
  entry.name = "selected-work-item";
  const summary = document.createElement("summary");
  const kind = document.createElement("span");
  kind.className = "entry-kind";
  kind.textContent = { event: "Event", task: "Task", commitment: "Commitment" }[item.data.kind];
  summary.append(title);
  function column(key, text, hint) {
    const cell = document.createElement("span");
    cell.className = "row-" + key;
    cell.textContent = text;
    if (hint) cell.title = hint;
    summary.append(cell);
    return cell;
  }
  column("status", item.data.status);
  const priority = item.priority ?? "normal";
  const rank = item.data.kind === "task" ? priority : "";
  const rankCell = column("priority", "", rank ? rank + " priority" : "");
  if (rank) {
    const flag = document.createElement("span");
    flag.textContent = rank;
    rankCell.append(flag);
  }
  const projectCell = column("project", "", project?.name);
  if (project) {
    const name = document.createElement("span");
    name.textContent = project.name;
    projectCell.append(name);
  }
  const event = item.data.kind === "event";
  const day = item.data.due_date;
  const date = event ? new Date(item.data.starts_at) : day ? new Date(day + "T12:00") : null;
  if (date) {
    const current = localDate();
    const dayKey = localDate(date);
    const options = { month: "short", day: "numeric" };
    if (dayKey.slice(0, 4) !== current.slice(0, 4)) options.year = "numeric";
    const label = dayKey === current ? "Today" : date.toLocaleDateString(undefined, options);
    const time = event ? date.toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" }) : "";
    const when = column("date", event ? label + " " + time : label, event ? "Starts " + date.toLocaleString() : "Due " + day);
    if (!event && day <= current && !["canceled", "completed"].includes(item.data.status)) {
      row.dataset.due = day < current ? "late" : "today";
      if (day < current) {
        when.classList.add("overdue");
        when.prepend("! ");
      }
    }
  } else column("date", "");
  const facts = document.createElement("div");
  facts.className = "entry-details";
  const secondary = document.createElement("div");
  secondary.className = "chips item-facts";

  // Keep the disclosure and its focus stable when a checklist update redraws the facts.
  const describe = () => {
    const primary = [[item.data.status, statusTones[item.data.status] ?? ""]];
    const extra = [];
    if (item.priority === "high") primary.push(["High priority", "alert"]);
    if (item.priority === "low") extra.push(["Low priority", ""]);
    if (project) extra.push(["Project: " + project.name, ""]);
    const due = item.data.kind === "task" && item.data.due_date;
    if (due) {
      if (today && due === today) primary.push(["Due today", "warn"]);
      else if (today && due < today) primary.push(["Overdue " + due, "alert"]);
      else primary.push(["Due " + due, ""]);
    }
    if (item.repeat) extra.push(["Repeats " + repeatPhrase(item.repeat), ""]);
    if (item.checklist_total) primary.push([checklist.progress(item), "", "checklist"]);
    if (item.visibility === "private") extra.push(["Private", ""]);
    else primary.push(["Shared with workspace", "info"]);

    renderFacts(detail, primary);
    renderFacts(secondary, extra);
    secondary.hidden = !extra.length;
  };
  describe();
  facts.append(kind, detail, secondary);
  if (item.data.kind === "event") renderEventTimes(facts, item.data);
  entry.append(summary, facts);
  // The circle completes an open or active task (0142). A blocked one is resumed first.
  const advance = item.data.status === "blocked" ? "active" : "completed";
  if (item.data.kind === "task" && canWriteWork() && taskTransitions[item.data.status]?.includes(advance)) {
    const quick = document.createElement("button");
    quick.className = "row-action";
    quick.type = "button";
    const verb = advance === "completed" ? "Complete task" : "Resume";
    quick.setAttribute("aria-label", verb + ": " + item.data.title);
    quick.title = verb;
    quick.addEventListener("click", event => void pressCircle(event, item, advance, row));
    row.append(quick);
  } else {
    const mark = document.createElement("span");
    mark.className = "row-symbol";
    mark.setAttribute("aria-hidden", "true");
    row.append(mark);
  }
  row.append(entry);
  if ((item.data.kind === "task" || item.data.kind === "event") && item.data.description) {
    const description = document.createElement("p");
    description.textContent = item.data.description;
    entry.append(description);
  }
  const moreActions = document.createElement("details");
  moreActions.className = "more-actions";
  entry.addEventListener("toggle", () => {
    if (entry.open) return;
    moreActions.open = false;
    // A hidden, unanswered confirmation must not leave the workspace locked.
    if (deleteConfirm?.row === row && taskUpdate !== "pending") closeWorkDelete(false);
  });
  if (item.data.kind === "event" && canWriteWork()) {
    events.renderActions(row, item, item.creator_id === ownId, moreActions);
  }
  if (item.data.kind === "task" && canWriteWork()) {
    const actions = document.createElement("div");
    actions.className = "actions task-actions";
    if (item.creator_id === ownId) {
      const edit = document.createElement("button");
      edit.type = "button";
      edit.textContent = "Edit task";
      edit.className = "btn-secondary";
      edit.addEventListener("click", () => openTaskEditor(item, edit));
      actions.append(edit);
    }
    // Status changes sit in their own tray after Edit, so DOM and focus order are unchanged.
    const statusActions = document.createElement("div");
    statusActions.className = "actions task-actions status-actions";
    const roles = { canceled: "btn-danger", blocked: "btn-secondary" };
    if (item.data.status === "open") roles.completed = "btn-secondary";
    const labels = {
      active: item.data.status === "blocked" ? "Resume task" : "Start task",
      blocked: "Block task",
      completed: "Complete task",
      canceled: "Cancel task",
      open: "Reopen task",
    };
    for (const target of taskTransitions[item.data.status] ?? []) {
      const button = document.createElement("button");
      button.type = "button";
      button.textContent = labels[target];
      if (roles[target]) button.className = roles[target];
      button.addEventListener("click", () => changeTaskStatus(item, target, row));
      if (target === "canceled") moreActions.append(button);
      else statusActions.append(button);
    }
    if (actions.childElementCount) entry.insertBefore(actions, facts);
    if (statusActions.childElementCount) moreActions.append(statusActions);
  }
  if (workspaceView === "work" && canWriteWork() && item.creator_id === ownId
    && item.visibility === "private"
    && (item.data.kind === "task" || (item.data.kind === "event" && item.data.status === "scheduled"))) {
    const actions = document.createElement("div");
    actions.className = "actions task-actions sharing-actions";
    const share = document.createElement("button");
    share.type = "button";
    share.textContent = "Share with workspace";
    share.className = "btn-secondary";
    share.addEventListener("click", () => {
      if (row.isConnected) void sharing.open(item.id, share);
    });
    actions.append(share);
    moreActions.append(actions);
  }
  // Only the creator's own canceled private task or event can be deleted (0092).
  if (workspaceView === "work" && canWriteWork() && item.creator_id === ownId
    && item.visibility === "private" && item.data.status === "canceled"
    && (item.data.kind === "task" || item.data.kind === "event")) {
    const actions = document.createElement("div");
    actions.className = "actions task-actions delete-actions";
    const remove = document.createElement("button");
    remove.type = "button";
    remove.textContent = "Delete permanently…";
    remove.className = "btn-danger";
    remove.addEventListener("click", () => confirmWorkDelete(row, actions, item, remove));
    actions.append(remove);
    moreActions.append(actions);
  }
  if (item.data.kind === "task") {
    checklist.attach(entry, item, describe, moreActions);
    // Only tasks with evidence this person may see (0084); a missing flag hides it.
    if (item.has_evidence === true) addTaskEvidence(entry, item.id, moreActions);
  }
  if (moreActions.childElementCount) {
    const menuTitle = document.createElement("summary");
    menuTitle.textContent = "More actions";
    moreActions.prepend(menuTitle);
    // Keep destructive actions last and leave confirmation and checklist panels outside the menu.
    const destructive = moreActions.querySelector(".btn-danger");
    if (destructive) moreActions.append(destructive.closest(".actions") ?? destructive);
    entry.insertBefore(moreActions, facts);
  }
  const inspector = document.createElement("div");
  inspector.className = "entry-inspector";
  inspector.setAttribute("role", "region");
  inspector.setAttribute("aria-label", item.data.title);
  const close = document.createElement("a");
  close.className = "close-inspector";
  close.textContent = "Close details";
  summary.id = "item-" + item.id;
  close.href = "#" + summary.id;
  function returnToRow(event) {
    event.preventDefault();
    entry.open = false;
    summary.focus();
  }
  close.addEventListener("click", returnToRow);
  const heading = document.createElement("div");
  heading.className = "inspector-title";
  heading.dataset.title = item.data.title;
  heading.setAttribute("aria-hidden", "true");
  inspector.append(close, heading, ...Array.from(entry.children).slice(1));
  entry.append(inspector);
  entry.addEventListener("keydown", event => {
    if (event.key === "Escape" && !event.defaultPrevented && !event.target.closest(".delete-confirm")) {
      returnToRow(event);
    }
  });
  return row;
}

// The user can collapse either disclosure while an editor or review is open.
function visibleWorkControl(trigger) {
  const closed = trigger.closest(".work-entry:not([open])") ?? trigger.closest(".more-actions:not([open])");
  return closed?.querySelector("summary") ?? trigger;
}

function closeWorkDelete(restoreFocus) {
  if (!deleteConfirm) return;
  const { actions, group, opener } = deleteConfirm;
  deleteConfirm = undefined;
  group.remove();
  actions.hidden = false;
  syncWorkControls();
  if (restoreFocus && opener.isConnected) visibleWorkControl(opener).focus();
}

function confirmWorkDelete(row, actions, item, opener) {
  if (!canWriteWork() || taskUpdate || checklist.blocked() || !taskEditor.hidden
    || events.locked() || sharing.locked() || !row.isConnected) return;
  closeWorkDelete(false);
  const noun = item.data.kind === "event" ? "event" : "task";
  const group = document.createElement("div");
  group.className = "actions task-actions delete-confirm";
  group.setAttribute("role", "group");
  const prompt = document.createElement("p");
  prompt.id = "work-delete-prompt-" + item.id;
  prompt.textContent = noun === "task"
    ? "Delete this task permanently? This cannot be undone. Its checklist and history are deleted. "
      + "Sources stay in your Private inbox."
    : "Delete this event permanently? This cannot be undone.";
  group.setAttribute("aria-labelledby", prompt.id);
  const confirm = document.createElement("button");
  confirm.type = "button";
  confirm.textContent = "Delete " + noun;
  confirm.className = "btn-danger-solid";
  confirm.setAttribute("aria-describedby", prompt.id);
  confirm.addEventListener("click", () => void deleteWork(item, row, noun));
  const keep = document.createElement("button");
  keep.type = "button";
  keep.textContent = "Keep " + noun;
  keep.className = "btn-secondary";
  keep.addEventListener("click", () => closeWorkDelete(true));
  group.addEventListener("keydown", event => {
    if (event.key === "Escape" && taskUpdate !== "pending") closeWorkDelete(true);
  });
  group.append(prompt, confirm, keep);
  actions.hidden = true;
  row.querySelector(".entry-inspector").append(group);
  deleteConfirm = { row, actions, group, opener };
  syncWorkControls();
  keep.focus();
}

async function deleteWork(item, row, noun) {
  if (deleteConfirm?.row !== row || taskUpdate || !session || !canWriteWork()) return;
  hideUndo();
  taskUpdate = "pending";
  syncWorkControls();
  taskFeedback.textContent = noun === "task" ? "Deleting task…" : "Deleting event…";
  const path = "workspaces/" + encodeURIComponent(select.value) + "/work/"
    + encodeURIComponent(item.id) + "/delete";
  try {
    await request(path, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-CSRF-Token": session.csrf_token },
      body: JSON.stringify({ expected_version: item.version }),
    });
    // Switching workspace or view, or signing out, already cleared the list.
    if (!row.isConnected) return;
    if (workView.value === "saved-task") {
      savedTaskOption.remove();
      workView.value = "all";
    }
    void loadWork(false, noun === "task" ? "Task deleted." : "Event deleted.");
    workView.focus();
  } catch (status) {
    if (!row.isConnected || expired(status)) return;
    if (status === 403 || status === 404) {
      clearDeniedWork(status);
      taskFeedback.textContent = status === 403
        ? "You no longer have permission to delete this item."
        : "This item is no longer available. Refresh the work list.";
      return;
    }
    if (status === 429) {
      // The server refused the write. Never leave a hidden confirmation holding the lock.
      taskUpdate = undefined;
      taskFeedback.textContent = "Not deleted yet. Wait a moment, then try again.";
      if (!row.querySelector(".work-entry").open) {
        closeWorkDelete(false);
      } else {
        syncWorkControls();
        deleteConfirm?.group.querySelector("button")?.focus();
      }
      return;
    }
    closeWorkDelete(false);
    taskUpdate = "refresh";
    syncWorkControls();
    taskFeedback.textContent = status === 409
      ? `This ${noun} changed. Refresh the work list to see its current state.`
      : "Could not confirm the deletion. Refresh the work list before trying again.";
    retryWork.hidden = false;
    retryWork.focus();
  }
}

function isDueView() {
  return workspaceView === "today" || isDueTasksView() || quickWorkView?.kind === "due";
}

function isDueTasksView() {
  return workspaceView === "work" && workView.value === "due";
}

function isScheduleView() {
  return workspaceView === "work" && workView.value === "schedule";
}

function isAgendaView() {
  return isScheduleView() && scheduleLayout !== "list";
}

function supportsTaskStatus() {
  return workspaceView === "work" && !quickWorkView
    && !["due", "events", "schedule", "saved-task"].includes(workView.value);
}

function selectedTaskStatus() {
  if (quickWorkView) return quickWorkView.kind === "priority" ? "unfinished" : "";
  return supportsTaskStatus() ? workTaskStatus.value : "";
}

// Whether a Task status filter lists an item with this status (0105a).
function statusShown(status, filter) {
  if (!filter) return true;
  if (filter === "unfinished" || filter === DEFAULT_TASK_STATUS) {
    return !["completed", "canceled"].includes(status);
  }
  return status === filter;
}

// An empty Unfinished list is either a new workspace or one with only finished
// work. One row of the same list with any status tells them apart (0105a).
async function explainEmptyDefault(path, visibility, version, sort) {
  const query = { limit: 1 };
  if (sort) query.sort = sort;
  if (visibility) query.visibility = visibility;
  // Unknown when the probe fails for a reason other than access.
  let finished;
  try {
    finished = (await request(path + "?" + new URLSearchParams(query))).items.length > 0;
  } catch (status) {
    if (version !== workVersion || expired(status)) return;
    if (status === 403 || status === 404) {
      clearDeniedWork(status);
      workStatus.textContent = "This work list is unavailable. Refresh your workspaces or retry.";
      return;
    }
  }
  if (version !== workVersion || !session || items.childElementCount) return;
  const shared = visibility === "workspace";
  if (sort) {
    workStatus.textContent = finished
      ? "No unfinished tasks. Choose Any status in Task status to see finished ones."
      : finished === false ? "No tasks yet." : "No unfinished tasks.";
    return;
  }
  workStatus.textContent = finished
    ? "No unfinished " + (shared ? "shared " : "") + "work. Choose Any status in Task status to see"
      + " completed and canceled items."
    : finished === false ? (shared ? "No shared work yet." : "No work items yet.")
    : "No unfinished " + (shared ? "shared " : "") + "work.";
}

// Why a just-saved task is missing from the list on screen, or "" (FP-075).
function outsideList(saved) {
  const due = saved.data.due_date ?? "";
  if (workspaceView === "today") {
    if (!due) return "It has no due date, so Today doesn't list it. Find it in Work items.";
    if (due > localDate()) return "It's due " + due + ", so Today lists it from that day. Find it in Work items.";
    return "";
  }
  if (workspaceView !== "work") return "";
  const unfinished = statusShown(saved.data.status, "unfinished");
  if (quickWorkView?.kind === "due") {
    return unfinished && due && quickWorkView.from <= due && due <= quickWorkView.through ? ""
      : "It falls outside the Due soon date range. Turn off Due soon to see it.";
  }
  if (quickWorkView?.kind === "priority") {
    return unfinished && saved.priority === "high" ? ""
      : "It has a different priority. Turn off High priority to see it.";
  }
  if (isDueTasksView()) {
    if (!due) return "It has no due date, so Due tasks doesn't list it. Find it in All work.";
    if (dueFilterDate && due < dueFilterDate) {
      return "It's due before the date you chose, so this list doesn't show it.";
    }
    return "";
  }
  const visibility = ["private", "workspace"].includes(workView.value) ? workView.value : "";
  const term = workQuery.toLowerCase();
  if (!statusShown(saved.data.status, selectedTaskStatus())
    || (selectedPriority() && (saved.priority ?? "normal") !== selectedPriority())
    || (selectedProject() && saved.project_id !== selectedProject())
    || (visibility && saved.visibility !== visibility)
    || (term && !isDueView() && !saved.data.title.toLowerCase().includes(term))) {
    return "It doesn't match the current filters or search. Choose Any status, Any priority"
      + " and All projects, or clear the search, to see it.";
  }
  return "";
}

function selectedProject() {
  return supportsTaskStatus() ? workProject.value : "";
}

function selectedPriority() {
  if (quickWorkView?.kind === "priority") return "high";
  return supportsTaskStatus() ? workPriority.value : "";
}

// "" (newest first), "due", or "priority" (0070). Kept only in this tab.
function selectedSort() {
  return supportsTaskStatus() ? workSort.value : "";
}

function selectTaskProject(id) {
  taskProject.querySelector("[data-current-project]")?.remove();
  if (id && !projects.some(project => project.id === id)) {
    const current = new Option("Current project", id);
    current.dataset.currentProject = "";
    taskProject.add(current);
  }
  taskProject.value = id;
}

function showProjects(list) {
  const selected = workProject.value;
  projects = list;
  workProject.replaceChildren(new Option("All projects", ""), ...list.map(p => new Option(p.name, p.id)));
  taskProject.replaceChildren(new Option("No project", ""), ...list.map(p => new Option(p.name, p.id)));
  if (list.some(p => p.id === selected)) workProject.value = selected;
  renderDestinations(list);
  if (editingTask?.project_id) selectTaskProject(editingTask.project_id);
  if (!taskEditor.hidden) updateTaskOptions();
}

function clearProjectCatalog() {
  projectVersion += 1;
  projectsWorkspace = "";
  showProjects([]);
  projectFeedback.textContent = "";
}

async function loadProjects() {
  const id = select.value;
  if (projectsWorkspace === id) return;
  const version = ++projectVersion;
  try {
    const list = await request("workspaces/" + encodeURIComponent(id) + "/projects");
    if (version !== projectVersion || select.value !== id) return;
    projectsWorkspace = id;
    showProjects(list);
    projectFeedback.textContent = "";
  } catch (status) {
    if (version !== projectVersion || select.value !== id || expired(status)) return;
    if (status === 403) {
      clearProjectCatalog();
      throw status;
    }
    projectFeedback.textContent = "Could not load projects. Refresh workspaces to retry.";
  }
}

function resetWorkSearch() {
  workQuery = workSearchTitle.value = "";
}

function resetWorkFilters() {
  if (workGroup) workGroup.value = "";
  quickWorkView = undefined;
  savedTaskOption.remove();
  resetWorkSearch();
  dueFilterDate = dueFromDate.value = "";
  workTaskStatus.value = DEFAULT_TASK_STATUS;
  workPriority.value = "";
  workSort.value = "";
  week.reset();
  clearProjectCatalog();
  projectSaving = false;
  createProject.reset();
}

function localDate(now = new Date()) {
  const parts = [now.getFullYear(), now.getMonth() + 1, now.getDate()];
  return parts.map((value, index) => String(value).padStart(index === 0 ? 4 : 2, "0")).join("-");
}

function loadWorkView() {
  if (isAgendaView()) {
    rememberPlace();
    // Week layout replaces the event list and the deadline preview.
    clearWork();
    clearScheduleDeadlines();
    void week.load(scheduleLayout);
    events.showCreate(scheduleLayout === "month" && canWriteWork());
    return;
  }
  week.clear();
  void loadWork();
  void loadScheduleDeadlines();
}

function overlapsLoadedRows(list, incoming) {
  const loadedIds = new Set(Array.from(list.children, row => row.dataset.workId));
  return incoming.some(item => loadedIds.has(item.id));
}

function restartWorkList(listLabel) {
  clearWork();
  workStatus.textContent = listLabel + " changed. Retry to start from the first page.";
  retryWork.hidden = false;
}

function savedItemNoun() {
  return savedTaskOption.dataset.kind === "event" ? "saved event" : "saved task";
}

async function loadSavedTask(focusResult) {
  const version = workVersion;
  const noun = savedItemNoun();
  workStatus.textContent = "Loading " + noun + "…";
  const path = "workspaces/" + encodeURIComponent(select.value) + "/work/"
    + encodeURIComponent(savedTaskOption.dataset.workId);
  try {
    const [task] = await Promise.all([request(path), loadProjects()]);
    if (version !== workVersion) return;
    items.append(renderItem(task));
    workStatus.textContent = "";
    syncWorkControls();
    focusResult?.();
  } catch (status) {
    if (version !== workVersion || expired(status)) return;
    if (status === 403) clearDeniedWork(status);
    workStatus.textContent = status === 403 || status === 404
      ? "This " + noun + " is unavailable." : "Could not load the " + noun + ".";
    retryWork.hidden = false;
    if (focusResult) focusRetryWork();
  }
}

// Everything that decides which rows the list has.
function listKey() {
  return JSON.stringify([sessionVersion, select.value, workspaceView, workView.value, quickWorkView,
    dueFilterDate, workQuery, selectedTaskStatus(), selectedProject(), selectedPriority(), selectedSort()]);
}

async function loadWork(
  append = false, savedMessage = "", eventMessage = "", shareMessage = "", focusResult, paused = false,
) {
  // Week layout reads /work-week instead (workspace-week.js).
  if (isAgendaView()) return;
  if (append && (!nextCursor || more.inert || more.disabled)) return;
  if (!append) {
    rememberPlace();
    const same = shownList !== undefined && shownList === listKey() && items.childElementCount > 0;
    if (same && paused) {
      // The person paused, but may go on: every row keeps working until the answer is here.
      workVersion += 1;
      held = undefined;
      keptRows = true;
    } else clearWork(same);
    // Setting the same text again would make a screen reader repeat it.
    if (taskFeedback.textContent !== savedMessage) taskFeedback.textContent = savedMessage;
    events.showFeedback(eventMessage);
    sharing.showFeedback(shareMessage);
  }
  if (!session || !select.value) return;
  if (workView.value === "saved-task") return loadSavedTask(focusResult);
  workFocusPending = Boolean(focusResult);
  const today = workspaceView === "today" ? localDate() : undefined;
  // Keep the last answer while Today reloads, so the shortcut does not blink.
  if (today && !append) void loadBlockedShortcut();
  const dueOnly = isDueView();
  const quickDue = quickWorkView?.kind === "due" ? quickWorkView : undefined;
  const quickPriority = quickWorkView?.kind === "priority";
  const dueTasks = isDueTasksView() || Boolean(quickDue);
  const dueFrom = quickDue?.from ?? (dueTasks ? dueFilterDate : "");
  const schedule = isScheduleView();
  const eventsOnly = schedule || (!dueOnly && workView.value === "events");
  const visibility = !dueOnly && ["private", "workspace"].includes(workView.value) ? workView.value : undefined;
  const sharedOnly = visibility === "workspace";
  const titleQuery = dueOnly || schedule || quickPriority ? "" : workQuery;
  const taskStatus = selectedTaskStatus();
  const projectId = selectedProject();
  const priority = selectedPriority();
  const sort = selectedSort();
  // A list whose later pages can repeat a row after an edit restarts instead (FP-051, FP-052).
  const listLabel = schedule ? "The schedule" : dueTasks ? "The due task list" : sort ? "The work list" : "";
  const version = ++workVersion;
  const active = sessionVersion;
  const path = "workspaces/" + encodeURIComponent(select.value)
    + (schedule ? "/work-schedule" : dueTasks ? "/work-due-page" : today ? "/work-due"
      : sort ? "/work-page/sorted" : "/work-page");
  const query = { limit: today || quickDue ? 21 : 20 };
  if (sort) query.sort = sort;
  if (dueFrom) query.from_date = dueFrom;
  if (eventsOnly && !schedule) query.kind = "event";
  if (visibility) query.visibility = visibility;
  if (taskStatus) query.task_status = taskStatus;
  if (projectId) query.project_id = projectId;
  if (priority) query.priority = priority;
  if (append && nextCursor) Object.assign(query, nextCursor);
  const kept = keptRows;
  if (!kept) workStatus.textContent = "Loading work items…";
  more.disabled = true;
  if (append && dueTasks) {
    loadingDueMore = true;
    syncWorkControls();
  }
  try {
    const listing = titleQuery
      ? request(path + "/search", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ ...query, q: titleQuery }),
      })
      : request(path + "?" + new URLSearchParams(query));
    const [page] = await Promise.all([listing, !eventsOnly && loadProjects()]);
    if (kept) await pressEnds();
    if (version !== workVersion || !session) return;
    if (kept && paused && inUse()) {
      dropReload();
      holdStill(true);
      return;
    }
    workFocusPending = keptRows = false;
    if (append && listLabel && overlapsLoadedRows(items, page.items)) {
      restartWorkList(listLabel);
      return;
    }
    // The due endpoint sorts by date, so later rows cannot qualify after a future date.
    const cutoff = today ?? quickDue?.through;
    const visible = cutoff ? page.items.filter(item => item.data.due_date <= cutoff) : page.items;
    const shown = visible.slice(0, 20);
    if (!append) {
      if (kept && paused) {
        // Their controls belong to the old rows. Any other reload has cleared them already.
        checklist.clear();
        events.clear();
        sharing.clear();
      }
      items.replaceChildren();
      shownList = listKey();
    }
    const offset = items.childElementCount;
    items.append(...shown.map((item, index) => renderItem(item, today ?? quickDue?.from, offset + index)));
    groupWorkRows();
    newTask.hidden = !canWriteWork() || eventsOnly || sharedOnly;
    events.showCreate(!dueOnly && !sharedOnly && (!taskStatus || taskStatus === DEFAULT_TASK_STATUS)
      && !projectId && !priority && !sort
      && canWriteWork());
    loadingDueMore = false;
    syncWorkControls();
    if (quickDue) {
      // The extra eligible row tells us to resume after the last one we showed.
      const lastShown = shown.at(-1);
      nextCursor = visible.length > shown.length
        ? { after: lastShown.id, after_version: lastShown.version }
        : undefined;
    } else if (sort) nextCursor = page.next_cursor ? { cursor: page.next_cursor } : undefined;
    else nextCursor = page.next_after ? { after: page.next_after } : undefined;
    if (!quickDue && (schedule || dueTasks) && nextCursor) nextCursor.after_version = page.items.at(-1).version;
    more.hidden = !nextCursor;
    more.disabled = false;
    if (today) {
      workStatus.textContent = visible.length > 20
        ? "Showing the 20 earliest tasks due by today. Open Work items to see more."
        : visible.length ? "" : "No tasks due today or overdue.";
    } else if (quickDue) {
      workStatus.textContent = items.childElementCount
        ? "Unfinished tasks due in the next 7 days, including today."
        : "No unfinished tasks due in the next 7 days, including today.";
    } else if (quickPriority) {
      workStatus.textContent = items.childElementCount ? "" : "No unfinished high-priority tasks.";
    } else if (dueTasks) {
      const empty = dueFrom ? "No unfinished tasks due from this date." : "No unfinished tasks with due dates.";
      workStatus.textContent = items.childElementCount ? "" : empty;
    } else if (schedule) {
      workStatus.textContent = items.childElementCount ? "" : "No ongoing or upcoming events.";
    } else if (sort) {
      workStatus.textContent = items.childElementCount
        ? sort === "due" ? "Tasks sorted by due date." : "Tasks sorted by priority, then due date."
        : (taskStatus && taskStatus !== DEFAULT_TASK_STATUS) || projectId || priority || titleQuery
          || visibility ? "No tasks match the current filters."
        : taskStatus ? "" : "No tasks yet.";
      if (!items.childElementCount && taskStatus === DEFAULT_TASK_STATUS && !projectId && !priority
        && !titleQuery && !visibility) {
        void explainEmptyDefault(path, visibility, version, sort);
      }
    } else {
      workStatus.textContent = items.childElementCount ? ""
        : (taskStatus && taskStatus !== DEFAULT_TASK_STATUS) || projectId || priority
          ? "No tasks match the current filters."
        : titleQuery ? "No work titles match your search."
        : eventsOnly ? "No events yet."
        : taskStatus ? ""
        : sharedOnly ? "No shared work yet." : "No work items yet.";
      if (!items.childElementCount && taskStatus === DEFAULT_TASK_STATUS && !projectId && !priority
        && !titleQuery && !eventsOnly) {
        void explainEmptyDefault(path, visibility, version);
      }
    }
    focusResult?.();
  } catch (status) {
    if (active !== sessionVersion || version !== workVersion || expired(status)) return;
    if (clearDeniedFocus(status)) {
      taskFeedback.textContent = savedMessage;
      return;
    }
    if (status === 403) clearProjectCatalog();
    // A sorted page refuses a cursor its list no longer matches with 422.
    const staleCursor = status === 404 || (sort && status === 422);
    if (append && status !== 403 && !staleCursor) {
      workStatus.textContent = "Could not load more work items. Try again.";
      more.disabled = false;
      loadingDueMore = false;
      syncWorkControls();
      return;
    }
    if (listLabel && append && staleCursor) {
      restartWorkList(listLabel);
      return;
    }
    clearWork();
    taskFeedback.textContent = savedMessage;
    events.showFeedback(eventMessage);
    sharing.showFeedback(shareMessage);
    workStatus.textContent = status === 403 || status === 404
      ? "This work list is unavailable. Refresh your workspaces or retry."
      : "Could not load work items.";
    retryWork.hidden = false;
    if (focusResult) focusRetryWork();
  }
}

function clearTodayReviews() {
  reviewVersion += 1;
  reviewItems.replaceChildren();
  reviewsStatus.textContent = "";
  retryReviews.hidden = true;
}

function clearTodayEvents() {
  eventVersion += 1;
  eventItems.replaceChildren();
  eventsStatus.textContent = "";
  retryEvents.hidden = true;
}

function clearTodayLists() {
  clearTodayReviews();
  clearTodayEvents();
  clearBlockedShortcut();
}

function syncBlockedShortcut() {
  const today = workspaceView === "today";
  const hide = !today || !blockedShortcut;
  // Hiding a focused button would drop focus to the page; keep it in Today.
  if (hide && today && document.activeElement === openBlockedTasks) focusWorkspaceDestination(showToday, workHeading);
  openBlockedTasks.hidden = hide;
}

function clearBlockedShortcut() {
  blockedVersion += 1;
  blockedShortcut = false;
  syncBlockedShortcut();
}

async function loadBlockedShortcut() {
  if (workspaceView !== "today" || !session || !select.value) return;
  const version = ++blockedVersion;
  const path = "workspaces/" + encodeURIComponent(select.value) + "/work-page?"
    + new URLSearchParams({ limit: "1", task_status: "blocked" });
  try {
    const page = await request(path);
    if (version !== blockedVersion) return;
    blockedShortcut = page.items.length > 0;
  } catch (status) {
    if (version !== blockedVersion || expired(status) || clearDeniedFocus(status)) return;
    // Fail open, as before 0087: the blocked list reports its own errors.
    blockedShortcut = true;
  }
  syncBlockedShortcut();
}

function clearDeniedFocus(status) {
  const today = workspaceView === "today";
  if (status !== 403 || (!today && !isScheduleView())) return false;
  // A companion request can invalidate the main list before its read settles.
  const restoreFocus = workFocusPending || document.activeElement === retryWork;
  clearWork();
  clearProjectCatalog();
  if (today) clearTodayLists();
  else {
    clearScheduleDeadlines();
    week.clear();
  }
  workStatus.textContent = (today ? "Today" : "Schedule") + " is unavailable. Refresh your workspaces to try again.";
  if (restoreFocus) focusAfterDenied();
  return true;
}

// True when the focused control was removed, hidden or disabled, so focus fell
// to the page or sits on a control nobody can use (0094, 0096).
function focusLost() {
  const focused = document.activeElement;
  return !focused || focused === document.body || !focused.isConnected
    || Boolean(focused.closest("[hidden]")) || focused.matches(":disabled");
}

// A successful refresh may have replaced the row or excluded it from the view.
// A change started while it loaded (Undo pressed during the reload) disabled its own
// button; leave focus there, because that change places focus when it settles.
// After a press on the circle, the details stay shut and focus goes to that circle (0142),
// or with "title" to the title: a reload never puts the focus on a circle by itself.
function focusWorkResult(id, quick = false) {
  if (!focusLost() || taskUpdate === "pending") return;
  const row = id ? Array.from(items.children).find(child => child.dataset.workId === id) : undefined;
  const entry = row?.querySelector(".work-entry");
  const menu = entry?.querySelector(".more-actions");
  if (entry && menu && !quick) {
    entry.open = menu.open = true;
    (entry.querySelector(".entry-inspector > .task-actions button:not(:disabled)")
      ?? menu.querySelector("button:not(:disabled)") ?? menu.querySelector("summary")).focus();
  } else {
    const circle = quick === true ? row?.querySelector(".row-action") : undefined;
    (circle ?? entry?.querySelector("summary") ?? workHeading).focus();
  }
}

// A denied change clears the list. If that removed or hid the focused control
// (a row button, Undo, a closed editor), focus the step the page offers next (0094).
// Focus a person already moved elsewhere stays where it is.
function focusAfterDenied() {
  if (!focusLost()) return;
  const menuClosed = isPhone.matches && !viewNav.hidden && workspaceMenu.getAttribute("aria-expanded") === "false";
  const railHidden = !isPhone.matches && workspace.classList.contains("rail-closed");
  const refreshControl = menuClosed ? workspaceMenu : railHidden ? railToggle : refreshWorkspaces;
  (retryWork.hidden ? refreshControl : retryWork).focus();
}

// A conflict or an unconfirmed change keeps the row but disables its buttons
// until the list reloads; Retry work list is the step the message names (0096).
function focusRetryWork() {
  if (focusLost()) retryWork.focus();
}

function clearDeniedWork(status) {
  if (status === 403) clearWorkspaceWriteHint();
  if (!clearDeniedFocus(status)) {
    if (status === 403) clearProjectCatalog();
    clearWork();
    retryWork.hidden = false;
  }
  focusAfterDenied();
}

async function loadTodayReviews() {
  if (workspaceView !== "today" || !session || !select.value) return;
  clearTodayReviews();
  const version = reviewVersion;
  reviewsStatus.textContent = "Loading pending reviews…";
  try {
    const path = "workspaces/" + encodeURIComponent(select.value) + "/proposals?limit=5";
    const proposals = await request(path);
    if (version !== reviewVersion) return;
    for (const proposal of proposals) {
      const item = document.createElement("li");
      const button = document.createElement("button");
      button.type = "button";
      button.className = "strip-title";
      button.textContent = proposal.title;
      button.disabled = showInbox.disabled;
      button.addEventListener("click", () => switchWorkspaceView("inbox", proposal));
      item.append(stripHolder("mail", "ask"), button);
      reviewItems.append(item);
    }
    reviewsStatus.textContent = proposals.length ? "" : "No pending reviews.";
  } catch (status) {
    if (version !== reviewVersion || expired(status) || clearDeniedFocus(status)) return;
    reviewsStatus.textContent = status === 404
      ? "Pending reviews are unavailable."
      : "Could not load pending reviews.";
    retryReviews.hidden = false;
  }
}

function renderTodayEvent({ data: event }) {
  const row = document.createElement("li");
  const title = document.createElement("strong");
  title.textContent = event.title;
  row.append(stripHolder("calendar", "event"), title);
  renderEventTimes(row, event);
  return row;
}

async function loadTodayEvents() {
  if (workspaceView !== "today" || !session || !select.value) return;
  clearTodayEvents();
  const version = eventVersion;
  eventsStatus.textContent = "Loading upcoming events…";
  try {
    const path = "workspaces/" + encodeURIComponent(select.value) + "/work-events?limit=5";
    const page = await request(path);
    if (version !== eventVersion) return;
    eventItems.append(...page.items.map(renderTodayEvent));
    eventsStatus.textContent = page.has_more
      ? "Showing the five earliest events."
      : page.items.length ? "" : "No events in the next seven days.";
  } catch (status) {
    if (version !== eventVersion || expired(status) || clearDeniedFocus(status)) return;
    eventsStatus.textContent = status === 404
      ? "Upcoming events are unavailable."
      : "Could not load upcoming events.";
    retryEvents.hidden = false;
  }
}

function resetDeadlinePage() {
  scheduleDeadlineVersion += 1;
  nextDeadlineCursor = undefined;
  retryScheduleDeadlines.hidden = moreScheduleDeadlines.hidden = true;
  scheduleDeadlineItems.replaceChildren();
  scheduleDeadlinesStatus.textContent = "";
}

function clearScheduleDeadlines() {
  resetDeadlinePage();
  scheduleDeadlineDate = deadlineFromDate.value = "";
  scheduleDeadlines.hidden = true;
}

function showDeadlineRetry(message) {
  resetDeadlinePage();
  scheduleDeadlinesStatus.textContent = message;
  retryScheduleDeadlines.hidden = false;
}

async function loadScheduleDeadlines(append = false) {
  if (!isScheduleView() || isAgendaView() || !session || !select.value) {
    clearScheduleDeadlines();
    return;
  }
  if (append && !nextDeadlineCursor) return;
  if (!append) resetDeadlinePage();
  const version = ++scheduleDeadlineVersion;
  if (!scheduleDeadlineDate) scheduleDeadlineDate = deadlineFromDate.value = localDate();
  scheduleDeadlines.hidden = false;
  scheduleDeadlinesStatus.textContent = "Loading deadlines…";
  moreScheduleDeadlines.disabled = true;
  const changedMessage = "The deadline list changed. Retry to start from the first page.";
  try {
    const query = new URLSearchParams({
      limit: 5, from_date: scheduleDeadlineDate, ...(append ? nextDeadlineCursor : {}),
    });
    const path = "workspaces/" + encodeURIComponent(select.value) + "/work-due-page?" + query;
    const page = await request(path);
    if (version !== scheduleDeadlineVersion) return;
    if (append && overlapsLoadedRows(scheduleDeadlineItems, page.items)) {
      showDeadlineRetry(changedMessage);
      return;
    }
    for (const item of page.items) {
      const { id, data: task } = item;
      const row = document.createElement("li");
      row.dataset.workId = id;
      const title = document.createElement("strong");
      const due = document.createElement("time");
      title.textContent = task.title;
      due.dateTime = task.due_date;
      due.textContent = deadlineDateFormat.format(new Date(task.due_date + "T00:00:00Z"));
      const facts = document.createElement("span");
      const day = localDate();
      const tone = task.due_date < day ? "late" : task.due_date === day ? "due" : "";
      facts.append("Due ", due);
      if (tone) facts.append(tone === "late" ? " · Overdue" : " · Today");
      if (item.repeat) facts.append(" · Repeats " + repeatPhrase(item.repeat));
      if (item.checklist_total) facts.append(" · " + checklist.progress(item));
      row.append(stripHolder("work", tone), title, facts);
      scheduleDeadlineItems.append(row);
    }
    nextDeadlineCursor = page.next_after
      ? { after: page.next_after, after_version: page.items.at(-1).version }
      : undefined;
    moreScheduleDeadlines.hidden = !nextDeadlineCursor;
    moreScheduleDeadlines.disabled = false;
    scheduleDeadlinesStatus.textContent = scheduleDeadlineItems.childElementCount
      ? "" : "No task deadlines from this date.";
  } catch (status) {
    if (version !== scheduleDeadlineVersion || expired(status) || clearDeniedFocus(status)) return;
    if (append && status !== 404) {
      scheduleDeadlinesStatus.textContent = "Could not load more deadlines. Try again.";
      moreScheduleDeadlines.disabled = false;
      return;
    }
    showDeadlineRetry(append ? changedMessage : "Could not load deadlines.");
  }
}

async function loadWorkspaces(created, preferredId, restore = false) {
  if (!session) return;
  const pending = placePending && !created && !preferredId;
  restore ||= pending;
  const version = sessionVersion;
  const previous = select.value;
  const preferred = created?.id ?? preferredId ?? previous;
  workspaceSelectionBusy = true;
  reminders.select(undefined, session);
  inbox.clear();
  notes.clear();
  access.clear();
  data.clear();
  // Invitations belong to the person, not the workspace: keep the user ID, Copy and
  // Register controls through a reload (the panel is inert while busy). Sign-out clears them.
  clearTodayLists();
  clearScheduleDeadlines();
  week.clear();
  clearWork();
  select.replaceChildren();
  syncWorkControls();
  workspaceStatus.textContent = "Loading workspaces…";
  try {
    const workspaces = await request("workspaces?limit=100");
    if (version !== sessionVersion) return;
    let unregistered = false;
    if (!ownId) {
      try {
        const profile = await request("me");
        if (version !== sessionVersion) return;
        ownId = profile.id;
      } catch (status) {
        if (version !== sessionVersion || expired(status)) return;
        unregistered = status === 404;
      }
    }
    // Reopen where this person left off, only among the workspaces just listed (0105b).
    const reopening = restore && !created && !preferredId && (!previous || pending);
    const saved = reopening && ownId ? place.read(ownId) : undefined;
    placePending = reopening && !ownId;
    const reopen = saved && workspaces.some(({ id }) => id === saved.workspace) ? saved : undefined;
    const listed = workspaces.some(({ id }) => id === preferred);
    let extra = created;
    if (!listed && !extra && preferred) {
      try {
        extra = await request("workspaces/" + encodeURIComponent(preferred));
        if (version !== sessionVersion) return;
      } catch (status) {
        if (version !== sessionVersion || expired(status)) return;
      }
    }
    const options = extra && !listed ? [...workspaces, extra] : workspaces;
    select.append(...options.map(({ id, name, role }) => {
      const option = new Option(name, id);
      option.dataset.role = role;
      return option;
    }));
    if (listed || extra) select.value = preferred;
    if (reopen) select.value = reopen.workspace;
    if (select.value !== previous) resetWorkFilters();
    else {
      projectVersion += 1;
      projectsWorkspace = "";
    }
    if (workspaces.length === 100) {
      workspaceStatus.textContent = "Showing the first 100 workspaces.";
    } else {
      workspaceStatus.textContent = options.length ? "" : "Create your first workspace to get started.";
    }
    // First run: suggest a private workspace name without overwriting typing. A focused
    // empty box means someone is about to type, so leave it empty (FP-065).
    const firstWorkspace = !options.length && session.can_write;
    firstRun.hidden = !firstWorkspace;
    if (firstWorkspace && !nameInput.value && document.activeElement !== nameInput) {
      nameInput.value = "My workspace";
      suggestedWorkspaceName = true;
    }
    if (options.length && !ownId) {
      workspaceStatus.textContent += " Could not load your profile. Refresh workspaces to edit tasks.";
    }
    const firstSelection = noWorkspaces;
    noWorkspaces = !options.length;
    newWorkspace.hidden = noWorkspaces;
    if (noWorkspaces || created || firstSelection) {
      const editing = !created && ((!suggestedWorkspaceName && nameInput.value) || form.contains(document.activeElement));
      if (!noWorkspaces && !editing && suggestedWorkspaceName) form.reset();
      showWorkspaceForm(noWorkspaces || Boolean(editing));
    }
    // A later first workspace opens on Work items, not a view left over from before.
    if (noWorkspaces) workspaceView = "work";
    else if (reopen) restorePlace(reopen);
    syncWorkspaceNavigation();
    invitations.show(ownId, session.can_write, unregistered);
    loadSelectedWorkspaceView();
    return true;
  } catch (status) {
    if (version !== sessionVersion || expired(status)) return;
    if (restore && !created && !preferredId) placePending = true;
    workspaceStatus.textContent = "Could not load workspaces.";
    newWorkspace.hidden = true;
    showWorkspaceForm(true);
    // The select is empty now: hide the views. Invitations keep their last state.
    noWorkspaces = true;
    syncWorkspaceNavigation();
    return false;
  } finally {
    if (version === sessionVersion) {
      workspaceSelectionBusy = false;
      syncWorkControls();
      refreshWorkspaces.hidden = false;
      rememberPlace();
    }
  }
}

async function start() {
  clearSession();
  const version = sessionVersion;
  sessionStatus.textContent = "Checking your session…";
  try {
    const current = await request("session");
    if (version !== sessionVersion) return;
    const remaining = current.expires_at * 1000 - Date.now();
    if (remaining <= 0) {
      signedOut("Your session expired.");
      return;
    }
    session = current;
    expiresTimer = setTimeout(() => signedOut("Your session expired."), remaining);
    sessionStatus.textContent = "";
    accountSubject.textContent = current.subject;
    signedInAccount.hidden = false;
    workspace.hidden = signOut.hidden = false;
    pilotFeedback.show(current);
    gmail.show();
    calendar.show();
    slack.show();
    place.resume();
    await loadWorkspaces(undefined, undefined, true);
  } catch (status) {
    if (version !== sessionVersion || expired(status)) return;
    sessionStatus.textContent = "Could not check your session.";
    retrySession.hidden = false;
  }
}

async function endSession() {
  const token = session?.csrf_token;
  // Signing out forgets saved reminder choices; an expired session keeps them (0089).
  reminders.forget();
  place.forget();
  clearSession();
  const version = sessionVersion;
  sessionStatus.textContent = token ? "Signing out…" : "Clearing your session…";
  try {
    await request("session", {
      method: "DELETE",
      headers: token ? { "X-CSRF-Token": token } : {},
    });
    if (version !== sessionVersion) return;
    if (providerLogout) {
      sessionStatus.textContent = "Signing you out of your sign-in provider…";
      window.location.assign(providerLogout);
      return;
    }
    signedOut("You are signed out.");
    resetSession.hidden = true;
  } catch {
    if (version !== sessionVersion) return;
    sessionStatus.textContent = "Could not end your session. Retry to check its status.";
    retrySession.hidden = false;
  }
}

nameInput.addEventListener("input", () => { suggestedWorkspaceName = false; });
form.addEventListener("reset", () => { suggestedWorkspaceName = false; });

function showWorkspaceForm(show) {
  form.hidden = !show;
  newWorkspace.setAttribute("aria-expanded", String(show));
  newWorkspace.querySelector("span").textContent = show ? "Cancel new workspace" : "New workspace";
}

newWorkspace.addEventListener("click", () => {
  showWorkspaceForm(form.hidden);
  createStatus.textContent = "";
  if (!form.hidden) {
    nameInput.focus();
  } else {
    form.reset();
  }
});

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  if (!session || createButton.disabled) return;
  const name = nameInput.value.trim();
  if (!name) {
    createStatus.textContent = "Enter a workspace name.";
    return;
  }
  const version = sessionVersion;
  workspaceSelectionBusy = true;
  syncWorkControls();
  createStatus.textContent = "Creating workspace…";
  try {
    const created = await request("workspaces", {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-CSRF-Token": session.csrf_token },
      body: JSON.stringify({ name }),
    });
    if (version !== sessionVersion) return;
    form.reset();
    createStatus.textContent = "Workspace created.";
    await loadWorkspaces(created);
  } catch (status) {
    if (version !== sessionVersion || expired(status)) return;
    createStatus.textContent = status === 403
      ? "You do not have permission to create a workspace."
      : "Could not confirm creation. Refresh workspaces before trying again.";
    workspaceSelectionBusy = false;
    syncWorkControls();
  }
});

taskEditor.addEventListener("submit", async (event) => {
  event.preventDefault();
  if (!session || taskEditor.hidden || saveTask.disabled || !canWriteWork()) return;
  const task = editingTask;
  const title = task && taskTitle.value === loadedTitle ? task.data.title : taskTitle.value.trim();
  if (!title) {
    taskFeedback.textContent = "Enter a task title.";
    return;
  }
  const version = editorVersion;
  const path = "workspaces/" + encodeURIComponent(select.value) + "/work";
  const details = {
    title,
    description: task && taskDescription.value === loadedDescription
      ? task.data.description
      : taskDescription.value.trim() || null,
    due_date: taskDueDate.value || null,
  };
  const projectId = taskProject.disabled ? null : taskProject.value || null;
  if (task && !taskProject.disabled && projectId !== (task.project_id ?? null)) {
    details.project_id = projectId;
  }
  const priority = taskPriority.value;
  if (task && priority !== (task.priority ?? "normal")) details.priority = priority;
  const interval = Number(taskRepeatInterval.value);
  const repeat = taskRepeat.value && details.due_date
    ? { unit: taskRepeat.value, interval } : null;
  if (repeat && !(Number.isInteger(interval) && interval >= 1 && interval <= 99)) {
    taskOptions.open = true;
    taskRepeatInterval.focus();
    taskFeedback.textContent = "Enter a repeat interval from 1 to 99.";
    return;
  }
  // Send the rule only when it changed; null stops it (also when the due date is cleared).
  const loadedRepeat = task?.repeat ?? null;
  if (task && (repeat?.unit !== loadedRepeat?.unit || repeat?.interval !== loadedRepeat?.interval)) {
    details.repeat = repeat;
    if (repeat && ["completed", "canceled"].includes(task.data.status)) {
      taskOptions.open = true;
      taskFeedback.textContent = "A finished task cannot start repeating. Choose Does not repeat.";
      return;
    }
  }
  saveTask.disabled = cancelTask.disabled = true;
  taskProject.disabled = taskPriority.disabled = taskRepeat.disabled = taskRepeatInterval.disabled = true;
  taskTitle.readOnly = taskDescription.readOnly = taskDueDate.readOnly = true;
  taskFeedback.textContent = "Saving task…";
  let problem;
  try {
    const saved = await request(task ? path + "/" + encodeURIComponent(task.id) + "/task-details" : path, {
      method: task ? "PATCH" : "POST",
      headers: { "Content-Type": "application/json", "X-CSRF-Token": session.csrf_token },
      body: JSON.stringify(task
        ? { expected_version: task.version, details }
        : {
          item: { kind: "task", ...details }, priority,
          ...(projectId ? { project_id: projectId } : {}), ...(repeat ? { repeat } : {}),
        }),
    }, detail => { problem = detail; });
    if (version !== editorVersion) return;
    const reason = saved?.data ? outsideList(saved) : "";
    void loadWork(false, (task ? "Task updated." : "Task created.") + (reason ? " " + reason : ""));
  } catch (status) {
    if (version !== editorVersion || expired(status)) return;
    if (status === 409 && task && problem === seriesContinuedDetail) {
      // Nothing changed on the server, so the same version can be saved without the rule.
      taskFeedback.textContent =
        "This task already has its next occurrence. Choose Does not repeat, or change the rule on that task.";
      saveTask.disabled = false;
    } else if (status === 409 && task) {
      taskFeedback.textContent = "This task changed. Close the editor, refresh the work list, and reopen the task.";
      retryWork.hidden = false;
    } else if (status === 403 || status === 404) {
      clearDeniedWork(status);
      taskFeedback.textContent = "You no longer have permission to save this task.";
    } else if (status === 429) {
      // Refused before the route ran, so nothing was saved and the same save is safe to retry.
      taskFeedback.textContent = "Not saved yet. Wait a moment, then save again.";
      saveTask.disabled = false;
    } else {
      taskFeedback.textContent = status === 422
        ? "Check the title, description, due date, and repeat. A repeating task needs a due date."
        : "Could not confirm the save. Refresh the work list before trying again.";
      if (status !== 422) retryWork.hidden = false;
      saveTask.disabled = status !== 422;
    }
  } finally {
    if (version === editorVersion) {
      cancelTask.disabled = false;
      taskTitle.readOnly = taskDescription.readOnly = taskDueDate.readOnly = false;
      syncWorkControls();
      if (!taskEditor.hidden && focusLost()) (saveTask.disabled ? cancelTask : saveTask).focus();
    }
  }
});

function updateTaskOptions() {
  document.querySelector("#repeat-date-hint").hidden = Boolean(taskDueDate.value);
  const labels = [];
  if (taskProject.value) labels.push(taskProject.selectedOptions[0].textContent);
  if (taskPriority.value !== "normal") labels.push(taskPriority.selectedOptions[0].textContent + " priority");
  if (taskRepeat.value) {
    const interval = Number(taskRepeatInterval.value);
    labels.push(taskRepeatInterval.validity.valid && interval
      ? "Repeats " + repeatPhrase({ unit: taskRepeat.value, interval })
      : "Check repeat interval");
  }
  taskOptionsSummary.textContent = labels.join(" \u00b7 ");
}

taskOptions.addEventListener("input", updateTaskOptions);
taskOptions.addEventListener("invalid", () => { taskOptions.open = true; }, true);
newTask.addEventListener("click", () => openTaskEditor());
taskDueDate.addEventListener("input", () => {
  if (!taskDueDate.value) {
    taskRepeat.value = "";
    taskRepeatInterval.value = "1";
  }
  updateTaskOptions();
  syncWorkControls();
});
taskRepeat.addEventListener("change", syncWorkControls);
cancelTask.addEventListener("click", () => {
  const opener = saveTask.disabled ? retryWork : taskOpener;
  closeTaskEditor();
  if (opener?.isConnected) visibleWorkControl(opener).focus();
});
select.addEventListener("change", () => {
  createStatus.textContent = "";
  resetWorkFilters();
  loadSelectedWorkspaceView();
});
const workspaceMenu = document.querySelector("#workspace-menu");
const isPhone = window.matchMedia("(max-width: 40rem)");


// Workspace controls stay in one DOM location at a time. Moving them preserves listeners,
// accessible names and live account state across the tablet breakpoint.
const shellHeader = document.querySelector("header");
const railPanel = document.querySelector("#workspace-menu-panel");
const brand = shellHeader.querySelector(".brand");
const accountMenu = document.querySelector("#account-menu");
const railToggle = document.querySelector("#toggle-rail");
const settings = document.querySelector("#sidebar-settings");
const searchDialog = document.querySelector("#quick-search");
const searchInput = document.querySelector("#quick-query");
const searchButton = document.querySelector("#find-work");
const compactSearch = document.querySelector("#toolbar-search");
const manageAccess = document.querySelector("#manage-access");
const projectLinks = document.querySelector("#project-links");
const destinations = document.querySelector("#project-destinations");
const scopeBar = document.querySelector("#scope-bar");
const resetScope = document.querySelector("#reset-scope");
const contextBar = document.querySelector("#context-bar");
const pageLabels = { today: "Today", inbox: "Private inbox", notes: "Notes", access: "Workspace access", data: "Your data" };

function placeRail() {
  const desktop = !noWorkspaces && !isPhone.matches;
  if (desktop && brand.parentElement === shellHeader) {
    railPanel.parentElement.prepend(brand);
  } else if (!desktop && brand.parentElement !== shellHeader) {
    shellHeader.prepend(brand);
  }
  const accountParent = noWorkspaces ? shellHeader : railPanel;
  if (accountMenu.parentElement !== accountParent) accountParent.append(accountMenu);
  placeRailToggle();
  contextBar.hidden = searchButton.hidden = noWorkspaces;
  if (noWorkspaces) {
    settings.open = false;
    searchDialog.close();
    searchInput.value = "";
    setRail(true);
  }
}

// The key sits beside the name while the rail is open and in the bar above the page once it
// is closed. It is in the same place in the document, so Tab follows what the eye sees.
function placeRailToggle() {
  const inRail = !noWorkspaces && !isPhone.matches && !workspace.classList.contains("rail-closed");
  if ((railToggle.parentElement !== contextBar) === inRail) return;
  const focused = document.activeElement === railToggle;
  if (inRail) brand.after(railToggle);
  else contextBar.prepend(railToggle);
  if (focused) railToggle.focus({ preventScroll: true });
}

function setRail(visible) {
  workspace.classList.toggle("rail-closed", !visible);
  placeRailToggle();
  railToggle.setAttribute("aria-expanded", String(visible));
  railToggle.title = visible ? "Collapse sidebar" : "Expand sidebar";
  railToggle.setAttribute("aria-label", railToggle.title);
  if (!visible) settings.open = false;
}

function syncRail(locked) {
  const unavailable = locked || workspaceSelectionBusy || noWorkspaces;
  searchButton.disabled = compactSearch.disabled = manageAccess.disabled = unavailable;
  document.querySelector("#current-space").textContent = select.selectedOptions[0]?.textContent || "";
  document.querySelector("#current-page").textContent = pageLabels[workspaceView] || workHeading.textContent;
  projectLinks.hidden = !destinations.childElementCount || noWorkspaces || projectsWorkspace !== select.value;
  for (const link of destinations.children) {
    link.disabled = unavailable;
    if (supportsTaskStatus() && link.dataset.id === workProject.value) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  }
  const filters = [];
  if (!workSearch.hidden && workQuery) filters.push("Title contains \u201c" + workQuery + "\u201d");
  if (supportsTaskStatus()) {
    if (workProject.value) filters.push(workProject.selectedOptions[0].textContent);
    if (workPriority.value) filters.push(workPriority.selectedOptions[0].textContent + " priority");
    if (workTaskStatus.value !== DEFAULT_TASK_STATUS) filters.push(workTaskStatus.selectedOptions[0].textContent);
    if (workSort.value) filters.push("Sorted by " + workSort.selectedOptions[0].textContent.toLowerCase());
  }
  scopeBar.hidden = !filters.length;
  resetScope.disabled = unavailable;
  document.querySelector("#scope-text").textContent = filters.join(" \u00b7 ");
}

function renderDestinations(list) {
  const buttons = list.map(project => {
    const button = document.createElement("button");
    button.type = "button";
    button.dataset.id = project.id;
    button.title = project.name;
    const name = document.createElement("span");
    name.textContent = project.name;
    button.append(name);
    button.addEventListener("click", () => {
      if (!button.disabled && button.isConnected && projectsWorkspace === select.value) {
        openScope("", project.id);
      }
    });
    return button;
  });
  destinations.replaceChildren(...buttons);
  syncRail(showWork.disabled);
}

function openScope(query, project = "") {
  if (searchButton.disabled || !session || !select.value) return;
  closeWorkspaceMenu();
  settings.open = false;
  quickWorkView = undefined;
  savedTaskOption.remove();
  workView.value = "all";
  workPriority.value = workSort.value = "";
  workTaskStatus.value = query ? "" : DEFAULT_TASK_STATUS;
  workProject.value = project;
  workQuery = workSearchTitle.value = query;
  workTools.open = false;
  if (workspaceView === "work") loadWorkView();
  else switchWorkspaceView("work");
  workHeading.focus();
}

function openSearch() {
  if (searchButton.disabled || !session || searchDialog.open || workspace.hidden) return;
  settings.open = false;
  searchInput.value = workQuery;
  searchDialog.showModal();
  searchInput.select();
}

searchDialog.addEventListener("keydown", event => {
  if (event.key !== "Escape") return;
  event.preventDefault();
  searchDialog.close();
});
searchButton.addEventListener("click", openSearch);
compactSearch.addEventListener("click", openSearch);
document.querySelector("#close-search").addEventListener("click", () => searchDialog.close());
document.querySelector("#quick-search-form").addEventListener("submit", event => {
  event.preventDefault();
  const query = searchInput.value.trim();
  if (!query) {
    searchInput.focus();
    return;
  }
  searchDialog.close();
  openScope(query);
});
resetScope.addEventListener("click", () => openScope(""));
railToggle.addEventListener("click", () => setRail(workspace.classList.contains("rail-closed")));
isPhone.addEventListener("change", placeRail);
if (navigator.platform.includes("Mac")) searchButton.querySelector("kbd").textContent = "\u2318 K";
function closePreferences() {
  settings.open = false;
  settings.querySelector("summary").focus();
}
document.querySelector("#close-settings").addEventListener("click", closePreferences);
manageAccess.addEventListener("click", () => {
  settings.open = false;
  closeWorkspaceMenu();
  switchWorkspaceView("access");
  focusWorkspaceDestination(showAccess, document.querySelector("#access-heading"));
});
document.addEventListener("keydown", event => {
  if (event.defaultPrevented || event.isComposing || searchDialog.open) return;
  if ((event.metaKey || event.ctrlKey) && !event.altKey && !event.shiftKey && event.key.toLowerCase() === "k"
    && !searchButton.disabled && !workspace.hidden) {
    event.preventDefault();
    openSearch();
  } else if (event.key === "Escape" && settings.open && settings.contains(event.target)) {
    event.preventDefault();
    closePreferences();
  }
});
// Limit visual feedback to application status regions. User content is always rendered as text.
const feedbackObserver = new MutationObserver(records => {
  for (const {target} of records) {
    if (target.getAttribute?.("role") !== "status") continue;
    const message = target.textContent;
    if (/^(Could not|Unable|Failed|You no longer|Invalid|Your session is unavailable)/.test(message)) target.dataset.tone = "error";
    else if (/^(Loading|Saving|Creating|Checking|Importing)/.test(message)) target.dataset.tone = "loading";
    else if (/^(Saved|Created|Updated|Imported|Deleted|Task saved|Event saved)/.test(message)) target.dataset.tone = "success";
    else delete target.dataset.tone;
  }
});
feedbackObserver.observe(workspace, { childList: true, subtree: true });

function closeWorkspaceMenu() {
  settings.open = false;
  workspaceMenu.setAttribute("aria-expanded", "false");
}

function focusWorkspaceDestination(button, heading) {
  if (isPhone.matches || workspace.classList.contains("rail-closed")) {
    heading.tabIndex = -1;
    heading.focus();
  } else {
    button.focus();
  }
}

workspaceMenu.addEventListener("click", () => {
  workspaceMenu.setAttribute("aria-expanded", String(workspaceMenu.getAttribute("aria-expanded") !== "true"));
});
document.addEventListener("keydown", event => {
  if (event.key !== "Escape" || event.defaultPrevented || !isPhone.matches
    || workspaceMenu.getAttribute("aria-expanded") !== "true") return;
  if (!event.target.closest("#workspace-menu-panel, #account-menu, #workspace-menu")) return;
  closeWorkspaceMenu();
  workspaceMenu.focus();
});
viewNav.addEventListener("click", event => {
  const destination = event.target.closest("button[aria-pressed='true']");
  if (!destination) return;
  settings.open = false;
  if (!isPhone.matches) return;
  closeWorkspaceMenu();
  const headings = {
    "show-today": "work-heading",
    "show-work": "work-heading",
    "show-inbox": "inbox-heading",
    "show-notes": "notes-heading",
    "show-access": "access-heading",
    "show-calendar": "work-heading",
  };
  if (!destination.contains(document.activeElement) && document.activeElement !== document.body) return;
  focusWorkspaceDestination(destination, document.getElementById(headings[destination.id]));
});
document.querySelector("#sign-out").addEventListener("click", closeWorkspaceMenu);

function openWorkPanel(view) {
  switchWorkspaceView(view);
  if (window.matchMedia("(max-width: 40rem)").matches) {
    workHeading.focus({ preventScroll: true });
    workPanel.scrollIntoView({ block: "start" });
  }
}
showToday.addEventListener("click", () => openWorkPanel("today"));
showWork.addEventListener("click", () => {
  if (workView.value === "schedule" && scheduleLayout === "month") {
    workView.value = "all";
    if (workspaceView === "work") loadWorkView();
  }
  openWorkPanel("work");
});
showCalendar.addEventListener("click", () => {
  if (isScheduleView() && scheduleLayout === "month") return;
  scheduleLayout = "month";
  workView.value = "schedule";
  quickWorkView = undefined;
  resetWorkSearch();
  if (workspaceView === "work") loadWorkView();
  openWorkPanel("work");
});
showInbox.addEventListener("click", () => switchWorkspaceView("inbox"));
showNotes.addEventListener("click", () => switchWorkspaceView("notes"));
showAccess.addEventListener("click", () => switchWorkspaceView("access"));
showData.addEventListener("click", () => {
  switchWorkspaceView("data");
  closeWorkspaceMenu();
  document.querySelector("#data-heading").focus();
});
reviewInInbox.addEventListener("click", () => {
  switchWorkspaceView("inbox");
  focusWorkspaceDestination(showInbox, document.querySelector("#inbox-heading"));
});
retryReviews.addEventListener("click", loadTodayReviews);
retryEvents.addEventListener("click", loadTodayEvents);
function openWorkItems(status, workId) {
  workView.value = "all";
  resetWorkSearch();
  workPriority.value = workProject.value = workSort.value = "";
  workTaskStatus.value = status || DEFAULT_TASK_STATUS;
  if (workId) {
    savedTaskOption.textContent = "Saved task";
    delete savedTaskOption.dataset.kind;
    savedTaskOption.dataset.workId = workId;
    workView.add(savedTaskOption);
    workView.value = savedTaskOption.value;
  }
  switchWorkspaceView("work");
  if (workId) workView.focus();
  else focusWorkspaceDestination(showWork, workHeading);
}
openBlockedTasks.addEventListener("click", () => openWorkItems("blocked"));
// Open one item from the week agenda with its usual actions. Schedule keeps the chosen week
// and layout, so choosing Schedule again returns to the same week.
function openSavedItem(id, kind) {
  if (!session || !select.value || workView.disabled || !isAgendaView()) return;
  savedTaskOption.textContent = kind === "event" ? "Saved event" : "Saved task";
  savedTaskOption.dataset.kind = kind === "event" ? "event" : "task";
  savedTaskOption.dataset.workId = id;
  workView.add(savedTaskOption);
  workView.value = savedTaskOption.value;
  loadWorkView();
  workView.focus();
}
function setScheduleLayout(layout) {
  if (scheduleLayout === layout || !isScheduleView() || scheduleListButton.disabled) return;
  scheduleLayout = layout;
  syncWorkControls();
  loadWorkView();
}
monthToggle.addEventListener("click", () => setScheduleLayout("month"));
scheduleListButton.addEventListener("click", () => setScheduleLayout("list"));
scheduleWeekButton.addEventListener("click", () => setScheduleLayout("week"));
function openEventView(view) {
  workView.value = view;
  resetWorkSearch();
  switchWorkspaceView("work");
  focusWorkspaceDestination(showWork, workHeading);
}
openEvents.addEventListener("click", () => openEventView("events"));
openSchedule.addEventListener("click", () => openEventView("schedule"));
retryScheduleDeadlines.addEventListener("click", () => loadScheduleDeadlines());
moreScheduleDeadlines.addEventListener("click", () => loadScheduleDeadlines(true));
deadlineFilter.addEventListener("submit", event => {
  event.preventDefault();
  scheduleDeadlineDate = deadlineFromDate.value;
  void loadScheduleDeadlines();
});
openDueTasks.addEventListener("click", () => {
  dueFilterDate = dueFromDate.value = scheduleDeadlineDate;
  workView.value = "due";
  loadWorkView();
  workView.focus();
});
workView.addEventListener("change", () => {
  quickWorkView = undefined;
  if (workView.value !== "saved-task") savedTaskOption.remove();
  dueFilterDate = dueFromDate.value = "";
  loadWorkView();
});
function toggleQuickWorkView(kind, button) {
  if (button.disabled || workQuick.hidden) return;
  if (quickWorkView?.kind === kind) {
    quickWorkView = undefined;
  } else if (kind === "due") {
    const now = new Date();
    const from = localDate(now);
    now.setDate(now.getDate() + 6);
    quickWorkView = { kind, from, through: localDate(now) };
  } else {
    quickWorkView = { kind };
  }
  loadWorkView();
}
workQuickDue.addEventListener("click", () => toggleQuickWorkView("due", workQuickDue));
workQuickPriority.addEventListener("click", () => toggleQuickWorkView("priority", workQuickPriority));
dueDateFilter.addEventListener("submit", event => {
  event.preventDefault();
  if (dueDateFilter.hidden || applyDueDate.disabled) return;
  dueFilterDate = dueFromDate.value;
  void loadWork();
});
clearDueDate.addEventListener("click", () => {
  if (dueDateFilter.hidden || clearDueDate.disabled) return;
  dueFilterDate = dueFromDate.value = "";
  dueFromDate.focus();
  void loadWork();
});
workTaskStatus.addEventListener("change", () => loadWork());
workPriority.addEventListener("change", () => loadWork());
workSort.addEventListener("change", () => loadWork());
workProject.addEventListener("change", () => loadWork());
createProject.addEventListener("submit", async (event) => {
  event.preventDefault();
  if (saveProject.disabled || !session || !select.value) return;
  const name = projectName.value.trim();
  if (!name) {
    projectFeedback.textContent = "Enter a project name.";
    return;
  }
  const id = select.value;
  const version = sessionVersion;
  projectSaving = true;
  let recoveryControl;
  syncWorkControls();
  projectFeedback.textContent = "Creating project…";
  try {
    const project = await request("workspaces/" + encodeURIComponent(id) + "/projects", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name }),
    });
    if (version !== sessionVersion || id !== select.value) return;
    showProjects([...projects, project].sort((a, b) => a.name.localeCompare(b.name)));
    workProject.value = project.id;
    createProject.reset();
    projectFeedback.textContent = "Project created.";
    void loadWork();
  } catch (status) {
    if (version !== sessionVersion || id !== select.value || expired(status)) return;
    if (status === 403) {
      clearDeniedWork(status);
      createProject.reset();
      projectFeedback.textContent = "You no longer have permission to create projects. Refresh your workspaces.";
      return;
    }
    projectFeedback.textContent = status === 409
      ? "A project with that name already exists."
      : "Could not confirm project creation. Refresh workspaces before retrying.";
    recoveryControl = status === 409 ? projectName : refreshWorkspaces;
  } finally {
    if (version === sessionVersion && id === select.value) {
      // Check before the button is enabled again: a fast answer can arrive before the
      // browser moves focus off the disabled button.
      const lost = focusLost();
      projectSaving = false;
      syncWorkControls();
      if (recoveryControl && lost) recoveryControl.focus();
    }
  }
});
workSearch.addEventListener("submit", (event) => {
  event.preventDefault();
  if (workSearch.hidden || submitWorkSearch.disabled) return;
  workQuery = workSearchTitle.value = workSearchTitle.value.trim();
  void loadWork();
});
clearWorkSearch.addEventListener("click", () => {
  if (workSearch.hidden || clearWorkSearch.disabled) return;
  resetWorkSearch();
  workSearchTitle.focus();
  void loadWork();
});
more.addEventListener("click", async () => {
  // The next page continues from a row that may have just been completed: refresh first.
  if (held?.reload) await reloadHeldList(() => more.focus());
  void loadWork(true);
});
retryWork.addEventListener("click", () => {
  if (isAgendaView()) {
    loadWorkView();
    workHeading.focus();
  } else {
    void loadWork(false, "", "", "", focusWorkResult);
  }
});
undoTaskStatus.addEventListener("click", event => {
  // The page moved the focus here, so a second quick Enter was meant for the circle.
  if (!event.detail && quickPress?.keyboard && tooSoon(event, quickPress.at)) return;
  if (undoState) quickPress = { id: undoState.id, keyboard: !event.detail, at: performance.now() };
  void reopenTask();
});
refreshWorkspaces.addEventListener("click", () => loadWorkspaces());
retrySession.addEventListener("click", start);
signOut.addEventListener("click", endSession);
resetSession.addEventListener("click", endSession);
window.addEventListener("pagehide", clearSession);
window.addEventListener("pageshow", (event) => {
  if (event.persisted) void start();
});
void start();
