"use strict";

// 0067: a read-only week agenda inside Schedule. The browser works out its local week and
// sends the first local date plus the instants of local midnight on day 1 and day 8. The server
// filters tasks by date and events by that half-open window; it never sees a time zone.
function createWorkspaceWeek({ request, expired, context, denied, openItem, openDueFrom }) {
  const section = document.querySelector("#schedule-week");
  const heading = document.querySelector("#schedule-week-heading");
  const zone = document.querySelector("#schedule-week-zone");
  const status = document.querySelector("#schedule-week-status");
  const days = document.querySelector("#schedule-week-days");
  const previous = document.querySelector("#previous-week");
  const current = document.querySelector("#this-week");
  const next = document.querySelector("#next-week");
  const retry = document.querySelector("#retry-week");
  const openDue = document.querySelector("#week-open-due-tasks");
  const month = document.querySelector("#schedule-month");
  const monthHeading = document.querySelector("#month-heading");
  const monthGrid = document.querySelector("#month-grid");
  const monthAgenda = document.querySelector("#month-agenda");
  const monthStatus = document.querySelector("#month-status");
  const monthRetry = document.querySelector("#retry-month");
  let selectedDate;
  const priorityRank = { high: 0, normal: 1, low: 2 };
  let version = 0;
  // The chosen week's first local date ("YYYY-MM-DD"), or undefined for the current week.
  let chosen;
  let locked = false;
  let dueFrom = "";

  // 1 = Monday … 7 = Sunday, as Intl.Locale week info reports it. Falls back to Monday.
  function firstDayOfWeek() {
    try {
      const locale = new Intl.Locale(navigator.language);
      const info = typeof locale.getWeekInfo === "function" ? locale.getWeekInfo() : locale.weekInfo;
      const first = info?.firstDay;
      if (Number.isInteger(first) && first >= 1 && first <= 7) return first;
    } catch {
      // An unknown language tag or a browser without week info uses the fallback.
    }
    return 1;
  }

  // Calendar arithmetic uses local date parts. Adding 24-hour steps would drift across DST.
  function addDays(date, count) {
    return new Date(date.getFullYear(), date.getMonth(), date.getDate() + count);
  }

  function dateKey(date) {
    const parts = [date.getFullYear(), date.getMonth() + 1, date.getDate()];
    return parts.map((value, index) => String(value).padStart(index === 0 ? 4 : 2, "0")).join("-");
  }

  // Never new Date("YYYY-MM-DD"): that is UTC midnight, the previous day west of Greenwich.
  function fromKey(key) {
    const [year, month, day] = key.split("-").map(Number);
    return new Date(year, month - 1, day);
  }

  function startOfWeek(date) {
    const first = firstDayOfWeek() % 7;
    return addDays(date, -((date.getDay() - first + 7) % 7));
  }

  function weekStart() {
    return chosen ? fromKey(chosen) : startOfWeek(new Date());
  }

  function plural(count, noun) {
    return count + " " + noun + (count === 1 ? "" : "s");
  }

  function timeElement(value, format) {
    const element = document.createElement("time");
    element.dateTime = value;
    element.textContent = format.format(new Date(value));
    return element;
  }

  // How an event looks on one local day: [dayStart, dayEnd) in milliseconds.
  function eventTimes(event, dayStart, dayEnd, format) {
    if (event.start_date) return ["All day"];
    const starts = Date.parse(event.starts_at);
    const ends = Date.parse(event.ends_at);
    const startsToday = starts >= dayStart;
    const endsToday = ends <= dayEnd;
    if (startsToday && endsToday) {
      return [timeElement(event.starts_at, format), " – ", timeElement(event.ends_at, format)];
    }
    if (startsToday) return ["From ", timeElement(event.starts_at, format), ", continues"];
    if (endsToday) return ["Until ", timeElement(event.ends_at, format)];
    return ["All day (continues)"];
  }

  function taskCues(item, key, todayKey) {
    const cues = ["Task"];
    if (key < todayKey) cues.push("Overdue");
    if (item.data.status === "active") cues.push("Active");
    if (item.data.status === "blocked") cues.push("Blocked");
    if (item.priority === "high") cues.push("High priority");
    if (item.priority === "low") cues.push("Low priority");
    if (item.repeat) cues.push("Repeats " + repeatPhrase(item.repeat));
    if (item.checklist_total) cues.push("Checklist " + item.checklist_done + "/" + item.checklist_total);
    return cues.join(" · ");
  }

  function titleButton(item) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "week-title strip-title";
    button.textContent = item.data.title;
    button.disabled = locked;
    button.addEventListener("click", () => {
      if (!button.disabled && button.isConnected) openItem(item.id, item.data.kind);
    });
    return button;
  }

  function dayRows(page, start, cutoff) {
    const todayKey = dateKey(new Date());
    const timeFormat = new Intl.DateTimeFormat(undefined, { hour: "numeric", minute: "2-digit" });
    const dayFormat = new Intl.DateTimeFormat(undefined, { weekday: "long", day: "numeric", month: "long" });
    const rows = [];
    for (let index = 0; index < 7; index += 1) {
      const day = addDays(start, index);
      const dayStart = day.getTime();
      const dayEnd = addDays(start, index + 1).getTime();
      const key = dateKey(day);
      const row = document.createElement("li");
      const title = document.createElement("h4");
      title.id = "week-day-" + key;
      title.textContent = dayFormat.format(day) + (key === todayKey ? " · Today" : "");
      if (key === todayKey) row.setAttribute("aria-current", "date");
      row.append(title);
      const entries = [];
      for (const item of page.events) {
        const { starts_at: starts, ends_at: ends, start_date: first, end_date: after } = item.data;
        // An all-day event is matched by its dates (0150). ISO dates sort as text.
        if (first ? first > key || after <= key
          : Date.parse(starts) >= dayEnd || Date.parse(ends) <= dayStart) continue;
        const entry = document.createElement("li");
        const meta = document.createElement("span");
        meta.append("Event · ", ...eventTimes(item.data, dayStart, dayEnd, timeFormat));
        entry.append(stripHolder("calendar", "event"), titleButton(item), meta);
        entries.push(entry);
      }
      const tasks = page.tasks.filter(item => item.data.due_date === key);
      // Array sort is stable, so equal priorities keep the server's order.
      tasks.sort((a, b) => priorityRank[a.priority ?? "normal"] - priorityRank[b.priority ?? "normal"]);
      for (const item of tasks) {
        const entry = document.createElement("li");
        const meta = document.createElement("span");
        meta.textContent = taskCues(item, key, todayKey);
        const tone = key < todayKey ? "late" : key === todayKey ? "due" : "";
        entry.append(stripHolder("work", tone), titleButton(item), meta);
        entries.push(entry);
      }
      if (entries.length) {
        const list = document.createElement("ul");
        list.className = "strips";
        list.setAttribute("aria-labelledby", title.id);
        list.append(...entries);
        row.append(list);
      } else {
        const empty = document.createElement("p");
        empty.className = "week-empty";
        empty.textContent = "Nothing scheduled.";
        row.append(empty);
      }
      if (cutoff && key >= cutoff) {
        const note = document.createElement("p");
        note.className = "week-note";
        note.textContent = "This day may have more items than shown.";
        row.append(note);
      }
      rows.push(row);
    }
    return rows;
  }

  // The first local day that might be missing items when a list reached its limit.
  function truncatedFrom(page, start) {
    const firstKey = dateKey(start);
    const keys = [];
    if (page.more_tasks && page.tasks.length) keys.push(page.tasks.at(-1).data.due_date);
    if (page.more_events && page.events.length) {
      const last = page.events.at(-1).data;
      keys.push(last.start_date ?? dateKey(new Date(last.starts_at)));
    }
    if (!keys.length && (page.more_tasks || page.more_events)) keys.push(firstKey);
    if (!keys.length) return "";
    const earliest = keys.sort()[0];
    return earliest < firstKey ? firstKey : earliest;
  }

  function readWeek(path, start) {
    const query = new URLSearchParams({
      start_date: dateKey(start),
      window_start: start.toISOString(),
      window_end: addDays(start, 7).toISOString(),
    });
    return request(path + "/work-week?" + query);
  }

  function drawMonth(first, weeks) {
    const weekday = new Intl.DateTimeFormat(undefined, { weekday: "short" });
    const fullDate = new Intl.DateTimeFormat(undefined, { dateStyle: "full" });
    const today = dateKey(new Date());
    const cells = [];
    for (let i = 0; i < 7; i++) {
      const label = document.createElement("span");
      label.textContent = weekday.format(addDays(weeks[0].start, i));
      cells.push(label);
    }
    for (const { page, start } of weeks) {
      const cutoff = truncatedFrom(page, start);
      const rows = dayRows(page, start, cutoff);
      rows.forEach((row, index) => {
        const day = addDays(start, index);
        if (day.getMonth() !== first.getMonth()) return;
        const key = dateKey(day);
        const count = row.querySelectorAll(".week-title").length;
        const incomplete = cutoff && key >= cutoff;
        const cell = document.createElement("button");
        cell.type = "button";
        cell.dataset.date = key;
        cell.textContent = String(day.getDate());
        cell.disabled = locked;
        cell.setAttribute("aria-label", fullDate.format(day) + ", " + plural(count, "item")
          + (incomplete ? ", possibly incomplete" : ""));
        cell.setAttribute("aria-pressed", String(key === selectedDate));
        if (today === key) cell.setAttribute("aria-current", "date");
        if (count || incomplete) {
          const badge = document.createElement("small");
          badge.dataset.count = incomplete ? count + "+" : String(count);
          badge.setAttribute("aria-hidden", "true");
          cell.append(badge);
          const firstTitle = row.querySelector(".week-title");
          if (firstTitle) {
            const preview = document.createElement("span");
            preview.className = "month-preview";
            preview.dataset.title = firstTitle.textContent;
            preview.setAttribute("aria-hidden", "true");
            cell.append(preview);
            cell.setAttribute("aria-label", cell.getAttribute("aria-label") + ", " + firstTitle.textContent);
          }
        }
        function selectDay() {
          selectedDate = key;
          monthGrid.querySelector('[aria-pressed="true"]')?.setAttribute("aria-pressed", "false");
          cell.setAttribute("aria-pressed", "true");
          monthAgenda.replaceChildren(row);
          for (const button of row.querySelectorAll("button")) button.disabled = locked;
        }
        cell.addEventListener("click", selectDay);
        if (key === selectedDate) selectDay();
        cells.push(cell);
      });
    }
    monthGrid.replaceChildren(...cells);
    monthGrid.querySelector("button").classList.add("start-" + (first.getDay() - weeks[0].start.getDay() + 7) % 7);
  }

  async function loadMonth() {
    const path = context();
    if (!path) return;
    clear();
    const token = version;
    selectedDate ??= dateKey(new Date());
    const selected = fromKey(selectedDate);
    const first = new Date(selected.getFullYear(), selected.getMonth(), 1);
    const starts = [];
    for (let day = startOfWeek(first); day <= new Date(first.getFullYear(), first.getMonth() + 1, 0); day = addDays(day, 7)) {
      starts.push(day);
    }
    month.hidden = false;
    monthHeading.textContent = first.toLocaleDateString(undefined, { year: "numeric", month: "long" });
    monthStatus.textContent = "Loading month...";
    try {
      const results = await Promise.allSettled(starts.map(start => readWeek(path, start)));
      if (token !== version) return;
      // A transient error must not mask a concurrent access revocation.
      const errors = results.filter(result => result.status === "rejected").map(result => result.reason);
      if (errors.length) throw errors.includes(401) ? 401 : errors.includes(403) ? 403 : errors[0];
      const weeks = results.map((result, index) => ({ start: starts[index], page: result.value }));
      drawMonth(first, weeks);
      monthStatus.textContent = "Events and tasks due in " + (Intl.DateTimeFormat().resolvedOptions().timeZone || "local time")
        + ". Select a date for details.";
    } catch (problem) {
      if (token !== version || expired(problem) || (problem === 403 && denied(problem))) return;
      monthStatus.textContent = "Could not load this month.";
      monthRetry.hidden = false;
    }
  }

  function shiftMonth(offset) {
    if (!context()) return;
    const date = fromKey(selectedDate);
    selectedDate = offset ? dateKey(new Date(date.getFullYear(), date.getMonth() + offset, 1)) : undefined;
    void loadMonth();
  }

  document.querySelector("#previous-month").addEventListener("click", () => shiftMonth(-1));
  document.querySelector("#this-month").addEventListener("click", () => shiftMonth(0));
  document.querySelector("#next-month").addEventListener("click", () => shiftMonth(1));
  monthRetry.addEventListener("click", () => {
    monthHeading.focus();
    void loadMonth();
  });

  async function load(layout) {
    if (layout === "month") return loadMonth();
    if (!month.hidden) clear();
    const path = context();
    if (!path) {
      clear();
      return;
    }
    const loadVersion = ++version;
    const start = weekStart();
    const weekLabel = "Week of " + new Intl.DateTimeFormat(undefined, { dateStyle: "full" }).format(start);
    section.hidden = false;
    heading.textContent = weekLabel;
    zone.textContent = "Times are in your time zone: "
      + (Intl.DateTimeFormat().resolvedOptions().timeZone || "unknown");
    days.replaceChildren();
    retry.hidden = openDue.hidden = true;
    dueFrom = "";
    status.textContent = "Loading week…";
    try {
      const page = await readWeek(path, start);
      if (loadVersion !== version) return;
      const cutoff = truncatedFrom(page, start);
      days.replaceChildren(...dayRows(page, start, cutoff));
      let message = weekLabel + ": " + plural(page.events.length, "event") + ", "
        + plural(page.tasks.length, "task") + ".";
      if (cutoff) {
        const cutoffLabel = new Intl.DateTimeFormat(undefined, { dateStyle: "long" }).format(fromKey(cutoff));
        message += " Days from " + cutoffLabel + " onward may be incomplete.";
      }
      if (page.more_tasks && page.tasks.length) {
        dueFrom = page.tasks.at(-1).data.due_date;
        openDue.hidden = false;
      }
      status.textContent = message;
      sync(locked);
    } catch (problem) {
      // A late answer for an older week, workspace, or session is ignored, even a 401 or 403.
      if (loadVersion !== version || expired(problem)) return;
      if (problem === 403 && denied(problem)) return;
      days.replaceChildren();
      status.textContent = "Could not load this week.";
      retry.hidden = false;
    }
  }

  function navigate(target) {
    if (!context()) return;
    chosen = target;
    void load();
  }

  function clear() {
    version += 1;
    month.hidden = monthRetry.hidden = true;
    monthAgenda.replaceChildren();
    monthGrid.replaceChildren();
    monthStatus.textContent = "";
    days.replaceChildren();
    heading.textContent = zone.textContent = status.textContent = "";
    retry.hidden = openDue.hidden = true;
    dueFrom = "";
    section.hidden = true;
  }

  function reset() {
    selectedDate = chosen = undefined;
    clear();
  }

  function sync(navigationLocked) {
    locked = navigationLocked;
    for (const button of month.querySelectorAll("button")) button.disabled = locked;
    retry.disabled = openDue.disabled = navigationLocked;
    for (const button of days.querySelectorAll("button")) button.disabled = navigationLocked;
  }

  // The week buttons stay enabled while loading; the version check keeps the last request.
  previous.addEventListener("click", () => navigate(dateKey(addDays(weekStart(), -7))));
  next.addEventListener("click", () => navigate(dateKey(addDays(weekStart(), 7))));
  current.addEventListener("click", () => navigate(undefined));
  retry.addEventListener("click", () => {
    if (retry.disabled || !context()) return;
    heading.focus();
    void load();
  });
  openDue.addEventListener("click", () => {
    if (!openDue.disabled && dueFrom) openDueFrom(dueFrom);
  });

  return { load, clear, reset, sync, selectedDay: () => month.hidden ? undefined : selectedDate };
}
