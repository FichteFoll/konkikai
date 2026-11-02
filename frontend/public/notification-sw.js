// Exists only so that pages can call `registration.showNotification()`:
// Android Chrome has no page-level `Notification` constructor.
self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  event.waitUntil(
    self.clients.matchAll({ type: "window", includeUncontrolled: true }).then((clients) => {
      const client = clients[0];
      return client ? client.focus() : self.clients.openWindow("/");
    }),
  );
});
