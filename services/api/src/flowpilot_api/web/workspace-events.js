"use strict";

// Event times (0138). Every view shows the viewer's own time. When the event's time zone
// gives a different clock time, a second line adds it.
const eventDay = { weekday: "short", month: "short", day: "numeric" };
const eventClock = { hour: "numeric", minute: "2-digit" };

function eventDate(date) {
  const now = new Date();
  const tomorrow = new Date(now.getFullYear(), now.getMonth(), now.getDate() + 1);
  if (date.toDateString() === now.toDateString()) return "Today";
  if (date.toDateString() === tomorrow.toDateString()) return "Tomorrow";
  const year = date.getFullYear() === now.getFullYear() ? undefined : "numeric";
  return date.toLocaleDateString(undefined, { ...eventDay, year });
}

// "Today" and "Tomorrow" are lowercase in the middle of a line.
function inLine(date) {
  return eventDate(date).replace(/^T(?=oday$|omorrow$)/, "t");
}

// "YYYY-MM-DD" as that day on the viewer's own calendar. An all-day event is a date, so no
// time zone may move it (0150).
function calendarDay(date, offset = 0) {
  const [year, month, day] = date.split("-").map(Number);
  return new Date(year, month - 1, day + offset, 12);
}

function drawAllDay(line, startDate, endDate) {
  const days = [calendarDay(startDate), calendarDay(endDate, -1)].map(inLine);
  line.replaceChildren("All day, " + [...new Set(days)].join(" to "));
}

// Not Intl's formatRange: when clocks go back, it shows 1:30 to 1:30 AM as "1:30 AM".
function drawEventLine(line, startsAt, endsAt) {
  const starts = new Date(startsAt);
  const ends = new Date(endsAt);
  const sameDay = starts.toDateString() === ends.toDateString();
  // On a day when the clocks change, a time can occur twice, so name the zone.
  const before = new Date(starts).setHours(0, 0, 0, 0);
  const after = new Date(ends).setHours(24, 0, 0, 0);
  const changes = new Date(before).getTimezoneOffset() !== new Date(after).getTimezoneOffset();
  const options = { ...eventClock, timeZoneName: changes ? "short" : undefined };
  let [first, last] = [starts, ends].map(time => time.toLocaleTimeString(undefined, options));
  // "9:21 to 9:51 AM" needs one AM. The text after the last digit is the part they share.
  const suffix = /\P{Nd}*$/u.exec(last)[0];
  if (sameDay && first.endsWith(suffix)) first = first.slice(0, first.length - suffix.length);
  else if (!sameDay) last = inLine(ends) + ", " + last;
  const [start, end] = [startsAt, endsAt].map(value => {
    const timestamp = document.createElement("time");
    timestamp.dateTime = value;
    return timestamp;
  });
  start.textContent = eventDate(starts) + ", " + first;
  end.textContent = last;
  line.replaceChildren(start, " to ", end);
}

function eventLine(event) {
  const line = document.createElement("span");
  line.className = "event-time";
  if (event.start_date) {
    Object.assign(line.dataset, { start: event.start_date, end: event.end_date });
    drawAllDay(line, event.start_date, event.end_date);
  } else drawEventLine(line, event.starts_at, event.ends_at);
  return line;
}

// The time in the event's own zone, or "" when the viewer's clock shows the same.
function eventZoneNote(event) {
  if (event.start_date) return "";
  let timeZone = event.time_zone;
  try {
    new Intl.DateTimeFormat(undefined, { timeZone });
  } catch (error) {
    if (!(error instanceof RangeError)) throw error;
    // The API may know a time zone identifier that this browser does not.
    timeZone = "UTC";
  }
  // Compare what the two clocks show, not the zones' names.
  const clocks = value => [timeZone, undefined].map(zone =>
    new Date(value).toLocaleString("en-US", { timeZone: zone }));
  const differs = value => new Set(clocks(value)).size > 1;
  const startDiffers = differs(event.starts_at);
  if (!startDiffers && !differs(event.ends_at)) return "";
  // The start is enough, unless a clock change means that only the end differs.
  const value = startDiffers ? event.starts_at : event.ends_at;
  const [date, ownDate] = clocks(value).map(text => text.split(",")[0]);
  // "Europe/London" is a place. "UTC" and "US/Eastern" are not, so use their short names.
  const city = /^(?!Etc|US|Canada|Brazil|Chile|Mexico).+\/(.+)$/.exec(timeZone)?.[1].replaceAll("_", " ");
  return (startDiffers ? "" : "ends ") + new Date(value).toLocaleString(undefined, {
    ...(date !== ownDate && eventDay), ...eventClock, timeZone, timeZoneName: city ? undefined : "short",
  }) + (city ? " in " + city : "");
}

function renderEventTimes(row, event) {
  row.append(eventLine(event));
  const note = eventZoneNote(event);
  if (!note) return;
  const line = document.createElement("span");
  line.textContent = note;
  row.append(line);
}

// A page left open past midnight must not keep calling today's event "Tomorrow".
let eventLinesDrawn = new Date().toDateString();
setInterval(() => {
  const day = new Date().toDateString();
  if (day === eventLinesDrawn) return;
  eventLinesDrawn = day;
  for (const line of document.querySelectorAll(".event-time")) {
    if (line.dataset.start) drawAllDay(line, line.dataset.start, line.dataset.end);
    else drawEventLine(line, ...Array.from(line.querySelectorAll("time"), timestamp => timestamp.dateTime));
  }
}, 60_000);

function createWorkspaceEvents({
  day,
  request, context, expired, reload, offerReload, focusRetry, focusLost, deny, syncControls,
}) {
  const editor = document.querySelector("#event-editor");
  const heading = document.querySelector("#event-editor-heading");
  const fields = document.querySelector("#event-fields");
  const title = document.querySelector("#event-title");
  const description = document.querySelector("#event-description");
  const zone = document.querySelector("#event-zone");
  const start = document.querySelector("#event-start");
  const times = document.querySelector("#event-times");
  const allDay = document.querySelector("#event-all-day");
  const end = document.querySelector("#event-end");
  const create = document.querySelector("#new-event");
  const save = document.querySelector("#save-event");
  const close = document.querySelector("#close-event-editor");
  const feedback = document.querySelector("#event-feedback");

  let generation = 0;
  let item;
  let opener;
  let initial;
  let pending = false;
  let paused = false;

  function readSchedule() {
    return { time_zone: zone.value.trim(), starts_at: start.value, ends_at: end.value };
  }

  function closeEditor() {
    editor.reset();
    editor.hidden = true;
    item = initial = opener = undefined;
  }

  function clear() {
    generation += 1;
    pending = paused = false;
    save.disabled = close.disabled = fields.disabled = false;
    create.hidden = true;
    feedback.textContent = "";
    closeEditor();
  }

  function open(record, schedule, trigger = create) {
    item = record;
    opener = trigger;
    title.value = item?.data.title ?? "";
    description.value = item?.data.description ?? "";
    if (schedule) {
      zone.value = schedule.time_zone;
      // Native controls support milliseconds. Omit unchanged times when saving.
      start.value = schedule.starts_at.replace(/(\.\d{3})\d+$/, "$1");
      end.value = schedule.ends_at.replace(/(\.\d{3})\d+$/, "$1");
    } else {
      zone.value = Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";
      const date = day?.();
      if (date) {
        start.value = date + "T09:00";
        end.value = date + "T10:00";
      }
    }
    initial = { title: title.value, description: description.value, shown: readSchedule(), schedule };
    // The server refuses new times for an all-day event, so only its text can be edited.
    times.hidden = Boolean(item?.data.start_date);
    allDay.hidden = !times.hidden;
    heading.textContent = item ? "Edit event" : "New private event";
    save.textContent = item ? "Save event changes" : "Create event";
    feedback.textContent = "";
    editor.hidden = false;
    syncControls();
    title.focus();
  }

  async function openExisting(record, trigger) {
    const current = context();
    if (!current || create.disabled) return;
    const version = generation;
    pending = true;
    syncControls();
    feedback.textContent = "Loading event…";
    try {
      const schedule = await request(current.path + "/work/" + encodeURIComponent(record.id)
        + "/event-details");
      if (version !== generation) return;
      if (schedule.version !== record.version) {
        feedback.textContent = "This event changed. Refresh the work list before trying again.";
        paused = true;
        offerReload();
        return;
      }
      open(record, schedule, trigger);
    } catch (status) {
      if (version !== generation || expired(status)) return;
      if (status === 403 || status === 404) deny(status);
      else feedback.textContent = "Could not open the event. Try again.";
    } finally {
      if (version === generation) {
        pending = false;
        syncControls();
        if (editor.hidden && paused) focusRetry();
        else if (editor.hidden && trigger.isConnected && focusLost()) visibleWorkControl(trigger).focus();
      }
    }
  }

  async function mutate(path, method, body, success, restoreFocus = false, finished = false) {
    const current = context();
    if (!current || pending || paused) return;
    const version = generation;
    pending = true;
    save.disabled = close.disabled = fields.disabled = true;
    syncControls();
    feedback.textContent = "Saving event…";
    let validationError;
    try {
      await request(current.path + path, {
        method,
        headers: { "Content-Type": "application/json", "X-CSRF-Token": current.csrf },
        body: JSON.stringify(body),
      }, errors => {
        if (typeof errors === "string") {
          validationError = errors;
          return;
        }
        if (!Array.isArray(errors)) return;
        const labels = { starts_at: "Start", ends_at: "End", time_zone: "Time zone" };
        const known = errors.find(error => Array.isArray(error?.loc)
          && Object.hasOwn(labels, error.loc.at(-1)));
        if (known && typeof known.msg === "string") {
          validationError = labels[known.loc.at(-1)] + ": " + known.msg.replace(/^Value error, /, "");
        } else if (errors.some(error => error?.msg === "Value error, Event end must follow start")) {
          validationError = "Event end must follow start.";
        }
      });
      if (version === generation) reload(success, restoreFocus, finished);
    } catch (status) {
      if (version !== generation || expired(status)) return;
      if (status === 403 || status === 404) {
        deny(status);
        return;
      }
      paused = status !== 422;
      if (paused) offerReload();
      feedback.textContent = status === 422
        ? validationError || "Check the event title, description, times, and time zone."
        : status === 409
          ? "This event changed. Refresh the work list before trying again."
          : "Could not confirm the save. Refresh the work list before trying again.";
    } finally {
      if (version === generation) {
        pending = false;
        close.disabled = fields.disabled = false;
        save.disabled = paused;
        syncControls();
        // The editor controls and Retry become usable only after synchronization.
        if (paused && editor.hidden) focusRetry();
        if (!editor.hidden && focusLost()) (paused ? close : save).focus();
      }
    }
  }

  editor.addEventListener("submit", event => {
    event.preventDefault();
    if (editor.hidden || save.disabled) return;
    const details = {
      title: item && title.value === initial.title ? item.data.title : title.value.trim(),
      description: item && description.value === initial.description
        ? item.data.description : description.value.trim() || null,
    };
    if (!details.title) {
      feedback.textContent = "Enter an event title.";
      return;
    }
    const schedule = readSchedule();
    if (item) {
      const changed = Object.entries(schedule).some(([key, value]) => value !== initial.shown[key]);
      if (changed) {
        for (const key of ["starts_at", "ends_at"]) {
          if (schedule[key] !== initial.shown[key]) continue;
          schedule[key] = schedule.time_zone === item.data.time_zone ? null : initial.schedule[key];
        }
      }
      void mutate("/work/" + encodeURIComponent(item.id) + "/event-details", "PATCH", {
        expected_version: item.version, details, schedule: changed ? schedule : null,
      }, "Event updated.");
    } else {
      void mutate("/work-events", "POST", { ...details, schedule }, "Event created.");
    }
  });

  create.addEventListener("click", () => {
    if (!create.hidden && !create.disabled) open();
  });
  close.addEventListener("click", () => {
    if (pending) return;
    const trigger = opener;
    closeEditor();
    if (!paused) feedback.textContent = "";
    syncControls();
    if (trigger?.isConnected) (paused ? document.querySelector("#retry-work") : visibleWorkControl(trigger)).focus();
  });

  function renderActions(row, record, own, moreActions) {
    if (record.data.status !== "scheduled") return;
    const actions = document.createElement("div");
    actions.className = "actions event-actions";
    const button = (container, label, role, handler) => {
      const control = document.createElement("button");
      control.type = "button";
      control.textContent = label;
      control.className = role;
      control.addEventListener("click", handler);
      container.append(control);
    };
    if (own) button(actions, "Edit event", "btn-secondary", event => void openExisting(record, event.currentTarget));
    const cancel = document.createElement("div");
    cancel.className = "actions event-actions";
    button(cancel, "Cancel event", "btn-danger", () => {
      if (pending || paused || !editor.hidden || !row.isConnected) return;
      if (!window.confirm("Cancel this event? It cannot be reopened.")) return;
      void mutate("/work/" + encodeURIComponent(record.id) + "/transitions", "POST", {
        expected_version: record.version, target: "canceled",
      }, "Event canceled.", true, true);
    });
    if (own) moreActions.append(actions);
    moreActions.append(cancel);
  }

  return {
    clear,
    renderActions,
    locked: () => !editor.hidden || pending,
    paused: () => paused,
    showCreate(visible) { create.hidden = !visible; },
    disableCreate(disabled) { create.disabled = disabled || paused; },
    showFeedback(message) { feedback.textContent = message; },
  };
}
