import { QueryClientProvider } from "@tanstack/react-query";
import { RouterProvider } from "@tanstack/react-router";
import { lazy, StrictMode, Suspense } from "react";
import { createRoot } from "react-dom/client";

import { configureApiClient } from "./api/client.ts";
import { startConnectionMonitor } from "./connection/monitor.ts";
import { installAudioUnlock } from "./connection/webAudioAlarm.ts";
import { captureInstallPrompt } from "./device/install.ts";
import { resendSubscription } from "./device/notifications.ts";
import { deviceStorage } from "./device/storage.ts";
import { appUpdate, registerAppServiceWorker } from "./pwa/update.ts";
import { createAppRouter } from "./router.tsx";
import { alarm, alarmPlayer, pairing, provideOpening, queryClient, stateStream } from "./services.ts";
import { OpeningController } from "./state/opening.ts";
import { followPairing } from "./state/pairing.ts";
import "./styles/variables.css";
import "./styles/base.css";

// The devtools exist in development only. `import.meta.env.DEV` is `false` in the build: the `import()` is then in a
// branch that never runs, so the bundler leaves the devtools out of `dist/`.
// https://tanstack.com/router/latest/docs/framework/react/devtools
// https://tanstack.com/query/latest/docs/framework/react/devtools
const RouterDevtools = import.meta.env.DEV
  ? lazy(async () => ({ default: (await import("@tanstack/react-router-devtools")).TanStackRouterDevtools }))
  : null;
const QueryDevtools = import.meta.env.DEV
  ? lazy(async () => ({ default: (await import("@tanstack/react-query-devtools")).ReactQueryDevtools }))
  : null;

configureApiClient();

// The service worker keeps the app for a start without a network, and shows the notifications.
// https://developer.mozilla.org/en-US/docs/Web/API/Service_Worker_API
registerAppServiceWorker();

// The browser offers to install the app once, soon after the page loads: the first launch shows "Installer" only if the
// offer was kept, so it is captured here, before any screen.
captureInstallPrompt();

// The state of the babyphone arrives by a stream that writes each state into the cache of the answers.
stateStream.start();

// The alarm rings when the babyphone has said nothing for 2 min while in service. The browser allows sound only after a
// touch of the parent: the first touch unlocks it. The monitor feeds the alarm every second, and restarts the silence
// clock of the stream when the app comes back to the front: it starts after the stream.
installAudioUnlock(alarmPlayer);
startConnectionMonitor({ stream: stateStream, alarm, queryClient, pairing });

const router = createAppRouter(queryClient);

// The opening of the app: a new version that waits is applied, the subscription of this device is sent again, then the
// app goes to the live if the babyphone is in service (or to the welcome, the first time). It needs the router, so it
// is built here and handed to the screens that apply it too (the end of the first launch).
const storage = deviceStorage();
// Before any answer can come: it hears the refusals of a removed device, stops the stream and shows the screen.
followPairing({ pairing, stream: stateStream, queryClient, router, storage });
const opening = new OpeningController({
  router,
  queryClient,
  appUpdate,
  pairing,
  // The opening does not read what the resend came to: nothing is shown to the parent at the opening.
  resend: async () => {
    await resendSubscription();
  },
  storage,
});
provideOpening(opening);

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    {/* Gives every component the cache of the answers. */}
    {/* https://tanstack.com/query/latest/docs/framework/react/reference/QueryClientProvider */}
    <QueryClientProvider client={queryClient}>
      {/* Shows the screen of the current address. */}
      {/* https://tanstack.com/router/latest/docs/framework/react/quick-start */}
      <RouterProvider router={router} />
      <Suspense fallback={null}>
        {RouterDevtools && <RouterDevtools router={router} />}
        {QueryDevtools && <QueryDevtools />}
      </Suspense>
    </QueryClientProvider>
  </StrictMode>,
);

// The launch is an opening, and so is a return to the front after more than a minute in the background (an installed
// app often resumes where it was left, but for a parent, touching the icon is opening the app).
// https://developer.mozilla.org/en-US/docs/Web/API/Document/visibilitychange_event
// https://developer.mozilla.org/en-US/docs/Web/API/Document/visibilityState
opening.open().catch((error: unknown) => {
  console.error("The opening of the app failed.", error);
});
document.addEventListener("visibilitychange", () => {
  opening.onVisibilityChange(document.visibilityState === "visible");
});
