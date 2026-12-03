"use strict";

// "Suggest tasks from text" in Private inbox. Hidden unless the server reports
// AI suggestions as available. Each request needs a click next to the
// disclosure; results arrive as ordinary inbox suggestions to review. Text and
// model output are only ever shown with textContent or form values.
function createWorkspaceAi({ request, expired, writeLimitProblem, writeAdmitted, lock, reload }) {
  const panel = document.querySelector("#ai-panel");
  const turnOn = document.querySelector("#ai-consent-on");
  const turnOff = document.querySelector("#ai-consent-off");
  const form = document.querySelector("#ai-form");
  const input = document.querySelector("#ai-text");
  const count = document.querySelector("#ai-count");
  const usage = document.querySelector("#ai-usage");
  const writeHint = document.querySelector("#ai-write-hint");
  const submit = document.querySelector("#ai-suggest");
  const status = document.querySelector("#ai-status");

  let context;
  let settings;
  let busy = false;
  let generation = 0;
  // The text and ID of a request whose answer was lost; a retry reuses the ID
  // so the server answers 409 instead of suggesting the same tasks twice.
  let unconfirmed;

  function localDate() {
    const now = new Date();
    const pad = value => String(value).padStart(2, "0");
    return `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}`;
  }

  function retryText(seconds) {
    if (!Number.isFinite(seconds) || seconds <= 0) return "later";
    if (seconds >= 86400 * 2) return "next month";
    if (seconds >= 3600) {
      const hours = Math.ceil(seconds / 3600);
      return `in about ${hours} hour${hours === 1 ? "" : "s"}`;
    }
    const minutes = Math.max(1, Math.ceil(seconds / 60));
    return `in about ${minutes} minute${minutes === 1 ? "" : "s"}`;
  }

  function syncCount() {
    count.textContent = `${input.value.length.toLocaleString("en-US")} of 2,000 characters`;
  }

  function sync() {
    const available = Boolean(settings?.available);
    const canWrite = Boolean(context?.canWrite);
    panel.hidden = !context || !available;
    const consented = available && settings.consented;
    turnOn.hidden = !canWrite || consented;
    turnOff.hidden = !canWrite || !consented;
    form.hidden = !canWrite || !consented;
    writeHint.hidden = canWrite;
    turnOn.disabled = turnOff.disabled = submit.disabled = busy;
    input.readOnly = busy;
    usage.textContent = consented
      ? `${settings.used_today} of ${settings.daily_limit} requests used in the last 24 hours.`
      : "";
  }

  async function loadSettings() {
    const owner = generation;
    try {
      const loaded = await request("ai/settings");
      if (owner !== generation) return false;
      settings = loaded;
    } catch (failure) {
      if (owner !== generation || expired(failure)) return false;
      settings = undefined;
    }
    sync();
    return true;
  }

  function setBusy(value) {
    busy = value;
    lock(value);
    sync();
  }

  async function changeConsent(on) {
    if (!context?.canWrite || busy) return;
    const owner = generation;
    setBusy(true);
    status.textContent = on ? "Turning on AI suggestions…" : "Turning off AI suggestions…";
    try {
      if (on) {
        await request("ai/consent", {
          method: "PUT",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ disclosure_version: settings.disclosure_version }),
        });
      } else {
        await request("ai/consent/withdraw", { method: "POST" });
      }
      if (owner !== generation) return;
      setBusy(false);
      await loadSettings();
      if (owner !== generation) return;
      status.textContent = on
        ? "AI suggestions are on. Paste text and choose Suggest tasks."
        : "AI suggestions are off. Nothing more is sent.";
      (on ? input : turnOn).focus();
    } catch (failure) {
      if (owner !== generation || expired(failure)) return;
      setBusy(false);
      if (failure === 409 || failure === 404) await loadSettings();
      status.textContent = failure === 409
        ? "The disclosure changed. Read it again before turning AI suggestions on."
        : "Could not change the AI setting. Try again.";
    } finally {
      if (owner === generation && busy) setBusy(false);
    }
  }

  function problem(response) {
    const retry = Number(response.headers.get("Retry-After"));
    switch (response.status) {
      case 422:
        return "Check the text: write 1 to 2,000 characters, and check your device's date.";
      case 429:
        return `You can request ${settings?.daily_limit ?? 20} suggestions a day. Try again ${retryText(retry)}.`;
      case 503:
        return response.headers.has("Retry-After")
          ? `This month's AI budget is used up. Try again ${retryText(retry)}. Nothing was sent.`
          : "AI suggestions are temporarily unavailable. Try again in a moment.";
      case 502:
        return "The AI reply could not be used, so nothing was saved. Try again.";
      case 403:
        return "You can no longer request suggestions in this workspace.";
      default:
        return "Could not get suggestions. Try again.";
    }
  }

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const active = context;
    if (!active?.canWrite || busy || !settings?.consented) return;
    const text = input.value.trim();
    if (!text) {
      status.textContent = "Paste or type some text first.";
      input.focus();
      return;
    }
    const requestId = unconfirmed?.text === text ? unconfirmed.id : crypto.randomUUID();
    unconfirmed = { text, id: requestId };
    const owner = generation;
    setBusy(true);
    status.textContent = "Sending this text to Anthropic for suggestions…";
    let response;
    let result;
    try {
      response = await fetch(`/api/v2/${active.base}/ai/task-suggestions`, {
        method: "POST",
        credentials: "same-origin",
        cache: "no-store",
        headers: { "Content-Type": "application/json", "X-CSRF-Token": active.csrf },
        body: JSON.stringify({ text, local_date: localDate(), request_id: requestId }),
      });
      if (response.ok) result = await response.json();
    } catch {
      if (owner !== generation) return;
      setBusy(false);
      status.textContent = "Could not confirm the request. Your text is kept; choose Suggest "
        + "tasks again to check it without sending it twice.";
      return;
    }
    if (owner !== generation) return;
    // The server answered, so a new request gets a new ID.
    unconfirmed = undefined;
    setBusy(false);
    if (result) {
      writeAdmitted();
      input.value = "";
      syncCount();
      void loadSettings();
      reload();
      if (result.proposed > 0) {
        status.textContent = `${result.proposed} suggestion${result.proposed === 1 ? "" : "s"} `
          + "added to your inbox. Review each before it becomes a task.";
      } else if (result.abstained) {
        status.textContent = "No tasks found in this text.";
      } else {
        status.textContent = "No new tasks found. Suggestions that repeat your open tasks "
          + "or that the text does not support were skipped.";
      }
      return;
    }
    if (expired(response.status)) return;
    if (response.status === 404) {
      settings = undefined;
      sync();
      return;
    }
    if (response.status === 409) {
      await loadSettings();
      if (owner !== generation) return;
      status.textContent = settings?.consented
        ? "This text was already sent. Refresh the inbox to see its suggestions."
        : "Turn on AI suggestions first.";
      return;
    }
    // The account-wide write limit is not the daily suggestion limit.
    const limited = await writeLimitProblem(response);
    if (owner !== generation) return;
    status.textContent = limited ?? problem(response);
  });

  turnOn.addEventListener("click", () => changeConsent(true));
  turnOff.addEventListener("click", () => changeConsent(false));
  input.addEventListener("input", syncCount);

  return {
    show(active) {
      generation += 1;
      context = active;
      settings = undefined;
      status.textContent = "";
      sync();
      void loadSettings();
    },
    clear() {
      generation += 1;
      context = settings = unconfirmed = undefined;
      busy = false;
      form.reset();
      status.textContent = "";
      syncCount();
      sync();
    },
  };
}
