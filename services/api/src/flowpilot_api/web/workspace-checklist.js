"use strict";

// Task checklists (0064a). Only the task creator adds, renames, and deletes
// steps; anyone who may change the task's status can check them. The server
// enforces both rules; this module only hides controls that would be refused.
// `locked()` is true while another work action (a status change, the task
// editor, or a sharing or event dialog) is pending, so the row may be replaced.
// `detached(message)` reports a checklist result whose row is no longer shown.
function createWorkspaceChecklist({
  request, expired, context, ownId, canWrite, locked, syncControls, deny, offerReload,
  focusLost, focusRetry, detached,
}) {
  // Unicode line and paragraph separators also break a step onto two lines.
  const separators = [String.fromCharCode(0x2028), String.fromCharCode(0x2029)];
  let generation = 0;
  // undefined, "pending" while a write is in flight, or "refresh" after a conflict.
  let state;
  const panels = new Set();

  function finished(item) {
    return item.data.status === "completed" || item.data.status === "canceled";
  }

  function progress(item) {
    return item.checklist_total ? "Checklist " + item.checklist_done + "/" + item.checklist_total : "Checklist";
  }

  function sync() {
    for (const panel of panels) {
      if (!panel.row.isConnected) {
        panels.delete(panel);
        continue;
      }
      panel.sync();
    }
  }

  function clear() {
    generation += 1;
    state = undefined;
    panels.clear();
  }

  function attach(row, item, onProgress, menu) {
    const editable = () => canWrite() && item.creator_id === ownId() && !finished(item);
    if (!item.checklist_total && !editable()) return;
    const actions = document.createElement("div");
    actions.className = "actions task-actions checklist-actions";
    const toggle = document.createElement("button");
    toggle.type = "button";
    toggle.textContent = progress(item);
    toggle.className = "btn-secondary";
    toggle.setAttribute("aria-expanded", "false");
    const panel = document.createElement("div");
    panel.className = "checklist";
    panel.id = "task-checklist-" + item.id;
    panel.hidden = true;
    toggle.setAttribute("aria-controls", panel.id);
    const feedback = document.createElement("p");
    feedback.setAttribute("role", "status");
    const list = document.createElement("ul");
    list.setAttribute("aria-label", "Checklist steps");
    panel.append(feedback, list);

    let addForm;
    let addInput;
    if (editable()) {
      addForm = document.createElement("form");
      addForm.className = "checklist-add";
      const label = document.createElement("label");
      addInput = document.createElement("input");
      addInput.id = "checklist-new-" + item.id;
      addInput.maxLength = 200;
      addInput.autocomplete = "off";
      label.htmlFor = addInput.id;
      label.textContent = "New step";
      const submit = document.createElement("button");
      submit.type = "submit";
      submit.textContent = "Add step";
      const controls = document.createElement("div");
      controls.className = "actions";
      controls.append(addInput, submit);
      addForm.append(label, controls);
      panel.append(addForm);
      addForm.addEventListener("submit", event => {
        event.preventDefault();
        const text = addInput.value.trim();
        if (!valid(text)) return;
        void write("", "POST", { text }, () => {
          addInput.value = "";
          addInput.focus();
        }, addInput);
      });
    }
    actions.append(toggle);
    menu.append(actions);
    row.append(panel);

    let steps = [];
    let loadVersion = 0;

    function onlyChecklistChanged(task) {
      const fields = record => JSON.stringify([
        record.data, record.visibility, record.priority ?? null, record.project_id ?? null,
        record.creator_id, record.owner_id, record.repeat ?? null,
      ]);
      return fields(task) === fields(item);
    }
    const entry = { row, sync: syncPanel };

    function valid(text) {
      if (text && text.length <= 200 && !/[\x00-\x1f\x7f-\x9f]/.test(text)
        && !separators.some(separator => text.includes(separator))) return true;
      feedback.textContent = "Enter 1–200 characters on one line.";
      return false;
    }

    function syncPanel() {
      const busy = Boolean(state) || locked();
      const checkable = canWrite() && !finished(item) && !busy;
      for (const box of list.querySelectorAll("input[type=checkbox]")) box.disabled = !checkable;
      for (const input of panel.querySelectorAll("input:not([type=checkbox])")) input.disabled = busy;
      if (addForm) addForm.hidden = !editable();
    }

    function stepId(step) {
      return "checklist-step-" + step.id;
    }

    function renderSteps() {
      list.replaceChildren(...steps.map(renderStep));
      syncPanel();
    }

    function renderStep(step, index) {
      const entry = document.createElement("li");
      entry.dataset.stepId = step.id;
      const line = document.createElement("div");
      line.className = "checklist-step";
      const box = document.createElement("input");
      box.type = "checkbox";
      box.id = stepId(step);
      box.checked = step.done;
      const label = document.createElement("label");
      label.htmlFor = box.id;
      label.textContent = step.text;
      line.append(box, label);
      entry.append(line);
      box.addEventListener("change", () => {
        const focusBox = () => document.getElementById(box.id)?.focus();
        void write("/" + encodeURIComponent(step.id) + "/check", "POST", { done: box.checked },
          focusBox, box, renderSteps);
      });
      if (editable()) {
        const controls = document.createElement("div");
        controls.className = "actions";
        const rename = document.createElement("button");
        rename.type = "button";
        rename.textContent = "Rename";
        rename.className = "btn-quiet";
        rename.setAttribute("aria-label", "Rename step " + (index + 1));
        rename.dataset.rename = step.id;
        const remove = document.createElement("button");
        remove.type = "button";
        remove.textContent = "Delete";
        remove.className = "btn-quiet btn-danger";
        remove.setAttribute("aria-label", "Delete step " + (index + 1));
        controls.append(rename, remove);
        entry.append(controls);
        rename.addEventListener("click", () => startRename(entry, step, index));
        remove.addEventListener("click", () => {
          void write("/" + encodeURIComponent(step.id) + "/delete", "POST", {}, () => {
            const next = list.querySelectorAll("input[type=checkbox]")[index];
            (next ?? addInput ?? toggle).focus();
          }, remove);
        });
      }
      return entry;
    }

    function startRename(entry, step, index) {
      if (state || locked()) return;
      const form = document.createElement("form");
      form.className = "checklist-rename";
      const label = document.createElement("label");
      const input = document.createElement("input");
      input.id = "checklist-rename-" + step.id;
      input.maxLength = 200;
      input.autocomplete = "off";
      input.value = step.text;
      label.htmlFor = input.id;
      label.textContent = "Step " + (index + 1) + " text";
      const save = document.createElement("button");
      save.type = "submit";
      save.textContent = "Save";
      const cancel = document.createElement("button");
      cancel.type = "button";
      cancel.textContent = "Cancel";
      cancel.className = "btn-quiet";
      const controls = document.createElement("div");
      controls.className = "actions";
      controls.append(input, save, cancel);
      form.append(label, controls);
      entry.replaceChildren(form);
      syncControls();
      input.focus();
      const restore = () => list.querySelector('[data-rename="' + step.id + '"]')?.focus();
      const back = () => {
        renderSteps();
        syncControls();
        restore();
      };
      cancel.addEventListener("click", back);
      input.addEventListener("keydown", event => {
        if (event.key === "Escape") {
          event.preventDefault();
          back();
        }
      });
      form.addEventListener("submit", event => {
        event.preventDefault();
        const text = input.value.trim();
        if (!valid(text)) return;
        void write("/" + encodeURIComponent(step.id), "PATCH", { text }, restore, input);
      });
    }

    // The row was replaced while this write was in flight, so its result cannot
    // be shown. Leave the pending state and ask for a refresh instead.
    function releaseDetached() {
      state = "refresh";
      detached("This task changed while its checklist was saving. Refresh the work list to see its current steps.");
      syncControls();
      focusRetry();
    }

    async function write(suffix, method, body, focus, correction, revert) {
      const path = context();
      if (!path || state || locked() || !canWrite() || !row.isConnected) {
        revert?.();
        return;
      }
      const active = ++generation;
      state = "pending";
      syncControls();
      sync();
      feedback.textContent = "Saving checklist…";
      try {
        const result = await request(
          path + "/work/" + encodeURIComponent(item.id) + "/checklist" + suffix,
          {
            method,
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ expected_version: item.version, ...body }),
          },
        );
        // A newer generation means clear() already released this write.
        if (active !== generation) return;
        if (!row.isConnected) {
          releaseDetached();
          return;
        }
        // Other row actions read item.version, so update the shared record in place.
        item.version = result.task.version;
        item.checklist_total = result.task.checklist_total;
        item.checklist_done = result.task.checklist_done;
        steps = result.steps;
        state = undefined;
        toggle.textContent = progress(item);
        onProgress?.();
        feedback.textContent = steps.length ? "" : "No steps yet.";
        renderSteps();
        syncControls();
        sync();
        focus();
      } catch (status) {
        if (active !== generation) return;
        state = undefined;
        if (expired(status)) return;
        if (!row.isConnected) {
          releaseDetached();
          return;
        }
        if (status === 403 || status === 404) {
          deny(status);
          return;
        }
        // A fast response may arrive while the disabled submitter still holds focus.
        const focusCorrection = status === 422 && focusLost();
        if (status === 422) {
          feedback.textContent = "Enter 1–200 characters on one line.";
          revert?.();
        } else {
          state = "refresh";
          feedback.textContent = status === 409
            ? "This checklist changed. Refresh the work list to see its current steps."
            : "Could not confirm the change. Refresh the work list before trying again.";
          offerReload();
          revert?.();
        }
        syncControls();
        sync();
        if (state === "refresh") focusRetry();
        else if (focusCorrection) {
          // Reverting a checkbox recreates it with its original ID.
          (correction.isConnected ? correction : document.getElementById(correction.id))?.focus();
        }
      }
    }

    toggle.addEventListener("click", async () => {
      const path = context();
      if (!path || !row.isConnected) return;
      const current = ++loadVersion;
      panel.hidden = !panel.hidden;
      toggle.setAttribute("aria-expanded", String(!panel.hidden));
      list.replaceChildren();
      feedback.textContent = "";
      if (panel.hidden) {
        panels.delete(entry);
        return;
      }
      panels.add(entry);
      feedback.textContent = "Loading checklist…";
      try {
        const result = await request(path + "/work/" + encodeURIComponent(item.id) + "/checklist");
        if (current !== loadVersion || !row.isConnected || panel.hidden) return;
        // A write that finished while this load was in flight already showed
        // newer steps; an older snapshot must not replace them.
        if (result.task.version < item.version) return;
        steps = result.steps;
        if (result.task.version !== item.version && !onlyChecklistChanged(result.task)) {
          // Other fields changed too; adopting the version would let the row's
          // buttons send stale details. Show the steps but ask for a refresh.
          feedback.textContent = "This task changed. Refresh the work list to see its current details.";
          offerReload();
          renderSteps();
          return;
        }
        // Keep the row's version and progress in step with the steps shown.
        item.version = result.task.version;
        item.checklist_total = result.task.checklist_total;
        item.checklist_done = result.task.checklist_done;
        toggle.textContent = progress(item);
        onProgress?.();
        feedback.textContent = steps.length ? "" : "No steps yet.";
        renderSteps();
      } catch (status) {
        if (current !== loadVersion || !row.isConnected || expired(status)) return;
        if (status === 403) deny(status);
        else feedback.textContent = status === 404 ? "This task is unavailable."
          : "Could not load the checklist. Close and reopen it to retry.";
      }
    });
  }

  return {
    attach,
    clear,
    progress,
    sync,
    pending: () => state === "pending",
    blocked: () => Boolean(state),
  };
}
