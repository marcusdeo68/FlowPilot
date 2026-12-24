"use strict";

// Pilot feedback: a header button opens a panel to send a message to the pilot
// operator and to review or delete your own messages. Changing workspace or view
// keeps the draft; only signing out or an expired session clears it.
function createWorkspaceFeedback({
  request,
  expired,
  currentScreen,
  writeLimitProblem,
  writeAdmitted,
}) {
  const opener = document.querySelector("#open-feedback");
  const panel = document.querySelector("#feedback-panel");
  const heading = document.querySelector("#feedback-heading");
  const form = document.querySelector("#feedback-form");
  const category = document.querySelector("#feedback-category");
  const message = document.querySelector("#feedback-message");
  const count = document.querySelector("#feedback-count");
  const screen = document.querySelector("#feedback-screen");
  const screenName = document.querySelector("#feedback-screen-name");
  const writeHint = document.querySelector("#feedback-write-hint");
  const send = document.querySelector("#send-feedback");
  const close = document.querySelector("#close-feedback");
  const status = document.querySelector("#feedback-status");
  const list = document.querySelector("#feedback-items");
  const screens = {
    start: "Start",
    today: "Today",
    work: "Work items",
    inbox: "Private inbox",
    notes: "Notes",
    access: "Workspace access",
    data: "Your data",
  };
  const categories = { bug: "Something is broken", idea: "Idea or request", other: "Other" };
  let session;
  let generation = 0;
  let listVersion = 0;
  let sending = false;
  let shownScreen = "start";

  function syncCount() {
    count.textContent = `${message.value.length.toLocaleString("en-US")} of 2,000 characters`;
  }

  function syncSend() {
    const canWrite = Boolean(session?.can_write);
    writeHint.hidden = canWrite;
    send.disabled = sending || !canWrite;
    // Keep the draft stable until the server answers.
    message.readOnly = category.disabled = screen.disabled = sending;
  }

  function syncScreen() {
    const current = currentScreen();
    shownScreen = Object.hasOwn(screens, current) ? current : "start";
    screenName.textContent = screens[shownScreen];
  }

  function showEmpty() {
    if (!list.children.length) status.textContent = "You have not sent any feedback yet.";
  }

  function entry(item) {
    const row = document.createElement("li");
    const text = document.createElement("p");
    text.dir = "auto";
    text.textContent = item.message;
    const meta = document.createElement("span");
    const parts = [categories[item.category] || "Other", new Date(item.created_at).toLocaleString()];
    if (item.screen && Object.hasOwn(screens, item.screen)) parts.push(`Screen: ${screens[item.screen]}`);
    meta.textContent = parts.join(" · ");
    row.append(stripHolder("feedback"), text, meta);
    if (session?.can_write) {
      const remove = document.createElement("button");
      remove.type = "button";
      remove.textContent = "Delete feedback";
      remove.className = "btn-quiet btn-danger";
      remove.addEventListener("click", () => void deleteEntry(item.id, row, remove));
      row.append(remove);
    }
    return row;
  }

  // A notice (such as an unconfirmed send) stays visible while the list reloads.
  async function load(notice = "") {
    const version = ++listVersion;
    const owner = generation;
    status.textContent = notice || "Loading your feedback…";
    try {
      const loaded = await request("feedback");
      if (version !== listVersion || owner !== generation) return;
      list.replaceChildren(...loaded.items.map(entry));
      status.textContent = notice;
      if (!notice) showEmpty();
    } catch (failure) {
      if (version !== listVersion || owner !== generation || expired(failure)) return;
      status.textContent = `${notice ? notice + " " : ""}`
        + "Could not load your feedback. Close and open Feedback to retry.";
    }
  }

  async function deleteEntry(id, row, button) {
    if (!session?.can_write) return;
    if (!window.confirm("Delete this feedback message? This cannot be undone.")) return;
    const owner = generation;
    button.disabled = true;
    try {
      await request(`feedback/${encodeURIComponent(id)}/delete`, { method: "POST" });
      if (owner !== generation) return;
      row.remove();
      heading.focus();
      // Reload so a list load already in flight cannot bring the row back.
      void load("Feedback deleted.");
    } catch (failure) {
      if (owner !== generation || expired(failure)) return;
      if (failure === 404) {
        // Already deleted, for example from another tab.
        row.remove();
        status.textContent = "";
        showEmpty();
        heading.focus();
        return;
      }
      button.disabled = false;
      status.textContent = failure === 403
        ? "This session cannot delete feedback. Sign in again with write access."
        : "Could not delete your feedback. Try again.";
    }
  }

  function retryText(seconds) {
    if (!Number.isFinite(seconds) || seconds <= 0) return "later";
    if (seconds >= 3600) {
      const hours = Math.ceil(seconds / 3600);
      return `in about ${hours} hour${hours === 1 ? "" : "s"}`;
    }
    const minutes = Math.max(1, Math.ceil(seconds / 60));
    return `in about ${minutes} minute${minutes === 1 ? "" : "s"}`;
  }

  function problem(response) {
    switch (response.status) {
      case 422:
        return "Check your message: write 1 to 2,000 characters of text without control characters.";
      case 429:
        return `You can send 10 messages a day. Try again ${retryText(Number(response.headers.get("Retry-After")))}.`;
      case 409:
        return "You have 50 saved messages. Delete some under Your feedback first.";
      case 503:
        return "Feedback is temporarily unavailable. Try again in a moment.";
      case 403:
        return "This session cannot send feedback. Sign in again with write access.";
      default:
        return "Could not send your feedback. Try again.";
    }
  }

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (!session?.can_write || sending) return;
    if (!message.value.trim()) {
      status.textContent = "Write your feedback before sending.";
      message.focus();
      return;
    }
    const owner = generation;
    const body = { category: category.value, message: message.value };
    if (screen.checked) body.screen = shownScreen;
    sending = true;
    syncSend();
    status.textContent = "Sending your feedback…";
    let response;
    let created;
    try {
      response = await fetch("/api/v2/feedback", {
        method: "POST",
        credentials: "same-origin",
        cache: "no-store",
        headers: { "Content-Type": "application/json", "X-CSRF-Token": session.csrf_token },
        body: JSON.stringify(body),
      });
      if (response.status === 201) created = await response.json();
    } catch {
      if (owner !== generation) return;
      sending = false;
      syncSend();
      void load("Could not confirm sending. Check Your feedback before resending.");
      return;
    }
    if (owner !== generation) return;
    sending = false;
    syncSend();
    if (created) {
      writeAdmitted();
      list.prepend(entry(created));
      form.reset();
      syncCount();
      // Reload so a list load already in flight cannot drop the new message.
      void load("Thanks — your feedback was sent.");
      return;
    }
    if (expired(response.status)) return;
    // The account-wide write limit is not the 10-a-day feedback limit.
    const limited = await writeLimitProblem(response);
    if (owner !== generation) return;
    status.textContent = limited ?? problem(response);
  });

  message.addEventListener("input", syncCount);

  opener.addEventListener("click", () => {
    if (!session) return;
    if (!panel.hidden) {
      closePanel();
      return;
    }
    panel.hidden = false;
    opener.setAttribute("aria-expanded", "true");
    syncScreen();
    syncSend();
    heading.focus();
    void load();
  });

  function closePanel() {
    panel.hidden = true;
    opener.setAttribute("aria-expanded", "false");
    opener.focus();
  }

  close.addEventListener("click", closePanel);

  return {
    show(current) {
      session = current;
      opener.hidden = false;
      syncSend();
      syncCount();
    },
    clear() {
      generation += 1;
      listVersion += 1;
      session = undefined;
      sending = false;
      panel.hidden = opener.hidden = true;
      opener.setAttribute("aria-expanded", "false");
      form.reset();
      list.replaceChildren();
      status.textContent = screenName.textContent = "";
      syncCount();
      syncSend();
    },
  };
}
