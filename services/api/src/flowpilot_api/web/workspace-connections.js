"use strict";

// One connected outside account (0111, 0117): connect, import and disconnect. Hidden
// unless the server reports it as available. Connecting leaves FlowPilot for the
// provider's consent page and comes back through a confirmation page; the account is
// shown with textContent only. An import runs only when the person clicks.
function createWorkspaceConnection({ name, label, words, request, expired, target, imported, ended, changed }) {
  const path = "connections/" + name;
  const find = part => document.querySelector(`#${name}-${part}`);
  const panel = find("panel");
  const disclosure = find("disclosure");
  const state = find("state");
  const connect = find("connect");
  const disconnect = find("disconnect");
  const importNow = find("import"); // Absent for a connection with nothing to import.
  const importStatus = find("import-status");

  let generation = 0;
  let current;
  let busy = false;

  function render() {
    const connected = Boolean(current?.connected);
    const account = current?.account_email ?? current?.account_name;
    disclosure.textContent = current?.disclosure ?? "";
    if (connected) {
      state.textContent = current.status === "expired"
        ? `${label} access for ${account} expired. Connect again to continue.`
        : `Connected as ${account}.`;
    } else {
      state.textContent = "Not connected.";
    }
    connect.textContent = connected ? "Connect again" : "Connect " + label;
    connect.hidden = connected && current.status !== "expired";
    disconnect.hidden = !connected;
    connect.disabled = disconnect.disabled = busy;
    if (!importNow) return;
    importNow.hidden = !connected || current.status !== "active" || !target();
    importNow.disabled = busy;
  }

  async function load() {
    const version = ++generation;
    try {
      const result = await request(path);
      if (version !== generation) return;
      current = result;
      panel.hidden = false;
      render();
      changed?.(current);
    } catch (status) {
      if (version !== generation || expired(status)) return;
      // 404 means the feature is off; any other failure keeps the panel hidden too.
      panel.hidden = true;
      if (status === 404) changed?.(undefined);
    }
  }

  connect.addEventListener("click", async () => {
    if (busy || !current) return;
    const version = generation;
    let problem;
    busy = true;
    render();
    state.textContent = `Opening ${words.company}…`;
    try {
      const result = await request(path + "/start", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ disclosure_version: current.disclosure_version }),
      }, detail => { problem = detail; });
      // Signed out or switched while waiting: do not leave for the provider.
      if (version !== generation) return;
      // If the browser asks about unsaved text and the person stays, connecting is over.
      // The timer waits behind that question; a person who leaves is gone before it ends.
      window.addEventListener("beforeunload", event => {
        if (!event.defaultPrevented) return;
        setTimeout(() => {
          if (version !== generation) return;
          busy = false;
          render();
          if (document.activeElement === document.body) connect.focus();
        }, 1000);
      }, { once: true });
      window.location.assign(result.authorization_url);
    } catch (status) {
      if (version !== generation) return;
      busy = false;
      if (expired(status)) return;
      render();
      state.textContent = `Could not start connecting ${label}. Try again.`;
      if (status === 409 && typeof problem === "string") {
        // Another tab may have connected, so show the current buttons with the reason.
        await load();
        if (version + 1 === generation) state.textContent = problem;
      }
    }
  });

  importNow?.addEventListener("click", async () => {
    const workspace = target();
    if (busy || !workspace) return;
    const version = generation;
    let problem;
    busy = true;
    render();
    importStatus.textContent = words.importing;
    try {
      const result = await request(path + "/import", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ workspace_id: workspace }),
      }, detail => { problem = detail; });
      if (version !== generation) return;
      busy = false;
      render();
      const stayed = target() === workspace;
      importStatus.textContent = words.result(result)
        + (words.added(result) && !stayed ? " They are in the workspace you had open." : "");
      if (words.added(result) && stayed) imported?.();
    } catch (status) {
      if (version !== generation) return;
      busy = false;
      if (expired(status)) return;
      render();
      if (status === 409 && typeof problem === "string") {
        importStatus.textContent = problem;
        load(); // The connection may have expired or gone.
        ended?.();
      } else if (status === 403) {
        importStatus.textContent = words.forbidden;
      } else if (status === 429) {
        importStatus.textContent = "Nothing was imported. Wait a moment, then try again.";
      } else {
        importStatus.textContent = `Could not reach ${label}. Try again in a minute. If this keeps happening, disconnect and connect again.`;
      }
    }
  });

  disconnect.addEventListener("click", async () => {
    if (busy) return;
    const version = ++generation; // A read that is still running is out of date now.
    busy = true;
    render();
    state.textContent = "Disconnecting…";
    try {
      const result = await request(path + "/disconnect", { method: "POST" });
      if (version !== generation) return;
      busy = false;
      current = { ...current, connected: false };
      render();
      changed?.(current);
      importStatus.textContent = words.kept;
      state.textContent = result.revoked
        ? `${label} disconnected. ${words.company} no longer gives FlowPilot access.`
        : `${label} disconnected. To be sure ${words.company} removed access, check ${words.checkAccess}.`;
      ended?.();
    } catch (status) {
      if (version !== generation) return;
      busy = false;
      if (expired(status)) return;
      render();
      state.textContent = `Could not disconnect ${label}. Try again.`;
    }
  });

  return {
    // While something runs, its own answer will show the connection as it is then.
    show() {
      if (!busy) load();
    },
    // The open workspace changed: importing may no longer be possible there.
    select() {
      importStatus.textContent = "";
      if (current) render();
    },
    clear() {
      generation += 1;
      busy = false;
      current = undefined;
      panel.hidden = true;
      state.textContent = disclosure.textContent = importStatus.textContent = "";
      changed?.(undefined);
    },
  };
}

function countOf(count, noun) {
  return `${count} ${noun}${count === 1 ? "" : "s"}`;
}

const GMAIL_WORDS = {
  company: "Google",
  checkAccess: "your Google Account's third-party connections",
  importing: "Importing labelled emails…",
  forbidden: "You can't add to this workspace's inbox.",
  kept: "Emails you already imported stay in your Private inbox.",
  added: result => result.imported,
  result(result) {
    if (!result.label_found) {
      return "No Gmail label named FlowPilot. Create it in Gmail, then add it to the emails you want here.";
    }
    const parts = [];
    if (result.imported) parts.push(`Imported ${countOf(result.imported, "email")} into your Private inbox.`);
    else if (!result.skipped && !result.stopped) parts.push("No new emails labelled FlowPilot.");
    if (result.skipped) parts.push(`${countOf(result.skipped, "email")} could not be imported.`);
    if (result.stopped === "busy") parts.push("Gmail asked FlowPilot to wait. Import again in a few minutes for the rest.");
    else if (result.stopped === "unavailable") parts.push("Gmail stopped answering. Import again later for the rest.");
    else if (result.imported && result.more) parts.push("There are more. Import again in a minute.");
    else if (result.stopped === "deadline") parts.push("Gmail was slow. Import again in a minute.");
    return parts.join(" ");
  },
};

// Saves approved replies only; there is nothing to import (0127).
const GMAIL_DRAFT_WORDS = {
  company: "Google",
  checkAccess: "your Google Account's third-party connections",
  kept: "Drafts already saved stay in Gmail. Replies you wrote stay in FlowPilot.",
};

const SLACK_WORDS = {
  company: "Slack",
  checkAccess: "the apps you allowed in Slack's settings",
  importing: "Importing marked messages…",
  forbidden: "You can't add to this workspace's inbox.",
  kept: "The messages you imported were deleted from FlowPilot. Tasks you made from them stay.",
  added: result => result.imported,
  result(result) {
    const parts = [];
    if (result.imported) parts.push(`Imported ${countOf(result.imported, "message")} into your Private inbox.`);
    else if (result.more && !result.stopped) parts.push("No new messages marked 📥 among your recent reactions. FlowPilot does not look at older ones.");
    else if (!result.stopped) parts.push("No new messages marked 📥. In Slack, react to a message with :inbox_tray:, then import again.");
    if (result.stopped === "busy") parts.push("Slack asked FlowPilot to wait. Import again in a few minutes for the rest.");
    else if (result.stopped === "unavailable") parts.push("Slack stopped answering. Import again later for the rest.");
    else if (result.stopped === "deadline") parts.push("Slack was slow. Import again in a minute.");
    else if (result.imported && result.more) parts.push("There may be more. Import again in a minute.");
    return parts.join(" ");
  },
};

const CALENDAR_WORDS = {
  company: "Google",
  checkAccess: "your Google Account's third-party connections",
  importing: "Importing the next 14 days…",
  forbidden: "You can't add events to this workspace.",
  kept: "Events you already imported stay in FlowPilot.",
  added: result => result.added,
  result(result) {
    const parts = [];
    if (result.added) parts.push(`Added ${countOf(result.added, "private event")}.`);
    if (result.updated) parts.push(`Updated ${countOf(result.updated, "event")}.`);
    if (result.canceled) parts.push(`Canceled ${countOf(result.canceled, "event")}.`);
    if (!parts.length && !result.stopped && !result.more) parts.push("No changes in the next 14 days.");
    if (result.kept) parts.push(`Did not change ${countOf(result.kept, "event")} that you edited or shared in FlowPilot.`);
    if (result.elsewhere) parts.push(`Left out ${countOf(result.elsewhere, "event")} you imported into another workspace.`);
    if (result.deleted) parts.push(`Left out ${countOf(result.deleted, "event")} you deleted from FlowPilot.`);
    if (result.skipped) parts.push(`Skipped ${result.skipped} ${result.skipped === 1 ? "entry" : "entries"} such as birthdays or focus time.`);
    if (result.stopped === "busy") parts.push("Google asked FlowPilot to wait. Import again in a few minutes for the rest.");
    else if (result.stopped === "unavailable") parts.push("Google Calendar stopped answering. Import again later for the rest.");
    else if (result.stopped === "deadline") parts.push("Google Calendar was slow. Import again in a minute.");
    else if (result.more) parts.push("There are more. Import again in a minute.");
    return parts.join(" ");
  },
};
