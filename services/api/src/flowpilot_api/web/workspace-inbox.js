"use strict";

function createWorkspaceInbox({
  request,
  expired,
  writeLimitProblem,
  writeAdmitted,
  openWork,
  lockWorkNavigation,
  denyWrites,
  reloadDrafts,
}) {
  const addSource = document.querySelector("#add-source");
  const refresh = document.querySelector("#refresh-inbox");
  const sourceForm = document.querySelector("#source-form");
  const sourceFields = document.querySelector("#source-fields");
  const reference = document.querySelector("#source-reference");
  const summary = document.querySelector("#source-summary");
  const excerpt = document.querySelector("#source-excerpt");
  const closeSourceForm = document.querySelector("#close-source-form");
  const feedback = document.querySelector("#inbox-feedback");
  const listStatus = document.querySelector("#inbox-status");
  const list = document.querySelector("#source-items");
  const more = document.querySelector("#more-sources");
  const detail = document.querySelector("#source-detail");
  const detailHeading = document.querySelector("#source-detail-heading");
  const loading = document.querySelector("#source-loading");
  const preview = document.querySelector("#source-preview");
  const previewFields = {
    summary: document.querySelector("#preview-summary"),
    reference: document.querySelector("#preview-reference"),
    excerpt: document.querySelector("#preview-excerpt"),
  };
  const state = document.querySelector("#proposal-state");
  const proposalForm = document.querySelector("#proposal-form");
  const title = document.querySelector("#proposal-title");
  const dueDate = document.querySelector("#proposal-due-date");
  const actions = document.querySelector("#proposal-actions");
  const save = document.querySelector("#save-proposal");
  const accept = document.querySelector("#accept-proposal");
  const dismiss = document.querySelector("#dismiss-proposal");
  const hint = document.querySelector("#proposal-draft-hint");
  const suggest = document.querySelector("#suggest-task");
  const reloadSource = document.querySelector("#reload-source");
  const openSavedTask = document.querySelector("#open-saved-task");
  const returnToWork = document.querySelector("#return-to-work");
  const closeDetailButton = document.querySelector("#close-source-detail");
  const deleteSource = document.querySelector("#delete-source");
  const deleteHint = document.querySelector("#source-delete-hint");
  const proposalFeedback = document.querySelector("#proposal-feedback");
  // An imported email can have several suggestions (0114): its own, and up to five by AI.
  const emailAi = document.querySelector("#email-ai");
  const emailSuggest = document.querySelector("#email-ai-suggest");
  const emailHint = document.querySelector("#email-ai-hint");
  const emailStatus = document.querySelector("#email-ai-status");
  const emailSuggestions = document.querySelector("#email-suggestions");
  const statusLabels = {
    pending_review: "Pending review",
    accepted: "Accepted",
    dismissed: "Dismissed",
  };

  let context;
  let listRequest;
  let nextCursor;
  let opened;
  let saving = false;
  let sourceNeedsRefresh = false;
  // The open delete confirmation (0095): { group, selection }.
  let confirming;

  function setSaving(value) {
    saving = value;
    lockWorkNavigation(value);
  }

  // Suggest tasks from text (AI). It shares the inbox's navigation lock and
  // reloads the list when suggestions arrive.
  const ai = createWorkspaceAi({
    request,
    expired,
    writeLimitProblem,
    writeAdmitted,
    lock(value) {
      setSaving(value);
      syncControls();
    },
    reload: () => void loadInbox(),
    settingsChanged: () => syncControls(),
  });

  // The reply to an imported email (0127). It shares the same navigation lock.
  const reply = createWorkspaceReply({
    expired,
    writeLimitProblem,
    writeAdmitted,
    lock(value) {
      setSaving(value);
      syncControls();
    },
    forbidden() {
      showForbidden(context);
      refresh.focus();
    },
    reloadConnection: reloadDrafts,
  });

  // Every suggestion of the open source, whichever one is shown.
  function allSuggestions() {
    return opened?.suggestions ?? (opened?.proposal ? [opened.proposal] : []);
  }

  function syncEmail(dirty, stale) {
    const open = Boolean(opened?.suggestions && opened.loaded && !stale);
    const asked = allSuggestions().some(proposal => proposal.candidate > 0);
    const mode = open && !asked ? ai.emailState() : "off";
    emailAi.hidden = mode !== "ready";
    emailHint.hidden = mode !== "consent";
    emailSuggest.disabled = saving || dirty || Boolean(confirming);
    emailSuggestions.hidden = !open || opened.suggestions.length < 2;
    for (const button of emailSuggestions.querySelectorAll("button")) {
      // Switching would drop an unsaved title or a partly typed date.
      button.disabled = saving || dirty || Boolean(confirming);
    }
  }

  function write(active, path, method, payload) {
    return request(active.base + path, {
      method,
      headers: { "Content-Type": "application/json", "X-CSRF-Token": active.csrf },
      body: JSON.stringify(payload),
    });
  }

  function proposedFields() {
    return {
      title: title.value === opened.displayTitle ? opened.proposal.title : title.value.trim(),
      due_date: dueDate.value || null,
    };
  }

  function hasChanges() {
    if (!opened?.proposal) return false;
    const draft = proposedFields();
    return draft.title !== opened.proposal.title || draft.due_date !== opened.proposal.due_date;
  }

  function syncControls() {
    const stale = Boolean(opened?.needsReload);
    const canReview = Boolean(context?.canWrite && opened?.proposal?.state === "pending_review");
    const dirty = canReview && hasChanges();
    const invalidDate = canReview && dueDate.validity.badInput;
    sourceFields.disabled = saving || sourceNeedsRefresh;
    closeSourceForm.disabled = refresh.disabled = closeDetailButton.disabled = saving;
    addSource.disabled = saving || !sourceForm.hidden;
    more.disabled = saving || Boolean(listRequest);
    for (const button of list.querySelectorAll("button")) button.disabled = saving;
    actions.hidden = !canReview;
    title.readOnly = dueDate.readOnly = saving || stale || !canReview;
    save.disabled = saving || stale || invalidDate || !dirty;
    accept.disabled = dismiss.disabled = saving || stale || invalidDate || dirty;
    reloadSource.disabled = openSavedTask.disabled = returnToWork.disabled = saving;
    suggest.disabled = saving || dirty || invalidDate;
    // Only a loaded source that no task uses can be deleted; the server re-checks (0095).
    const inUse = allSuggestions().some(proposal => proposal.state === "accepted" && proposal.work_id);
    const loaded = Boolean(context?.canWrite && opened?.loaded && !stale);
    deleteSource.hidden = !loaded || inUse || Boolean(confirming);
    deleteHint.hidden = !loaded || !inUse;
    deleteSource.disabled = saving;
    syncEmail(dirty || invalidDate, stale);
    reply.sync(saving || Boolean(confirming));
    if (confirming) {
      // An open confirmation waits for an answer before anything else changes.
      for (const button of list.querySelectorAll("button")) button.disabled = true;
      more.disabled = refresh.disabled = addSource.disabled = closeDetailButton.disabled = true;
      save.disabled = accept.disabled = dismiss.disabled = true;
      suggest.disabled = reloadSource.disabled = openSavedTask.disabled = returnToWork.disabled = true;
      title.readOnly = dueDate.readOnly = true;
      for (const button of confirming.group.querySelectorAll("button")) button.disabled = saving;
    }
    if (stale) hint.textContent = "";
    else if (invalidDate) hint.textContent = "Enter a complete due date.";
    else hint.textContent = dirty ? "Save your changes before reviewing this suggestion." : "";
  }

  function closeConfirm(restoreFocus) {
    if (!confirming) return;
    const hadFocus = confirming.group.contains(document.activeElement);
    confirming.group.remove();
    confirming = undefined;
    syncControls();
    if (restoreFocus && !deleteSource.hidden) deleteSource.focus();
    // A reload (for example AI suggestions arriving) closed it: keep focus on the page.
    else if (hadFocus) refresh.focus();
  }

  function confirmDelete() {
    const selection = opened;
    if (!context?.canWrite || !selection?.loaded || selection.needsReload || saving || confirming) return;
    const group = document.createElement("div");
    group.className = "actions";
    group.setAttribute("role", "group");
    const prompt = document.createElement("p");
    prompt.id = "source-delete-prompt";
    let text = "Delete this source permanently? This cannot be undone.";
    const suggestions = allSuggestions().length;
    if (suggestions) text += ` Its task suggestion${suggestions === 1 ? " is" : "s are"} deleted too.`;
    if (previewFields.reference.textContent.startsWith("ai-suggestion:")) {
      text += " Other suggestions from the same text keep their own copy.";
    }
    if (previewFields.reference.textContent.startsWith("gmail:")) {
      text += " The email stays in Gmail, and FlowPilot will not import it again for a year after it was first imported.";
      text += reply.deleteWarning();
    } else if (previewFields.reference.textContent.startsWith("slack:")) {
      text += " The message stays in Slack, and FlowPilot will not import it again while Slack is connected.";
    }
    prompt.textContent = text;
    group.setAttribute("aria-labelledby", prompt.id);
    const confirm = document.createElement("button");
    confirm.type = "button";
    confirm.textContent = "Delete source";
    confirm.className = "btn-danger-solid";
    confirm.setAttribute("aria-describedby", prompt.id);
    confirm.addEventListener("click", () => void removeSource(selection, confirm));
    const keep = document.createElement("button");
    keep.type = "button";
    keep.textContent = "Keep source";
    keep.className = "btn-secondary";
    keep.addEventListener("click", () => closeConfirm(true));
    group.addEventListener("keydown", event => {
      if (event.key === "Escape" && !saving) closeConfirm(true);
    });
    group.append(prompt, confirm, keep);
    deleteSource.closest(".actions").after(group);
    confirming = { group, selection };
    syncControls();
    keep.focus();
  }

  async function removeSource(selection, confirm) {
    const active = context;
    if (!active?.canWrite || opened !== selection || confirming?.selection !== selection || saving) return;
    setSaving(true);
    syncControls();
    proposalFeedback.textContent = "Deleting source…";
    let focusAfter;
    try {
      await request(active.base + "/sources/" + encodeURIComponent(selection.source.entry.id) + "/delete", {
        method: "POST",
        headers: { "X-CSRF-Token": active.csrf },
      });
      if (context !== active || opened !== selection) return;
      closeConfirm(false);
      setSaving(false);
      reply.discard(active, selection.source.entry.id);
      void loadInbox(false, "Source deleted.");
      focusAfter = refresh;
    } catch (status) {
      if (context !== active || opened !== selection || expired(status)) return;
      if (status === 403) {
        // showForbidden replaces the context, so the finally block below skips; focus here.
        showForbidden(active);
        refresh.focus();
      } else if (status === 404) {
        forgetSource(selection.source, true);
        focusAfter = refresh;
      } else if (status === 429) {
        // Nothing changed; keep the confirmation open to try again.
        proposalFeedback.textContent = "Not deleted yet. Wait a moment, then try again.";
        focusAfter = confirm;
      } else {
        closeConfirm(false);
        selection.needsReload = true;
        reloadSource.hidden = false;
        proposalFeedback.textContent = status === 409
          ? "This source is now task evidence or its suggestion changed. Reload the source details."
          : "Could not confirm the deletion. Reload the source details to check.";
        focusAfter = reloadSource;
      }
    } finally {
      if (context === active) {
        setSaving(false);
        syncControls();
        focusAfter?.focus();
      }
    }
  }

  function closeDetail() {
    closeConfirm(false);
    reply.close();
    opened?.source.button?.removeAttribute("aria-current");
    opened = undefined;
    detail.hidden = preview.hidden = proposalForm.hidden = true;
    suggest.hidden = reloadSource.hidden = openSavedTask.hidden = returnToWork.hidden = true;
    loading.textContent = state.textContent = proposalFeedback.textContent = emailStatus.textContent = "";
    emailSuggestions.replaceChildren();
    for (const field of Object.values(previewFields)) field.textContent = "";
    proposalForm.reset();
    syncControls();
  }

  function clear() {
    context = listRequest = nextCursor = undefined;
    ai.clear();
    reply.clear();
    setSaving(false);
    sourceNeedsRefresh = false;
    sourceForm.reset();
    sourceForm.hidden = addSource.hidden = more.hidden = true;
    feedback.textContent = listStatus.textContent = "";
    list.replaceChildren();
    closeDetail();
  }

  function showForbidden(active) {
    clear();
    // The workspace list must supply a fresh role before showing write controls again.
    denyWrites();
    context = { ...active, canWrite: false };
    listStatus.textContent = "Inbox access changed. Refresh the inbox to browse or refresh workspaces before writing.";
  }

  // `gone` means the source itself was not found, not only its suggestion.
  function forgetSource(source, gone = false) {
    const lost = gone && reply.discard(context, source.entry.id);
    source.button?.closest("li")?.remove();
    closeDetail();
    listStatus.textContent = "This source or suggestion is unavailable. Refresh the inbox."
      + (lost ? " Unsaved reply text was cleared." : "");
  }

  function renderSource(entry, selected) {
    const row = document.createElement("li");
    const button = document.createElement("button");
    const badge = document.createElement("span");
    const source = selected?.entry.id === entry.id ? selected : { entry };
    Object.assign(source, { button, badge });
    button.type = "button";
    button.className = "strip-title";
    button.dir = "auto";
    button.textContent = entry.summary;
    button.setAttribute("aria-controls", "source-detail");
    if (opened?.source === source) button.setAttribute("aria-current", "true");
    const date = document.createElement("time");
    date.dateTime = entry.created_at;
    date.textContent = new Date(entry.created_at).toLocaleDateString();
    badge.textContent = statusLabels[source.entry.review?.state ?? entry.review?.state] ?? "No suggestion";
    badge.className = "chip";
    badge.dataset.state = source.entry.review?.state ?? entry.review?.state ?? "none";
    button.addEventListener("click", () => openSource(source));
    row.append(stripHolder("mail"), button, badge, date);
    return row;
  }

  async function loadInbox(append = false, savedMessage = "", target) {
    const active = context;
    if (!active || saving || (append && (!nextCursor || listRequest))) return;
    const token = {};
    listRequest = token;
    const query = new URLSearchParams({ limit: "20" });
    if (append) query.set("after", nextCursor);
    else {
      closeDetail();
      nextCursor = undefined;
      list.replaceChildren();
      addSource.hidden = more.hidden = true;
      if (savedMessage) feedback.textContent = savedMessage;
    }
    listStatus.textContent = "Loading sources…";
    syncControls();
    try {
      const page = await request(active.base + "/sources?" + query);
      if (context !== active || listRequest !== token) return;
      list.append(...page.items.map(entry => renderSource(entry, target ?? opened?.source)));
      nextCursor = page.next_after;
      addSource.hidden = !active.canWrite;
      more.hidden = !nextCursor;
      listStatus.textContent = list.childElementCount ? "" : "No sources yet.";
      if (!append && sourceNeedsRefresh) {
        sourceNeedsRefresh = false;
        feedback.textContent = "Inbox refreshed. Check for this source before saving again.";
      }
    } catch (status) {
      if (context !== active || listRequest !== token || expired(status)) return;
      if (status === 403) {
        showForbidden(active);
      } else if (append && status === 404) {
        more.hidden = true;
        nextCursor = undefined;
        listStatus.textContent = "Refresh the inbox to continue browsing sources.";
      } else {
        listStatus.textContent = "Could not load sources. Refresh the inbox to try again.";
      }
    } finally {
      if (context === active && listRequest === token) {
        listRequest = undefined;
        syncControls();
        if (target) void openSource(target);
      }
    }
  }

  function renderProposal(selection, proposal) {
    selection.proposal = proposal;
    selection.needsReload = false;
    selection.loaded = true;
    reloadSource.hidden = true;
    proposalForm.hidden = !proposal;
    suggest.hidden = !context.canWrite || (selection.suggestions
      ? selection.suggestions.some(item => item.candidate === 0)
      : Boolean(proposal));
    returnToWork.hidden = proposal?.state !== "accepted";
    openSavedTask.hidden = returnToWork.hidden || !proposal.work_id;
    // An accepted suggestion keeps its decision after its task is deleted (0092).
    state.textContent = proposal?.state === "accepted" && !proposal.work_id
      ? "Accepted. Its task was deleted."
      : statusLabels[proposal?.state] ?? "No suggestion yet.";
    if (proposal) {
      // As in the list, an email's badge shows a suggestion that still needs a review.
      const listed = selection.suggestions?.find(item => item.state === "pending_review") ?? proposal;
      selection.source.entry.review = { id: listed.id, state: listed.state };
      if (selection.source.badge) {
        selection.source.badge.textContent = listed === proposal
          ? state.textContent
          : statusLabels[listed.state];
        selection.source.badge.dataset.state = listed.state;
      }
      title.value = proposal.title;
      selection.displayTitle = title.value;
      dueDate.value = proposal.due_date ?? "";
    }
    syncControls();
  }

  function renderSuggestions(selection, shown) {
    const focused = emailSuggestions.contains(document.activeElement);
    emailSuggestions.replaceChildren(...selection.suggestions.map(proposal => {
      const button = document.createElement("button");
      button.type = "button";
      button.dir = "auto";
      button.textContent = `${proposal.title} (${statusLabels[proposal.state]})`;
      button.setAttribute("aria-pressed", String(proposal === shown));
      button.addEventListener("click", () => {
        if (opened !== selection || selection.needsReload || saving) return;
        if (hasChanges() || dueDate.validity.badInput) {
          syncControls();
          return;
        }
        proposalFeedback.textContent = "";
        renderEmail(selection, proposal);
      });
      return button;
    }));
    renderProposal(selection, shown);
    if (focused) emailSuggestions.querySelector('[aria-pressed="true"]')?.focus();
  }

  function renderEmail(selection, proposal) {
    const known = selection.suggestions.findIndex(item => item.id === proposal?.id);
    if (known >= 0) selection.suggestions[known] = proposal;
    else if (proposal) {
      selection.suggestions.push(proposal);
      selection.suggestions.sort((a, b) => a.candidate - b.candidate);
    }
    renderSuggestions(selection, proposal);
  }

  function suggestionPath(source) {
    return "/sources/" + encodeURIComponent(source.entry.id) + "/task-proposals";
  }

  async function suggestFromEmail() {
    const active = context;
    const selection = opened;
    if (!active?.canWrite || emailAi.hidden || emailSuggest.disabled) return;
    if (hasChanges() || dueDate.validity.badInput) {
      syncControls();
      return;
    }
    proposalFeedback.textContent = "";
    const answer = await ai.suggestEmail(selection.source.entry.id, () => {
      emailStatus.textContent = "Sending this email to Anthropic for suggestions…";
    });
    if (!answer || context !== active || opened !== selection) return;
    let message = answer.problem;
    if (answer.lost) {
      message = "Could not confirm the request. Choose Suggest tasks with AI again to check it "
        + "without sending the email twice.";
    } else if (answer.running) {
      message = "Still working on this email. Choose Suggest tasks with AI again in a moment to "
        + "check it without sending it twice.";
    } else if (answer.missing) {
      message = "This email is no longer available for AI suggestions. Refresh the inbox.";
    } else if (answer.conflict && ai.emailState() === "consent") {
      message = "Turn on AI suggestions first.";
    } else if (answer.result && !answer.result.proposed) {
      message = answer.result.abstained
        ? "No tasks found for you in this email."
        : "No new tasks found. Suggestions that repeat your open tasks or that the email does not support were skipped.";
    } else if (answer.result || answer.conflict) {
      setSaving(true);
      syncControls();
      try {
        const found = await request(active.base + suggestionPath(selection.source));
        if (context !== active || opened !== selection) return;
        const first = found.find(item => item.candidate > 0 && item.state === "pending_review")
          ?? found.find(item => item.candidate > 0);
        if (first) {
          selection.suggestions = found;
          setSaving(false);
          renderSuggestions(selection, first);
          const count = found.filter(item => item.candidate > 0).length;
          message = answer.result
            ? `${count} suggestion${count === 1 ? "" : "s"} added. Review each before it becomes a task.`
            : "This email already has AI suggestions. They are shown here.";
        } else {
          message = ai.emailState() === "ready"
            ? "That request was already handled and added nothing. You can ask again."
            : "Could not check the AI setting. Reload the page and try again.";
        }
      } catch (status) {
        if (context !== active || opened !== selection || expired(status)) return;
        selection.needsReload = true;
        reloadSource.hidden = false;
        message = "Could not load the suggestions. Reload the source details.";
      } finally {
        if (context === active) {
          setSaving(false);
          syncControls();
        }
      }
    }
    emailStatus.textContent = message;
    // The button is gone once suggestions arrive, so move on to them.
    if (!emailAi.hidden) emailSuggest.focus();
    else if (!emailSuggestions.hidden) emailSuggestions.querySelector('[aria-pressed="true"]')?.focus();
    else if (!reloadSource.hidden) reloadSource.focus();
    else if (!proposalForm.hidden) title.focus();
  }

  async function openSource(source) {
    const active = context;
    if (!active || saving || (source.button && !source.button.isConnected)) return;
    closeDetail();
    const selection = { source };
    opened = selection;
    let found = false;
    source.button?.setAttribute("aria-current", "true");
    detail.hidden = false;
    detailHeading.focus();
    loading.textContent = "Loading source details…";
    try {
      const sourcePath = "/sources/" + encodeURIComponent(source.entry.id);
      const data = await request(active.base + sourcePath);
      if (context !== active || opened !== selection) return;
      found = true;
      const review = source.entry.review;
      let proposal;
      if (data.reference.startsWith("gmail:")) {
        selection.suggestions = await request(active.base + suggestionPath(source));
        const pending = selection.suggestions.filter(item => item.state === "pending_review");
        const shown = pending.length ? pending : selection.suggestions;
        proposal = shown.find(item => item.id === review?.id) ?? shown[0];
      } else if (review) {
        proposal = await request(active.base + "/proposals/" + encodeURIComponent(review.id));
      }
      if (context !== active || opened !== selection) return;
      for (const [field, element] of Object.entries(previewFields)) element.textContent = data[field];
      preview.hidden = false;
      loading.textContent = "";
      if (selection.suggestions) renderSuggestions(selection, proposal);
      else renderProposal(selection, proposal);
      if (data.reference.startsWith("gmail:")) reply.open(active, source.entry.id);
    } catch (status) {
      if (context !== active || opened !== selection || expired(status)) return;
      if (status === 403) showForbidden(active);
      else if (status === 404) forgetSource(source, !found);
      else {
        loading.textContent = "Could not load source details.";
        reloadSource.hidden = false;
      }
    }
  }

  async function changeProposal(operation) {
    const active = context;
    const selection = opened;
    if (!active?.canWrite || !selection || selection.needsReload || saving) return;
    const current = selection.proposal;
    let path, method, payload;
    if (operation === "suggest") {
      if (suggest.hidden) return;
      if (hasChanges() || dueDate.validity.badInput) {
        syncControls();
        return;
      }
      path = "/sources/" + encodeURIComponent(selection.source.entry.id) + "/task-proposal";
      method = "PUT";
    } else {
      if (current?.state !== "pending_review" || dueDate.validity.badInput) return;
      const correcting = operation === "correct";
      if (hasChanges() !== correcting) return;
      path = "/proposals/" + encodeURIComponent(current.id) + (correcting ? "" : "/review");
      method = correcting ? "PATCH" : "POST";
      payload = { expected_version: current.version };
      if (correcting) {
        const draft = proposedFields();
        if (!draft.title) {
          proposalFeedback.textContent = "Enter a task title.";
          return;
        }
        Object.assign(payload, draft);
      } else {
        if (operation === "dismiss" && !window.confirm("Dismiss this suggestion?")) return;
        payload.decision = operation;
      }
    }
    setSaving(true);
    syncControls();
    proposalFeedback.textContent = "Saving suggestion…";
    try {
      const proposal = await write(active, path, method, payload);
      if (context !== active || opened !== selection) return;
      if (selection.suggestions) renderEmail(selection, proposal);
      else renderProposal(selection, proposal);
      proposalFeedback.textContent = {
        suggest: "Suggestion loaded.",
        correct: "Suggestion changes saved.",
        accept: "Private task created.",
        dismiss: "Suggestion dismissed.",
      }[operation];
    } catch (status) {
      if (context !== active || opened !== selection || expired(status)) return;
      if (status === 403) showForbidden(active);
      else if (status === 404) forgetSource(selection.source);
      else if (status === 422) {
        proposalFeedback.textContent = "Check the suggestion title and due date.";
      } else if (operation === "suggest") {
        proposalFeedback.textContent = "Could not confirm the suggestion. Use Suggest task to check again.";
      } else {
        selection.needsReload = true;
        reloadSource.hidden = false;
        proposalFeedback.textContent = status === 409
          ? "The suggestion changed. Reload its details before reviewing it again."
          : "Could not confirm the decision. Reload the source details to check its saved state.";
      }
    } finally {
      if (context === active) {
        setSaving(false);
        syncControls();
      }
    }
  }

  addSource.addEventListener("click", () => {
    sourceForm.hidden = false;
    syncControls();
    reference.focus();
  });
  closeSourceForm.addEventListener("click", () => {
    sourceForm.hidden = true;
    if (!sourceNeedsRefresh) sourceForm.reset();
    syncControls();
    addSource.focus();
  });
  sourceForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    const active = context;
    if (!active?.canWrite || sourceForm.hidden || saving || sourceNeedsRefresh) return;
    const payload = {
      reference: reference.value.trim(),
      summary: summary.value.trim(),
      excerpt: excerpt.value.trim(),
    };
    if (Object.values(payload).some(value => !value)) {
      feedback.textContent = "Enter a reference, summary, and excerpt.";
      return;
    }
    setSaving(true);
    syncControls();
    feedback.textContent = "Saving source…";
    try {
      await write(active, "/sources", "POST", payload);
      if (context !== active) return;
      setSaving(false);
      sourceForm.reset();
      sourceForm.hidden = true;
      void loadInbox(false, "Source saved.");
    } catch (status) {
      if (context !== active || expired(status)) return;
      if (status === 403 || status === 404) showForbidden(active);
      else if (status === 422) feedback.textContent = "Check the reference, summary, and excerpt.";
      else {
        sourceNeedsRefresh = true;
        feedback.textContent = status === 409
          ? "That reference may already be in use. Refresh the inbox to check."
          : "Could not confirm the source was saved. Refresh the inbox to check before trying again.";
      }
    } finally {
      if (context === active) {
        setSaving(false);
        syncControls();
      }
    }
  });

  proposalForm.addEventListener("input", syncControls);
  // A segmented date can change its validation state without changing its value.
  dueDate.addEventListener("keyup", syncControls);
  dueDate.addEventListener("blur", syncControls);
  proposalForm.addEventListener("submit", event => {
    event.preventDefault();
    void changeProposal("correct");
  });
  accept.addEventListener("click", () => changeProposal("accept"));
  dismiss.addEventListener("click", () => changeProposal("dismiss"));
  suggest.addEventListener("click", () => changeProposal("suggest"));
  emailSuggest.addEventListener("click", () => void suggestFromEmail());
  reloadSource.addEventListener("click", () => opened && openSource(opened.source));
  deleteSource.addEventListener("click", confirmDelete);
  closeDetailButton.addEventListener("click", () => {
    const button = opened?.source.button;
    closeDetail();
    (button ?? refresh).focus();
  });
  refresh.addEventListener("click", () => loadInbox());
  more.addEventListener("click", () => loadInbox(true));
  openSavedTask.addEventListener("click", () => {
    if (opened?.proposal?.state === "accepted" && opened.proposal.work_id) openWork(opened.proposal.work_id);
  });
  returnToWork.addEventListener("click", () => openWork());

  return {
    clear,
    signedOut() {
      clear();
      ai.forget();
      reply.forget();
    },
    draftsChanged: reply.connection,
    // Reply text that is not saved, here or in an email that was closed.
    unsaved: reply.unsaved,
    // New emails arrived. Reloading closes the open source, so never drop a draft.
    reload() {
      const draft = hasChanges() || dueDate.validity.badInput || reply.dirty();
      if (saving || confirming || draft) feedback.textContent = "Refresh the inbox to see what changed.";
      else void loadInbox();
    },
    show(workspaceId, csrf, canWrite, review) {
      context = { base: "workspaces/" + encodeURIComponent(workspaceId), csrf, canWrite };
      ai.show(context);
      reply.show(context);
      const target = review && { entry: { id: review.source_id, review: { id: review.id } } };
      void loadInbox(false, "", target);
    },
  };
}
