"use strict";

// A reply to one imported Gmail email (0121a, 0121b): prepare it, write it or let the AI
// write the first text, approve exactly what is shown, and save it as a draft in Gmail.
// Nothing here sends email. Hidden unless the server reports Gmail drafts as available.
//
// Two rules keep it honest. Approve and Save send the version and hash of the reply on
// screen, and are off while the text differs from it. After any answer that leaves the
// outcome open, the reply is read again, and typed text is never replaced by that.
//
// One gesture takes one step. A step ends with the keyboard on the state text, never on the
// next button, and the buttons then rest for a second: a double-click or a held key must
// not approve and save, or agree to the AI notice and send the email.
function createWorkspaceReply({
  expired, writeLimitProblem, writeAdmitted, forbidden, lock, reloadConnection,
}) {
  const find = name => document.querySelector("#reply-" + name);
  const panel = find("panel");
  const heading = find("heading");
  const connectHint = find("connect-hint");
  const fields = find("fields");
  const account = find("account");
  const to = find("to");
  const toWarning = find("to-warning");
  const subject = find("subject");
  const stateText = find("state");
  const form = find("form");
  const body = find("body");
  const count = find("count");
  const saveText = find("save-text");
  const other = find("other");
  const otherText = find("other-text");
  const useSaved = find("use-saved");
  const prepare = find("prepare");
  const approve = find("approve");
  const save = find("save");
  const check = find("check");
  const reloadReply = find("reload");
  const remove = find("delete");
  const status = find("status");
  const aiPart = find("ai");
  const aiDisclosure = find("ai-disclosure");
  const aiOn = find("ai-on");
  const aiOff = find("ai-off");
  const aiWrite = find("ai-write");
  // The AI setting belongs to the person, so it can be turned off without a reply.
  const aiSwitch = document.querySelector("#ai-replies-panel");
  const aiSwitchState = document.querySelector("#ai-replies-state");
  const aiSwitchStatus = document.querySelector("#ai-replies-status");

  const EDITABLE = ["editing", "approved", "failed"];
  const REST_MS = 1000;
  let generation = 0;
  let workspace; // { csrf } of the workspace on screen, for the AI setting.
  let aiReads = 0;
  let resting; // Set while the buttons rest after a step.
  let restedAt = 0; // When they last came back, on the clock of the events.
  let held; // The key that started a step and is still down.
  let pointer; // "mouse", "touch" or "pen": what pressed last.
  // Where the last step was pressed, until the mouse moves: { x, y, section, mouse,
  // scrolled }. That press was meant for what was there then, not for what is there now.
  let aim;
  let drafts; // The Gmail drafts connection, or undefined while the feature is off.
  let selected; // { base, csrf, canWrite, path, key } of the open email.
  let loaded = false;
  let view; // The reply as the server last reported it; undefined when there is none.
  let displayed = ""; // The saved text that `view` stands for.
  let changedElsewhere = false;
  let reapprove = false;
  let busy = false;
  let locked = false;
  let waiting; // Timer until Gmail may be checked.
  let confirming;
  let aiSettings;
  // Unsaved text of emails that were closed, until it is saved or the person signs out.
  const kept = new Map();
  // Requests whose answer was lost. Trying again with the same ID cannot act twice.
  const unconfirmed = new Map();
  const steps = new Set();

  const editable = () => EDITABLE.includes(view?.state);
  const dirty = () => loaded && body.value !== displayed;
  const unsaved = () => dirty() || kept.size > 0;
  const replyPath = (active, sourceId) => `${active.base}/sources/${encodeURIComponent(sourceId)}/reply`;
  const saveKey = () => `save ${selected.key} ${view.version} ${view.payload_sha256}`;

  function stateMessage() {
    if (!loaded) return "";
    if (!view) return "";
    if (dirty() && editable()) {
      return view.state === "approved"
        ? "You changed the text. Save it, then approve it again."
        : "Save the text before approving.";
    }
    switch (view.state) {
      case "editing":
        if (!view.body.trim()) return "Write your reply.";
        return (view.body_origin === "ai" ? "The AI wrote this text. " : "")
          + "Check the recipient, subject and text, then approve.";
      case "approved": {
        const until = new Date(view.approval_expires_at)
          .toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
        return reapprove ? "Approve this reply again before saving it."
          : `Approved until ${until}. Nothing is in Gmail yet.`;
      }
      case "saving":
        return "Still saving to Gmail.";
      case "uncertain":
        return "The draft may or may not be in Gmail. "
          + (waiting ? `You can check in ${waitText(view.retry_after)}.` : "Check Gmail to find out.");
      case "failed":
        return "This attempt did not save a draft. Approve the reply again to retry. If it keeps "
          + "failing, look in Gmail, then delete this reply and write it again.";
      default:
        return "Saved in your Gmail drafts. Nothing was sent."
          + (view.threaded === false ? " Gmail may show the draft outside the conversation." : "");
    }
  }

  // What most people do next is the section's one filled button. This is only how it looks.
  function nextStep(changed, active) {
    if (confirming) return undefined; // The question has its own.
    if (!loaded || view?.state === "saving") return reloadReply;
    if (!view) return active ? prepare : undefined;
    if (view.state === "uncertain") return check;
    // Nothing is left to do, or there are two texts and only the person can choose.
    if (!editable() || !other.hidden) return undefined;
    if (changed || !view.body.trim()) return saveText;
    if (view.state !== "approved" || reapprove) return approve;
    return active ? save : undefined;
  }

  function render() {
    const shown = Boolean(drafts && selected?.canWrite);
    panel.hidden = !shown;
    // Hidden parts are filled in too, so nothing of the last person or email stays there.
    const active = Boolean(drafts?.connected && drafts.status === "active");
    const off = busy || locked || Boolean(confirming);
    const state = view?.state;
    const changed = dirty();
    const empty = !body.value;
    connectHint.hidden = !loaded || active || state === "saved";
    connectHint.textContent = drafts?.connected
      ? "Gmail drafts access expired. Connect again below to continue."
      : "Connect Gmail drafts below first.";
    fields.hidden = !view;
    account.textContent = view?.account_email ?? "";
    to.textContent = view?.to ?? "";
    subject.textContent = view?.subject ?? "";
    toWarning.hidden = !view?.reply_to_differs;
    stateText.textContent = stateMessage();
    // Text without a reply is text whose reply was deleted elsewhere: still show it.
    form.hidden = !loaded || (!view && !changed);
    body.readOnly = off || Boolean(view && !editable());
    count.textContent = `${body.value.length.toLocaleString("en-US")} of 5,000 characters`;
    other.hidden = !(view && changed && (changedElsewhere || !editable()));
    otherText.textContent = other.hidden ? "" : view.body;
    saveText.hidden = !editable();
    saveText.disabled = off || !changed;
    prepare.hidden = !loaded || Boolean(view);
    prepare.disabled = off || !active;
    // Once approved it stays, dimmed, so that Save does not appear under the mouse.
    const approved = state === "approved" && !reapprove;
    approve.hidden = !["editing", "failed", "approved"].includes(state);
    approve.textContent = state === "editing" ? "Approve reply" : approved ? "Reply approved" : "Approve again";
    approve.disabled = off || changed || !view?.body.trim();
    save.hidden = state !== "approved" || reapprove;
    save.disabled = off || changed;
    check.hidden = state !== "uncertain";
    check.disabled = off || Boolean(waiting);
    reloadReply.hidden = loaded ? state !== "saving" : !status.dataset.failed;
    remove.hidden = !view || state === "saving";
    remove.disabled = off || (state === "uncertain" && Boolean(waiting));
    remove.textContent = state === "saved" ? "Delete FlowPilot's copy…" : "Delete reply…";
    useSaved.disabled = reloadReply.disabled = off;

    const fillable = state === "editing" && !view.body && empty;
    const consented = Boolean(aiSettings?.consented);
    aiPart.hidden = !loaded || !aiSettings?.available || !fillable;
    aiDisclosure.textContent = aiSettings?.disclosure ?? "";
    // Like Approve, the first button stays in its place when the second one appears.
    aiOn.textContent = consented ? "AI replies turned on" : "Turn on AI replies";
    aiOn.disabled = off;
    aiWrite.hidden = !consented;
    aiWrite.disabled = off;
    aiSwitch.hidden = !aiSettings?.available;
    aiSwitchState.textContent = consented
      ? "AI replies are on. Nothing is sent to Anthropic until you choose Write with AI." : "AI replies are off.";
    aiOff.hidden = !consented;
    aiOff.disabled = off;
    // Dimmed rather than disabled: the browser does not tell the page about a mouse press
    // on a disabled button, so nothing could stop that press from taking the focus away.
    const next = nextStep(changed, active);
    if (view) panel.dataset.state = view.state;
    else delete panel.dataset.state;
    for (const button of [prepare, saveText, approve, save, check, reloadReply]) {
      button.classList.toggle("btn-primary", button === next);
    }
    for (const button of steps) {
      const used = (button === approve && approved) || (button === aiOn && consented);
      button.tabIndex = used ? -1 : 0;
      if (resting || used) button.setAttribute("aria-disabled", "true");
      else button.removeAttribute("aria-disabled");
    }
  }

  function say(message, failed = false) {
    if (failed) status.dataset.failed = "true";
    else delete status.dataset.failed;
    status.textContent = message;
    render();
  }

  // The rest starts once the result is on screen (the second frame), so that a slow device
  // does not use it up before the person can see what changed.
  function rest() {
    const current = resting = {};
    const end = () => {
      if (resting !== current) return;
      resting = undefined;
      restedAt = performance.now();
      render();
    };
    requestAnimationFrame(() => requestAnimationFrame(() => setTimeout(end, REST_MS)));
  }
  // Judged by when the person pressed: a slow device can deliver a press after the rest.
  const tooSoon = event => Boolean(resting) || event.timeStamp < restedAt;
  const dimmed = button => button.getAttribute("aria-disabled") === "true";

  // Run `act` for a new, single click or key press on this button, and for nothing else.
  function step(button, act) {
    steps.add(button);
    button.addEventListener("click", event => {
      // The browser restarts its click count when the button under the mouse changes, so
      // the count alone would let a double-click through.
      if (dimmed(button) || tooSoon(event) || event.detail > 1) {
        event.preventDefault();
        return;
      }
      aim = event.detail ? {
        x: event.clientX, y: event.clientY, section: button.closest("section"),
        mouse: pointer === "mouse", scrolled: false,
      } : undefined;
      act?.();
    });
  }
  // True for a press by the hand that started the last step, before it chose anything new:
  // the rest of a double-click, or a mouse left lying where the page then scrolled.
  function leftover(event) {
    if (!aim || !event.detail) return false;
    const moved = Math.hypot(event.clientX - aim.x, event.clientY - aim.y) > 8;
    if (moved || !aim.section.getClientRects().length) aim = undefined;
    return Boolean(aim) && (tooSoon(event) || aim.scrolled);
  }
  // It can land on any button, even in another section, so ignore it everywhere.
  for (const type of ["mousedown", "click"]) {
    document.addEventListener(type, event => {
      if (leftover(event)) {
        event.preventDefault();
        event.stopImmediatePropagation();
      } else if (type === "mousedown" && steps.has(event.target) && dimmed(event.target)) {
        event.preventDefault(); // Keeps the focus where it is.
      }
    }, true);
  }
  // Not every browser tells a click what made it, but they all tell the press before it.
  document.addEventListener("pointerdown", event => { pointer = event.pointerType; }, true);
  document.addEventListener("mousemove", event => {
    if (aim && Math.hypot(event.clientX - aim.x, event.clientY - aim.y) > 8) aim = undefined;
  }, true);
  document.addEventListener("wheel", () => { aim = undefined; }, { capture: true, passive: true });
  // A held key repeats wherever the keyboard is by then, so follow the key, not the button.
  document.addEventListener("keydown", event => {
    if (!event.repeat) aim = undefined; // The person has gone on with the keyboard.
    if (event.key !== "Enter" && event.key !== " ") return;
    if (!event.repeat) held = steps.has(event.target) ? event.key : undefined;
    else if (event.key === held || steps.has(event.target)) event.preventDefault();
  }, true);
  document.addEventListener("keyup", event => {
    if (event.key === held) held = undefined;
  }, true);

  function setBusy(value) {
    busy = value;
    rest(); // From the press, and again from the result.
    lock(value); // Also renders, through the inbox's own controls.
    render();
  }

  function stopWaiting() {
    clearTimeout(waiting);
    waiting = undefined;
  }

  // Show the reply the server reported. Typed text stays when it was not saved.
  function setView(next) {
    const typed = body.value;
    const unsavedText = typed !== displayed;
    const saved = next?.body ?? "";
    changedElsewhere = Boolean(next && saved && unsavedText && typed !== saved
      && (changedElsewhere || saved !== displayed));
    if (!unsavedText) body.value = saved;
    displayed = saved;
    view = next;
    loaded = true;
    reapprove = false;
    stopWaiting();
    if (!view) return;
    if (view.state === "uncertain" && view.retry_after > 0) {
      waiting = setTimeout(() => {
        waiting = undefined;
        rest();
        say("You can check Gmail now.");
      }, view.retry_after * 1000);
    }
    // This save is decided. Approving again keeps the version, so its ID must not be
    // used again: the server would answer with the old outcome and save nothing.
    if (view.state !== "approved" && view.state !== "saving") unconfirmed.delete(saveKey());
  }

  function sameEmail() {
    const owner = generation;
    return () => owner === generation;
  }
  function sameWorkspace() {
    const owner = workspace;
    return () => owner === workspace;
  }

  // One request. Undefined means the page moved on, or the session or access ended.
  async function call(path, method = "GET", payload, current = sameEmail()) {
    const headers = { "X-CSRF-Token": (selected ?? workspace).csrf };
    if (payload) headers["Content-Type"] = "application/json";
    let response;
    let data;
    let limited;
    try {
      response = await fetch("/api/v2/" + path, {
        method,
        credentials: "same-origin",
        cache: "no-store",
        headers,
        body: payload && JSON.stringify(payload),
      });
      limited = await writeLimitProblem(response);
      if (response.status !== 204) data = await response.json().catch(() => undefined);
    } catch {
      return current() ? { lost: true } : undefined;
    }
    if (!current()) return undefined;
    // FlowPilot answers with JSON and never with 504, so anything else is a proxy's.
    if (response.status === 504 || (response.status >= 500 && data === undefined)
      || (response.ok && response.status !== 204 && data === undefined)) return { lost: true };
    if (expired(response.status)) return undefined;
    if (response.status === 403) {
      forbidden();
      return undefined;
    }
    if (response.ok && method !== "GET") writeAdmitted();
    return {
      ok: response.ok,
      status: response.status,
      data,
      limited,
      detail: typeof data?.detail === "string" ? data.detail : undefined,
      retry: response.headers.has("Retry-After") ? Number(response.headers.get("Retry-After")) : undefined,
    };
  }

  // Read the reply again. False when that failed too, undefined when the page moved on.
  async function refresh() {
    const answer = await call(selected.path);
    if (!answer) return undefined;
    if (answer.ok) setView(answer.data);
    else if (answer.status === 404) setView(undefined);
    else return false;
    return true;
  }

  // Read the AI setting. False when that failed, undefined when the page moved on.
  async function loadAi() {
    if (!workspace) return undefined;
    const read = ++aiReads;
    const answer = await call("ai/reply-settings", "GET", undefined, sameWorkspace());
    if (!answer) return undefined;
    // A failed read keeps what is known, so the setting can still be turned off.
    if (read === aiReads && (answer.ok || answer.status === 404)) {
      aiSettings = answer.ok ? answer.data : undefined;
      render();
    }
    return Boolean(answer.ok);
  }

  async function load() {
    const owner = ++generation;
    loaded = false;
    say("Loading the reply…");
    void loadAi();
    const read = await refresh();
    if (read === undefined || owner !== generation) return;
    rest();
    if (!read) {
      say("Could not load the reply. Check again in a moment.", true);
      return;
    }
    const stored = kept.get(selected.key);
    kept.delete(selected.key);
    if (stored && stored.text !== displayed) {
      body.value = stored.text;
      changedElsewhere = Boolean(view?.body && view.body !== stored.saved);
      say("Your unsaved text was restored.");
    } else say("");
  }

  // Focus without moving the page further than needed, and remember if it did move.
  function focusOn(item) {
    item.focus({ preventScroll: true });
    const { top } = item.getBoundingClientRect();
    item.scrollIntoView({ block: "nearest" });
    if (aim?.mouse && item.getBoundingClientRect().top !== top) aim.scrolled = true;
  }

  // After a step, put the keyboard on what happened, unless the person moved elsewhere.
  function focusState() {
    const active = document.activeElement;
    const moved = active && active !== document.body && !steps.has(active)
      && !active.disabled && active.getClientRects().length > 0;
    if (!moved) focusOn(stateText.textContent ? stateText : heading);
  }

  // What each action achieved, from the reply as it is now; undefined if it did not.
  function achieved(action, before) {
    const state = view?.state;
    switch (action) {
      case "prepare":
        return view && (dirty() ? "Reply ready. Your text is kept; save it to continue."
          : "Reply ready. Write the text, then save it.");
      case "text":
        return view && !dirty() ? "Saved your text. Check everything, then approve it." : undefined;
      case "approve":
        return state === "approved" && view.payload_sha256 === before.payload_sha256
          ? "Approved. Nothing is in Gmail yet. Choose Save as Gmail draft." : undefined;
      case "save":
      case "check":
        if (state === "saved") return "Saved as a draft in Gmail. Nothing was sent.";
        if (state === "failed") {
          return action === "check" ? "The draft is not in Gmail. Approve the reply again to retry."
            : "Could not save the draft in Gmail.";
        }
        if (state === "saving") return "Still saving this draft. Check again in a moment.";
        return action === "save" && state === "uncertain"
          ? "Could not confirm whether Gmail saved the draft." : undefined;
      case "delete":
        return view ? undefined : "Deleted the reply from FlowPilot."
          + (["saved", "uncertain"].includes(before.state) ? " A draft in Gmail stays there." : "");
      case "ai":
        return view?.body && !dirty() ? "The AI wrote this text. Check every word before you approve it." : undefined;
    }
    return undefined;
  }

  const UNCONFIRMED = {
    prepare: "Could not confirm the reply was prepared. Choose Prepare reply again.",
    text: "Could not confirm that your text was saved. It is still here; save it again.",
    approve: "Could not confirm the approval. Approve the reply again.",
    save: "Could not confirm the save. Choose Save as Gmail draft again to check. "
      + "It will not make a second draft.",
    check: "Could not finish checking Gmail. Check Gmail again.",
    delete: "Could not confirm the deletion. Try again.",
    ai: "Could not confirm the request. Choose Write with AI again to check it without sending the email twice.",
  };

  function later(seconds) {
    if (!(seconds > 0)) return "later";
    return seconds >= 86400 * 2 ? "next month" : `in ${waitText(seconds)}`;
  }

  function problem(action, answer) {
    if (answer.lost) return UNCONFIRMED[action];
    if (answer.status === 404) {
      return "This reply or email is no longer available."
        + (dirty() ? " Your text is still here, but it is not saved." : "");
    }
    if (answer.status === 409) {
      if (action === "ai" && answer.detail === "This request was already sent") {
        return "That request finished without adding text. You can ask again.";
      }
      if (action === "ai" && answer.detail?.startsWith("The AI found nothing")) {
        return "The AI found nothing to reply to. Write the reply yourself.";
      }
      if (answer.detail === "This reply changed. Reload it and review it again.") {
        return dirty() ? "This reply changed elsewhere. Your text is kept; compare it with the saved text."
          : "This reply changed elsewhere. The latest version is shown; review it again.";
      }
      const text = answer.detail ?? "The reply changed. Check it and try again.";
      return text + (/[.!?]$/.test(text) ? "" : ".")
        + (answer.retry > 10 ? ` Try again ${later(answer.retry)}.` : "");
    }
    if (answer.status === 422) {
      if (action === "prepare") return "This email has no single address to reply to. Reply from Gmail.";
      if (action === "ai") return "Could not ask the AI. Check your device's date, then try again.";
      return "Could not save this text. Use up to 5,000 characters and remove unusual symbols.";
    }
    if (answer.status === 429) {
      return answer.limited ?? (action === "ai" ? "You reached the daily limit for AI requests."
        : "Not done yet: too many requests.") + ` Try again ${later(answer.retry)}.`;
    }
    if (action === "ai") {
      if (answer.status === 502) return "The AI's answer could not be used, so nothing was changed. Try again.";
      return answer.retry === undefined
        ? "Could not reach the AI. Try again in a moment."
        : `This month's AI budget is used up. Try again ${later(answer.retry)}. Nothing was sent.`;
    }
    if (answer.status >= 500 && action !== "save") return "Gmail drafts are temporarily unavailable. Try again in a minute.";
    return UNCONFIRMED[action];
  }

  async function run(action, path, method, payload, sending) {
    const before = view;
    setBusy(true);
    say(sending);
    const answer = await call(path, method, payload?.());
    if (!answer) return;
    let message;
    if (answer.ok) {
      if (action === "delete") {
        body.value = displayed;
        setView(undefined);
      } else setView(answer.data);
      message = achieved(action, before);
    } else if (answer.status !== 422 && answer.status !== 429) {
      const current = sameEmail();
      if (action === "ai" && answer.status === 409) await loadAi();
      if (!current()) return;
      const read = await refresh();
      if (read === undefined) return;
      // A lost or failed answer may still have worked. A refusal did not, except that
      // the reply it points to is now on screen.
      const settled = answer.lost || answer.status >= 500
        || (action === "ai" && answer.detail === "This request was already sent");
      if (settled && read) message = achieved(action, before);
      if (action === "save" && answer.status === 409 && answer.retry === undefined
        && view?.state === "approved") reapprove = true;
    }
    message ??= answer.ok
      ? (action === "save" ? "Not saved yet. Choose Save as Gmail draft again." : "")
      : problem(action, answer);
    if (view?.state === "failed" && action === "save") reloadConnection();
    const hadFocus = panel.contains(document.activeElement) || document.activeElement === document.body;
    setBusy(false);
    say(message);
    // The person should read the AI's text before anything else.
    if ((action === "ai" || action === "prepare") && answer.ok) focusOn(body);
    else if (hadFocus) focusState();
    return answer;
  }

  const ready = () => loaded && !busy && !locked && !confirming;
  const exact = () => ({ version: view.version, payload_sha256: view.payload_sha256 });

  step(prepare, () => {
    if (ready() && !view) void run("prepare", selected.path, "POST", undefined, "Preparing the reply…");
  });
  step(saveText); // Its click submits the form.
  form.addEventListener("submit", event => {
    event.preventDefault();
    if (!ready() || !editable() || !dirty()) return;
    const payload = { version: view.version, body: body.value };
    void run("text", selected.path, "PUT", () => payload, "Saving your text…");
  });
  step(approve, () => {
    if (!ready() || !editable() || dirty()) return;
    const payload = exact();
    void run("approve", selected.path + "/approve", "POST", () => payload, "Approving…");
  });
  step(save, async () => {
    if (!ready() || view?.state !== "approved" || dirty()) return;
    const key = saveKey();
    const payload = { ...exact(), request_id: unconfirmed.get(key) ?? crypto.randomUUID() };
    unconfirmed.set(key, payload.request_id);
    const answer = await run("save", selected.path + "/save", "POST", () => payload, "Saving the draft in Gmail…");
    if (answer?.ok || (answer?.status === 409 && answer.retry === undefined)) unconfirmed.delete(key);
  });
  step(check, () => {
    if (ready() && view?.state === "uncertain" && !waiting) {
      void run("check", selected.path + "/verify", "POST", undefined, "Checking Gmail…");
    }
  });
  step(reloadReply, async () => {
    if (busy || locked || !selected) return;
    if (!loaded) {
      await load();
      focusState();
      return;
    }
    setBusy(true);
    say("Checking the reply…");
    const read = await refresh();
    if (read === undefined) return;
    setBusy(false);
    say(read ? achieved("save", view) ?? "" : "Could not check the reply. Check again in a moment.");
    focusState();
  });
  step(useSaved, () => {
    if (!ready() || !view) return;
    body.value = displayed;
    changedElsewhere = false;
    rest();
    say("The saved text is shown.");
    focusState();
  });

  function closeConfirm(restoreFocus) {
    if (!confirming) return;
    for (const button of confirming.querySelectorAll("button")) steps.delete(button);
    confirming.remove();
    confirming = undefined;
    rest();
    render();
    if (restoreFocus) focusOn(remove);
  }

  step(remove, () => {
    if (!ready() || !view || remove.disabled) return;
    const group = document.createElement("div");
    group.className = "actions";
    group.setAttribute("role", "group");
    const prompt = document.createElement("p");
    prompt.id = "reply-delete-prompt";
    prompt.textContent = {
      saved: "Delete FlowPilot's copy of this reply? The draft stays in Gmail.",
      uncertain: "A draft may already be in Gmail, and it would stay there. Choose Check Gmail first "
        + "if you want to be sure. Delete this reply from FlowPilot?",
    }[view.state] ?? "Delete this reply and its text? This cannot be undone.";
    group.setAttribute("aria-labelledby", prompt.id);
    const confirm = document.createElement("button");
    confirm.type = "button";
    confirm.textContent = "Delete reply";
    confirm.className = "btn-danger-solid";
    step(confirm, () => {
      closeConfirm(false);
      if (ready() && view) void run("delete", selected.path, "DELETE", undefined, "Deleting the reply…");
    });
    const keep = document.createElement("button");
    keep.type = "button";
    keep.textContent = "Keep reply";
    keep.className = "btn-secondary";
    step(keep, () => closeConfirm(true));
    group.addEventListener("keydown", event => {
      if (event.key !== "Escape") return;
      event.stopPropagation();
      closeConfirm(true);
    });
    group.append(prompt, confirm, keep);
    remove.closest(".actions").after(group);
    confirming = group;
    rest();
    render();
    focusOn(keep);
  });

  async function changeConsent(on) {
    if (busy || locked || confirming || !aiSettings) return;
    const inReply = !panel.hidden;
    const tell = message => {
      if (inReply) say(message);
      else aiSwitchStatus.textContent = message;
    };
    aiSwitchStatus.textContent = "";
    setBusy(true);
    tell(on ? "Turning on AI replies…" : "Turning off AI replies…");
    const answer = on
      ? await call("ai/reply-consent", "PUT", { disclosure_version: aiSettings.disclosure_version }, sameWorkspace())
      : await call("ai/reply-consent/withdraw", "POST", undefined, sameWorkspace());
    if (!answer) return;
    const read = await loadAi();
    if (read === undefined) return;
    // A lost answer may still have worked: what was just read decides.
    const unknown = answer.lost || answer.status >= 500;
    const done = answer.ok || (unknown && read && Boolean(aiSettings.consented) === on);
    setBusy(false);
    if (done) {
      tell(on ? "AI replies are on. Nothing is sent until you choose Write with AI." : "AI replies are off.");
    } else if (answer.status === 409) tell("The notice changed. Read it again before turning AI replies on.");
    else if (unknown && !read) tell("Could not confirm the AI setting. Try again.");
    else tell(answer.limited ?? "Could not change the AI setting. Try again.");
    if (inReply) focusState();
    else focusOn(aiSwitchState);
  }
  step(aiOn, () => void changeConsent(true));
  step(aiOff, () => void changeConsent(false));
  step(aiWrite, async () => {
    if (!ready() || !aiSettings?.consented || view?.state !== "editing" || view.body || body.value) return;
    const key = `ai ${selected.key} ${view.version}`;
    const retried = unconfirmed.has(key);
    const now = new Date();
    const pad = value => String(value).padStart(2, "0");
    const payload = {
      version: view.version,
      request_id: unconfirmed.get(key) ?? crypto.randomUUID(),
      local_date: `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}`,
    };
    unconfirmed.set(key, payload.request_id);
    const answer = await run("ai", selected.path + "/ai-draft", "POST", () => payload,
      "Sending this email to Anthropic for a reply…");
    if (!answer || answer.lost || (answer.status === 409 && answer.retry !== undefined)) return;
    // A refused retry says nothing about the first try, which may still be running.
    if (!retried || answer.ok || answer.status === 409) unconfirmed.delete(key);
  });
  body.addEventListener("input", render);
  window.addEventListener("beforeunload", event => {
    if (unsaved()) event.preventDefault();
  });

  function close() {
    generation += 1;
    aim = undefined;
    if (selected && loaded) {
      if (dirty()) kept.set(selected.key, { text: body.value, saved: displayed });
      else kept.delete(selected.key);
    }
    closeConfirm(false);
    stopWaiting();
    const wasBusy = busy;
    selected = view = undefined;
    loaded = changedElsewhere = reapprove = busy = false;
    displayed = body.value = "";
    say("");
    if (wasBusy) lock(false);
  }

  return {
    open(active, sourceId) {
      close();
      const path = replyPath(active, sourceId);
      selected = { csrf: active.csrf, canWrite: active.canWrite, path, key: path };
      if (drafts && selected.canWrite) void load();
      else render();
    },
    close,
    // A workspace is shown: read the person's AI setting, whatever their role is there.
    show(active) {
      workspace = { csrf: active.csrf };
      void loadAi();
    },
    clear() {
      close();
      workspace = aiSettings = undefined;
      aiSwitchStatus.textContent = "";
      render();
    },
    // The Gmail drafts connection was read, changed or ended; undefined means it is off.
    connection(current) {
      const first = !drafts && current;
      drafts = current;
      if (first && selected?.canWrite && !loaded) void load();
      else render();
    },
    sync(value) {
      const next = value && !busy;
      if (locked && !next) rest();
      locked = next;
      render();
    },
    dirty,
    unsaved,
    // The email is gone for good, so its unsaved reply has nowhere to go. True if there was one.
    discard(active, sourceId) {
      const key = replyPath(active, sourceId);
      const open = selected?.key === key && dirty();
      if (open) body.value = displayed;
      return kept.delete(key) || open;
    },
    deleteWarning() {
      if (panel.hidden) return "";
      if (!loaded) return " It may have a reply, which is deleted too. A draft already saved in Gmail stays there.";
      if (!view) return "";
      return ["saving", "uncertain"].includes(view.state)
        ? " Its reply is deleted too. A draft may already be in Gmail; to be sure, choose Check Gmail before deleting."
        : " Its reply is deleted too. A draft already saved in Gmail stays there.";
    },
    forget() {
      kept.clear();
      unconfirmed.clear();
    },
  };
}
