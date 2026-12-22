"use strict";

function createWorkspaceInvitations({ request, expired, lockNavigation, registered, refreshWorkspace }) {
  const profile = document.querySelector("#invitation-profile");
  const userId = document.querySelector("#invitation-user-id");
  const register = document.querySelector("#register-profile");
  const refresh = document.querySelector("#refresh-invitations");
  const incoming = document.querySelector("#incoming-invitations");
  const status = document.querySelector("#invitation-status");
  const feedback = document.querySelector("#invitation-feedback");
  const copy = document.querySelector("#copy-user-id");
  const copyStatus = document.querySelector("#copy-status");
  // Keep the pending notice visible while the invitations disclosure is closed.
  const notice = document.querySelector("#invitation-notice");
  const noticeText = document.querySelector("#invitation-notice-text");
  const goTo = document.querySelector("#go-to-invitations");
  const heading = document.querySelector("#invitations-heading");
  const invitationTools = document.querySelector("#invitation-tools");
  const invitationToggle = invitationTools.querySelector("summary");
  const desktop = matchMedia("(min-width: 40.01rem)");
  const pageLimit = 20;
  let copyVersion = 0;
  const labels = { owner: "Owner", member: "Member", observer: "Observer" };
  let canWrite = false;
  let saving = false;
  let generation = 0;

  function setSaving(value) {
    saving = value;
    register.disabled = refresh.disabled = incoming.inert = value;
    lockNavigation(value);
  }

  function revealInvitations() {
    document.querySelector("#workspace-menu").setAttribute("aria-expanded", "true");
    setRail(true); // In workspace.js. A closed rail would keep the panel hidden.
    invitationTools.open = true;
    heading.focus();
  }

  function showNotice(count) {
    if (!count && notice.contains(document.activeElement)) revealInvitations();
    notice.hidden = !count;
    const quantity = count === pageLimit ? "at least " + count : count;
    noticeText.textContent = count === 1 ? "You have a pending invitation to a shared workspace."
      : count ? `You have ${quantity} pending invitations to shared workspaces.` : "";
  }

  function clear() {
    showNotice(0);
    generation += 1;
    copyVersion += 1;
    copyStatus.textContent = "";
    canWrite = false;
    profile.hidden = register.hidden = refresh.hidden = incoming.hidden = true;
    userId.textContent = status.textContent = feedback.textContent = "";
    incoming.replaceChildren();
    setSaving(false);
  }

  function render(invitation) {
    const row = document.createElement("li");
    const name = document.createElement("strong");
    const details = document.createElement("span");
    name.textContent = invitation.workspace_name;
    details.textContent = `${labels[invitation.role]} · Expires ${new Date(invitation.expires_at).toLocaleString()}`;
    row.append(name, details);
    if (canWrite) {
      const actions = document.createElement("div");
      actions.className = "actions";
      for (const decision of ["accept", "decline"]) {
        const button = document.createElement("button");
        button.type = "button";
        button.textContent = decision === "accept" ? "Accept invitation" : "Decline invitation";
        if (decision !== "accept") button.className = "btn-secondary";
        button.addEventListener("click", () => void decide(invitation, decision));
        actions.append(button);
      }
      row.append(actions);
    }
    return row;
  }

  async function load() {
    if (profile.hidden || saving) return;
    const version = ++generation;
    refresh.disabled = true;
    incoming.hidden = true;
    incoming.replaceChildren();
    status.textContent = "Loading invitations…";
    try {
      const invitations = await request("invitations?limit=" + pageLimit);
      if (version !== generation) return;
      incoming.replaceChildren(...invitations.map(render));
      incoming.hidden = invitations.length === 0;
      showNotice(invitations.length);
      status.textContent = invitations.length === pageLimit ? `Showing up to ${pageLimit} pending invitations.`
        : invitations.length ? "" : "No pending invitations.";
    } catch (failure) {
      if (version !== generation || expired(failure)) return;
      showNotice(0);
      status.textContent = "Could not load invitations. Try refreshing.";
    } finally {
      if (version === generation) refresh.disabled = false;
    }
  }

  async function decide(invitation, decision) {
    if (!canWrite || saving || incoming.hidden) return;
    const version = ++generation;
    setSaving(true);
    feedback.textContent = "Submitting decision…";
    let result;
    try {
      result = await request("invitations/" + encodeURIComponent(invitation.id) + "/decision", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ decision, expected_version: invitation.version }),
      });
    } catch (failure) {
      if (version !== generation || expired(failure)) return;
      setSaving(false);
      refreshWorkspace(undefined, failure === 409 || failure === 404
        ? "This invitation changed or is no longer available."
        : "Could not confirm the decision. Check your invitations and workspaces.");
      return;
    }
    if (version !== generation) return;
    setSaving(false);
    if (decision === "accept") refreshWorkspace(result.workspace_id, "Invitation accepted.");
    else {
      feedback.textContent = "Invitation declined.";
      void load();
    }
  }

  register.addEventListener("click", async () => {
    if (!canWrite || saving || register.hidden) return;
    const version = ++generation;
    setSaving(true);
    feedback.textContent = "Registering profile…";
    try {
      const profile = await request("me", { method: "POST" });
      if (version !== generation) return;
      setSaving(false);
      registered(profile.id);
      feedback.textContent = "Profile registered.";
    } catch (failure) {
      if (version !== generation || expired(failure)) return;
      setSaving(false);
      feedback.textContent = "Could not register your profile. Try again.";
    }
  });

  copy.addEventListener("click", async () => {
    const id = userId.textContent;
    if (profile.hidden || !id) return;
    const version = ++copyVersion;
    try {
      if (!navigator.clipboard?.writeText) throw new Error("Clipboard unavailable");
      await navigator.clipboard.writeText(id);
      if (version !== copyVersion) return;
      copyStatus.textContent = "User ID copied. Send it to the workspace owner.";
    } catch {
      if (version !== copyVersion) return;
      getSelection()?.selectAllChildren(userId);
      copyStatus.textContent = "Copying was blocked. Your user ID is selected: press Ctrl+C "
        + "(Command+C on Mac) to copy it, then send it to the workspace owner.";
    }
  });

  refresh.addEventListener("click", () => void load());
  goTo.addEventListener("click", revealInvitations);
  invitationTools.addEventListener("keydown", event => {
    if (event.key !== "Escape" || !desktop.matches || !invitationTools.open) return;
    event.preventDefault();
    invitationTools.open = false;
    invitationToggle.focus();
  });
  invitationTools.addEventListener("focusout", event => {
    // Leave the sidebar footer reachable after tabbing out of the invitation details.
    // Refresh workspaces keeps them open: they stay on screen through a reload.
    if (desktop.matches && event.relatedTarget && !invitationTools.contains(event.relatedTarget)
      && event.relatedTarget.id !== "refresh-workspaces") {
      invitationTools.open = false;
    }
  });
  return {
    clear,
    show(id, write, unregistered = false) {
      canWrite = write;
      if (id) {
        userId.textContent = id;
        profile.hidden = refresh.hidden = false;
        register.hidden = true;
        void load();
      } else {
        showNotice(0);
        register.hidden = !unregistered || !canWrite;
        status.textContent = !unregistered ? "Refresh workspaces to check your profile."
          : canWrite ? "To join a shared workspace, register to get your user ID, then send it to the workspace owner."
            : "A write-enabled session is required to register.";
      }
    },
    showFeedback(message) { feedback.textContent = message; },
    reload() { void load(); },
  };
}
