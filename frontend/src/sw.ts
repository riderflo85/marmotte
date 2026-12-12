/// <reference lib="webworker" />
import { cleanupOutdatedCaches, createHandlerBoundToURL, precacheAndRoute } from "workbox-precaching";
import { NavigationRoute, registerRoute } from "workbox-routing";

import { NON_APP_PATHS, navigateOf, openNotificationTarget, parsePushPayload } from "./pwa/push.ts";

/*
 * The service worker of the app, built by vite-plugin-pwa in `injectManifest` mode: the plugin replaces
 * `self.__WB_MANIFEST` with the list of the files of the build. It keeps the app (so it opens without a network),
 * shows the notifications of the babyphone, and opens the live when one is touched. It keeps nothing else: neither the
 * API nor the stream of the state.
 * https://vite-pwa-org.netlify.app/guide/inject-manifest.html
 * https://developer.mozilla.org/en-US/docs/Web/API/Service_Worker_API
 */

declare const self: ServiceWorkerGlobalScope;

// Keeps the files of the build, and answers their requests from the cache. The files have a hash in their name: a new
// version of the app keeps the new ones, and `cleanupOutdatedCaches` drops those of the previous versions.
// https://developer.chrome.com/docs/workbox/modules/workbox-precaching
cleanupOutdatedCaches();
precacheAndRoute(self.__WB_MANIFEST);

// Every page of the app (`/live`, `/phones`...) is the same `index.html`: a navigation gets it from the cache, and the
// router of the app shows the right screen. The addresses that the back serves itself (the API, the test pages, the
// admin) are not routes of the app: they go to the network.
// https://developer.chrome.com/docs/workbox/modules/workbox-routing#how_to_register_a_navigation_route
// https://developer.chrome.com/docs/workbox/modules/workbox-precaching#serving_a_precached_response_for_navigation
registerRoute(new NavigationRoute(createHandlerBoundToURL("/index.html"), { denylist: NON_APP_PATHS }));

// Takes control of the open pages as soon as it activates. Without it, the page that registered the worker (the first
// visit) stays uncontrolled until its next navigation: `openNotificationTarget` only looks at the windows this worker
// controls, so a tapped alert would open a second window instead of bringing that one to the front. It runs at
// activation only: a page loaded with a hard reload (Shift+reload, which bypasses the worker) stays uncontrolled until
// its next normal navigation, and an alert tapped meanwhile opens a second window, which is harmless. It does no harm
// to an update: the page reloads on `controlling` only for a new version that was waiting.
// https://developer.mozilla.org/en-US/docs/Web/API/Clients/claim
// https://developer.mozilla.org/en-US/docs/Web/API/ServiceWorkerGlobalScope/activate_event
self.addEventListener("activate", (event) => {
  event.waitUntil(self.clients.claim());
});

// The app asks a waiting version to take over (`src/pwa/update.ts`, `appUpdate.apply`): the plugin posts this message.
// https://developer.mozilla.org/en-US/docs/Web/API/ServiceWorkerGlobalScope/message_event
// https://developer.mozilla.org/en-US/docs/Web/API/ServiceWorkerGlobalScope/skipWaiting
self.addEventListener("message", (event) => {
  const message: unknown = event.data;
  if (typeof message === "object" && message !== null && "type" in message && message.type === "SKIP_WAITING") {
    void self.skipWaiting();
  }
});

// A push: shows the notification. Chrome and Firefox start the worker for it; iOS shows a declarative message itself
// and does not start it. A notification is always shown (`parsePushPayload` has a fallback).
// https://developer.mozilla.org/en-US/docs/Web/API/ServiceWorkerGlobalScope/push_event
// https://developer.mozilla.org/en-US/docs/Web/API/ServiceWorkerRegistration/showNotification
self.addEventListener("push", (event) => {
  const { title, options } = parsePushPayload(event.data ? event.data.text() : null);
  event.waitUntil(self.registration.showNotification(title, options));
});

// A tap on a notification: closes it, and opens what it points to (the live, for an alert).
// https://developer.mozilla.org/en-US/docs/Web/API/ServiceWorkerGlobalScope/notificationclick_event
// https://developer.mozilla.org/en-US/docs/Web/API/Notification/close
self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  event.waitUntil(openNotificationTarget(self.clients, navigateOf(event.notification.data), self.location.origin));
});
