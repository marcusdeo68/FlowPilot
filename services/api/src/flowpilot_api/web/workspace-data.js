"use strict";

function createWorkspaceData({ request, expired, lockNavigation, workspaceRemoved, focusLost, focusRefresh }) {
  const quality = createWorkspaceQuality({ request, expired });
  const heading = document.querySelector("#data-heading");
  const status = document.querySelector("#data-status");
  const actions = document.querySelector("#data-actions");
  const download = document.querySelector("#download-data");
  const leaveSummary = document.querySelector("#leave-summary");
  const leave = document.querySelector("#leave-workspace");
  const confirmBox = document.querySelector("#leave-confirm");
  const confirmHeading = document.querySelector("#leave-confirm-heading");
  const details = document.querySelector("#leave-details");
  const confirmLeave = document.querySelector("#confirm-leave");
  const cancelLeave = document.querySelector("#cancel-leave");
  const feedback = document.querySelector("#data-feedback");
  const deleteSummary = document.querySelector("#delete-summary");
  const deleteArea = document.querySelector("#delete-area");
  const deleteName = document.querySelector("#delete-name");
  const deleteInput = document.querySelector("#delete-confirm-name");
  const deleteButton = document.querySelector("#delete-workspace");
  let workspace;
  let csrf;
  let summary;
  let canWrite = false;
  let saving = false;
  let generation = 0;

  function plural(count, word) {
    return `${count} ${word}${count === 1 ? "" : "s"}`;
  }

  function setSaving(value) {
    saving = value;
    download.disabled = leave.disabled = confirmLeave.disabled = cancelLeave.disabled = value;
    deleteInput.disabled = value;
    syncDelete();
    lockNavigation(value);
  }

  function syncDelete() {
    deleteButton.disabled = saving || !summary || deleteInput.value.trim() !== summary.name;
  }

  // Say what happened and, if the pressed button took focus with it, move to the next step.
  function recover(message, lost, moveFocus) {
    feedback.textContent = message;
    if (!lost) return;
    moveFocus();
    // Moving focus can scroll the message off a small screen.
    feedback.scrollIntoView({ block: "nearest" });
  }

  function closeConfirm() {
    confirmBox.hidden = true;
    leave.hidden = !(summary?.can_leave && canWrite);
  }

  function clear() {
    generation += 1;
    quality.clear();
    workspace = csrf = summary = undefined;
    actions.hidden = confirmBox.hidden = leave.hidden = deleteArea.hidden = true;
    status.textContent = feedback.textContent = leaveSummary.textContent = details.textContent = "";
    deleteSummary.textContent = deleteName.textContent = deleteInput.value = "";
    deleteButton.disabled = true;
    if (saving) setSaving(false);
  }

  function render() {
    const remove = summary.will_delete;
    const keep = summary.will_keep;
    actions.hidden = false;
    if (!summary.can_leave) {
      leaveSummary.textContent = "You are the only owner. Make another member an owner before you leave.";
    } else if (!canWrite) {
      leaveSummary.textContent = "A write-enabled session is required to leave.";
    } else {
      leaveSummary.textContent = "Leaving is permanent: you cannot rejoin this workspace. "
        + "Download your data first if you want a copy.";
    }
    details.textContent = `This deletes ${plural(remove.notes, "private note")}, `
      + `${plural(remove.private_work, "private item")}, and ${plural(remove.sources, "private source")}. `
      + `${plural(keep.shared_work, "shared item")} and ${plural(keep.shared_sources, "shared source")} `
      + "you added stay with the workspace.";
    deleteName.textContent = summary.name;
    deleteArea.hidden = !(summary.can_delete && canWrite);
    deleteSummary.textContent = summary.can_delete
      ? (canWrite ? "Deleting removes this workspace and everything in it for good. Download your data first."
        : "A write-enabled session is required to delete.")
      : "Only an owner can delete a workspace, and only when no one else is still a member.";
    syncDelete();
    closeConfirm();
  }

  async function load() {
    const version = ++generation;
    status.textContent = "Loading your data…";
    try {
      const loaded = await request(`workspaces/${encodeURIComponent(workspace)}/my-data`);
      if (version !== generation) return;
      summary = loaded;
      status.textContent = "";
      render();
    } catch (failure) {
      if (version !== generation || expired(failure)) return;
      status.textContent = "Could not load your data summary. Choose Your data again to retry.";
    }
  }

  download.addEventListener("click", async () => {
    if (!workspace || saving) return;
    const version = generation;
    setSaving(true);
    feedback.textContent = "Preparing your download…";
    try {
      const response = await fetch(`/api/v2/workspaces/${encodeURIComponent(workspace)}/export`, {
        credentials: "same-origin",
        cache: "no-store",
        headers: { "X-CSRF-Token": csrf },
      });
      if (!response.ok) throw response.status;
      const blob = await response.blob();
      if (version !== generation) return;
      const name = /filename="([^"]+)"/.exec(response.headers.get("Content-Disposition") || "");
      const link = document.createElement("a");
      link.href = URL.createObjectURL(blob);
      link.download = name ? name[1] : "flowpilot-export.json";
      document.body.append(link);
      link.click();
      link.remove();
      setTimeout(() => URL.revokeObjectURL(link.href), 60000);
      feedback.textContent = "Your data was downloaded.";
    } catch (failure) {
      if (version !== generation || expired(failure)) return;
      feedback.textContent = failure === 413
        ? "This workspace is too large to export here. Ask the workspace owner for help."
        : failure === 409 ? "The workspace changed while exporting. Try again."
          : "Could not download your data. Try again.";
    } finally {
      if (version === generation) setSaving(false);
    }
  });

  deleteInput.addEventListener("input", syncDelete);

  deleteButton.addEventListener("click", async () => {
    if (!summary?.can_delete || saving || deleteInput.value.trim() !== summary.name) return;
    const version = generation;
    const target = workspace;
    setSaving(true);
    feedback.textContent = "Deleting the workspace…";
    try {
      await request(
        `workspaces/${encodeURIComponent(target)}/delete`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            expected_version: summary.membership_version,
            confirm_name: deleteInput.value,
          }),
        },
      );
      if (version !== generation) return;
      setSaving(false);
      workspaceRemoved(target, "The workspace was deleted.");
    } catch (failure) {
      if (version !== generation || expired(failure)) return;
      // Check before the button is enabled again; focus moved elsewhere stays there (0147).
      const lost = focusLost();
      setSaving(false);
      if (failure === 409) {
        recover("The workspace or its members changed, or the name did not match. "
          + "Review the details and try again.", lost, () => heading.focus());
        void load();
      } else if (failure === 403) {
        workspaceRemoved(target, "You no longer have access to that workspace.");
      } else {
        recover("Could not confirm the deletion. Refresh workspaces to check.", lost, focusRefresh);
      }
    }
  });

  leave.addEventListener("click", () => {
    if (!summary?.can_leave || saving) return;
    leave.hidden = true;
    confirmBox.hidden = false;
    confirmHeading.focus();
  });

  cancelLeave.addEventListener("click", () => {
    closeConfirm();
    leave.focus();
  });

  confirmLeave.addEventListener("click", async () => {
    if (!summary?.can_leave || saving) return;
    const version = generation;
    const target = workspace;
    setSaving(true);
    feedback.textContent = "Leaving the workspace…";
    try {
      await request(
        `workspaces/${encodeURIComponent(target)}/leave`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ expected_version: summary.membership_version }),
        },
      );
      if (version !== generation) return;
      setSaving(false);
      workspaceRemoved(target, "You left the workspace. Your private notes and items there were deleted.");
    } catch (failure) {
      if (version !== generation || expired(failure)) return;
      // Check before the button is enabled again; focus moved elsewhere stays there (0147).
      const lost = focusLost();
      setSaving(false);
      if (failure === 409) {
        recover("Your membership changed. Review the updated details and try again.", lost, () => heading.focus());
        void load();
      } else if (failure === 403) {
        workspaceRemoved(target, "You no longer have access to that workspace.");
      } else {
        recover("Could not confirm whether you left. Refresh workspaces to check.", lost, focusRefresh);
      }
    }
  });

  return {
    clear,
    locked: () => saving,
    show(id, token, write) {
      clear();
      workspace = id;
      csrf = token;
      canWrite = write;
      void load();
      quality.show();
    },
  };
}
