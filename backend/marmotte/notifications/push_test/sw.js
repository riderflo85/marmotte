// Service worker of the Web Push test page: shows every push it receives and brings the page back on a tap.

// Marker of the declarative payload (RFC 8030 style) that the notifications service sends: {"web_push": 8030, ...}.
const DECLARATIVE_MARKER = 8030;
// Shown when a push has no readable payload: a browser penalises a push that shows nothing, so a notification is
// always shown.
const FALLBACK_TITLE = "Marmotte : notification reçue";
const FALLBACK_BODY = "Le contenu de la notification n'a pas pu être lu.";

self.addEventListener("install", () => {
  self.skipWaiting();
});

self.addEventListener("activate", (event) => {
  event.waitUntil(self.clients.claim());
});

function readNotification(event) {
  // The declarative notification of the payload, or null when the payload is absent or not of that form.
  if (!event.data) {
    return null;
  }
  try {
    const data = event.data.json();
    if (data && data.web_push === DECLARATIVE_MARKER && data.notification && data.notification.title) {
      return data.notification;
    }
  } catch (error) {
    // Not JSON: handled as an unexpected payload.
  }
  return null;
}

self.addEventListener("push", (event) => {
  const n = readNotification(event);
  const title = n ? n.title : FALLBACK_TITLE;
  const options = n
    ? { body: n.body, tag: n.tag, lang: n.lang, data: { navigate: n.navigate } }
    : { body: FALLBACK_BODY, lang: "fr", data: { navigate: "/push-test/" } };
  event.waitUntil(self.registration.showNotification(title, options));
});

// The address to open for a tap: the one of the notification if it is on this origin, otherwise the page of the test
// (a notification never takes the phone to another site, whatever its payload says).
function targetUrl(event) {
  const data = event.notification.data;
  const wanted = data && typeof data.navigate === "string" ? data.navigate : "";
  try {
    const url = new URL(wanted, self.registration.scope);
    if (url.origin === self.location.origin) {
      return url.href;
    }
  } catch (error) {
    // Not an address: the page of the test is opened instead.
  }
  return self.registration.scope;
}

self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  const url = targetUrl(event);
  event.waitUntil(
    self.clients.matchAll({ type: "window", includeUncontrolled: true }).then((windows) => {
      // Only a window of the test page is taken: another tab of the site (the API docs, say) is left alone.
      const page = windows.find((client) => client.url.startsWith(self.registration.scope));
      if (!page) {
        return self.clients.openWindow(url);
      }
      // navigate() needs no user gesture but refuses a window this worker does not control; focus() and openWindow()
      // share the one permission of the tap, so focus() comes after navigate() and openWindow() is called only
      // while that permission is unused.
      return page.navigate(url).then(
        (navigated) => (navigated || page).focus(),
        () => self.clients.openWindow(url),
      );
    }),
  );
});
