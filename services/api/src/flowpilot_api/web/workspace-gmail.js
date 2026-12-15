"use strict";

// The read-only Gmail connection (0111) and import (0113). Hidden unless the
// server reports it as available. Connecting leaves FlowPilot for Google's
// consent page and comes back through a confirmation page; the address is shown
// with textContent only. An import runs only when the person clicks.
function createWorkspaceGmail({ request, expired, target, imported }) {
  const panel = document.querySelector("#gmail-panel");
  const disclosure = document.querySelector("#gmail-disclosure");
  const state = document.querySelector("#gmail-state");
  const connect = document.querySelector("#gmail-connect");
  const disconnect = document.querySelector("#gmail-disconnect");
  const importEmails = document.querySelector("#gmail-import");
  const importStatus = document.querySelector("#gmail-import-status");

  let generation = 0;
  let current;
  let busy = false;

  function render() {
    const connected = Boolean(current?.connected);
    disclosure.textContent = current?.disclosure ?? "";
    if (connected) {
      state.textContent = current.status === "expired"
        ? `Gmail access for ${current.account_email} expired. Connect again to continue.`
        : `Connected as ${current.account_email}.`;
    } else {
      state.textContent = "Not connected.";
    }
    connect.textContent = connected ? "Connect again" : "Connect Gmail";
    connect.hidden = connected && current.status !== "expired";
    disconnect.hidden = !connected;
    importEmails.hidden = !connected || current.status !== "active" || !target();
    connect.disabled = disconnect.disabled = importEmails.disabled = busy;
  }

  async function load() {
    const version = ++generation;
    try {
      const result = await request("connections/gmail");
      if (version !== generation) return;
      current = result;
      panel.hidden = false;
      render();
    } catch (status) {
      if (version !== generation || expired(status)) return;
      // 404 means the feature is off; any other failure keeps the panel hidden too.
      panel.hidden = true;
    }
  }

  connect.addEventListener("click", async () => {
    if (busy || !current) return;
    const version = generation;
    busy = true;
    render();
    state.textContent = "Opening Google…";
    try {
      const result = await request("connections/gmail/start", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ disclosure_version: current.disclosure_version }),
      });
      // Signed out or switched while waiting: do not leave for Google.
      if (version !== generation) return;
      window.location.assign(result.authorization_url);
    } catch (status) {
      if (version !== generation) return;
      busy = false;
      if (expired(status)) return;
      render();
      state.textContent = status === 409
        ? "The Gmail notice changed. Reload the page and read it again."
        : "Could not start connecting Gmail. Try again.";
    }
  });

  function importMessage(result) {
    if (!result.label_found) {
      return "No Gmail label named FlowPilot. Create it in Gmail, then add it to the emails you want here.";
    }
    const emails = count => `${count} ${count === 1 ? "email" : "emails"}`;
    const parts = [];
    if (result.imported) parts.push(`Imported ${emails(result.imported)} into your Private inbox.`);
    else if (!result.skipped && !result.stopped) parts.push("No new emails labelled FlowPilot.");
    if (result.skipped) parts.push(`${emails(result.skipped)} could not be imported.`);
    if (result.stopped === "busy") parts.push("Gmail asked FlowPilot to wait. Import again in a few minutes for the rest.");
    else if (result.stopped === "unavailable") parts.push("Gmail stopped answering. Import again later for the rest.");
    else if (result.imported && result.more) parts.push("There are more. Import again in a minute.");
    else if (result.stopped === "deadline") parts.push("Gmail was slow. Import again in a minute.");
    return parts.join(" ");
  }

  importEmails.addEventListener("click", async () => {
    const workspace = target();
    if (busy || !workspace) return;
    const version = generation;
    let problem;
    busy = true;
    render();
    importStatus.textContent = "Importing labelled emails…";
    try {
      const result = await request("connections/gmail/import", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ workspace_id: workspace }),
      }, detail => { problem = detail; });
      if (version !== generation) return;
      busy = false;
      render();
      const stayed = target() === workspace;
      importStatus.textContent = importMessage(result)
        + (result.imported && !stayed ? " They are in the workspace you had open." : "");
      if (result.imported && stayed) imported();
    } catch (status) {
      if (version !== generation) return;
      busy = false;
      if (expired(status)) return;
      render();
      if (status === 409 && typeof problem === "string") {
        importStatus.textContent = problem;
        load(); // The connection may have expired or gone.
      } else if (status === 403) {
        importStatus.textContent = "You can't add to this workspace's inbox.";
      } else if (status === 429) {
        importStatus.textContent = "Nothing was imported. Wait a moment, then try again.";
      } else {
        importStatus.textContent = "Could not reach Gmail. Try again in a minute.";
      }
    }
  });

  disconnect.addEventListener("click", async () => {
    if (busy) return;
    const version = generation;
    busy = true;
    render();
    state.textContent = "Disconnecting…";
    try {
      const result = await request("connections/gmail/disconnect", { method: "POST" });
      if (version !== generation) return;
      busy = false;
      current = { ...current, connected: false };
      render();
      importStatus.textContent = "Emails you already imported stay in your Private inbox.";
      state.textContent = result.revoked
        ? "Gmail disconnected. Google no longer gives FlowPilot access."
        : "Gmail disconnected. To be sure Google removed access, check your Google Account's third-party connections.";
    } catch (status) {
      if (version !== generation) return;
      busy = false;
      if (expired(status)) return;
      render();
      state.textContent = "Could not disconnect Gmail. Try again.";
    }
  });

  return {
    show() {
      load();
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
    },
  };
}
