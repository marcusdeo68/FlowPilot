"use strict";

// Background reminder notifications (0103). The page shows each notification through
// this worker's registration. The worker has no fetch handler and keeps no stored
// copies, so it never sees or saves FlowPilot's private responses. It only brings FlowPilot
// forward when a notification is clicked.
const WORKSPACE = "/api/v2/workspace";

self.addEventListener("install", () => self.skipWaiting());

self.addEventListener("activate", event => event.waitUntil(self.clients.claim()));

self.addEventListener("notificationclick", event => {
  event.notification.close();
  event.waitUntil((async () => {
    const windows = await self.clients.matchAll({ type: "window", includeUncontrolled: true });
    const open = windows.find(client => new URL(client.url).pathname === WORKSPACE);
    return open ? open.focus() : self.clients.openWindow(WORKSPACE);
  })());
});
