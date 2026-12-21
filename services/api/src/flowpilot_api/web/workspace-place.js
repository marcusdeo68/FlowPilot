"use strict";
// Where a person left off (0105b): the last workspace, view and Work items choices,
// saved in this browser only and keyed by the person's own user ID. The entry holds
// opaque IDs and option values, never titles or tokens. It only chooses which
// already-authorized workspace and options to show; the server checks every request.
function createWorkspacePlace() {
  const PREFIX = "flowpilot.place.v1.";
  const MAX_BYTES = 1_024;
  const WORKSPACE_ID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;
  const VIEWS = ["today", "work", "inbox", "notes"];
  const FIELDS = ["view", "status", "priority", "sort", "layout"];
  let detached = false;

  function storage() {
    try {
      return window.localStorage;
    } catch {
      return null;
    }
  }

  // Everything read back is untrusted: anything malformed or unexpected is dropped.
  function read(owner) {
    if (!owner) return undefined;
    let parsed;
    try {
      const raw = storage()?.getItem(PREFIX + owner);
      if (!raw || raw.length > MAX_BYTES) return undefined;
      parsed = JSON.parse(raw);
    } catch {
      return undefined;
    }
    if (!parsed || typeof parsed !== "object" || !WORKSPACE_ID.test(parsed.workspace)) return undefined;
    const work = {};
    if (parsed.work && typeof parsed.work === "object") {
      for (const field of FIELDS) {
        const value = parsed.work[field];
        if (typeof value === "string" && value.length <= 40) work[field] = value;
      }
    }
    return {
      workspace: parsed.workspace,
      view: VIEWS.includes(parsed.view) ? parsed.view : undefined,
      work,
    };
  }

  // An undefined view keeps the saved one, so Workspace access and Your data are
  // never where FlowPilot reopens.
  function remember(owner, place) {
    if (detached || !owner || !WORKSPACE_ID.test(place.workspace)) return;
    const previous = read(owner);
    const entry = {
      workspace: place.workspace,
      view: VIEWS.includes(place.view) ? place.view : previous?.view,
      work: place.work ?? previous?.work ?? {},
    };
    try {
      storage()?.setItem(PREFIX + owner, JSON.stringify(entry));
    } catch {
      // A full or blocked storage only means FlowPilot opens on its defaults.
    }
  }

  function forget() {
    const store = storage();
    if (!store) return;
    try {
      for (const key of Object.keys(store)) {
        if (key.startsWith(PREFIX)) store.removeItem(key);
      }
    } catch {
      // Nothing to forget if storage is unavailable.
    }
  }

  // Sign out in another tab removes the entry: stop writing it from this page until
  // the next sign-in here.
  window.addEventListener("storage", event => {
    if (event.key === null || (event.key.startsWith(PREFIX) && event.newValue === null)) {
      detached = true;
    }
  });

  return { read, remember, forget, resume: () => { detached = false; } };
}
