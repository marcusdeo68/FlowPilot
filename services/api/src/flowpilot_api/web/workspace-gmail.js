"use strict";

// The read-only Gmail connection (0111). Hidden unless the server reports it as
// available. Connecting leaves FlowPilot for Google's consent page and comes
// back through a confirmation page; the address is shown with textContent only.
function createWorkspaceGmail({ request, expired }) {
  const panel = document.querySelector("#gmail-panel");
  const disclosure = document.querySelector("#gmail-disclosure");
  const state = document.querySelector("#gmail-state");
  const connect = document.querySelector("#gmail-connect");
  const disconnect = document.querySelector("#gmail-disconnect");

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
    connect.disabled = disconnect.disabled = busy;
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
    clear() {
      generation += 1;
      busy = false;
      current = undefined;
      panel.hidden = true;
      state.textContent = disclosure.textContent = "";
    },
  };
}
