import { QueryClientProvider } from "@tanstack/react-query";
import { RouterProvider } from "@tanstack/react-router";
import { lazy, StrictMode, Suspense } from "react";
import { createRoot } from "react-dom/client";

import { configureApiClient } from "./api/client.ts";
import { registerAppServiceWorker } from "./pwa/update.ts";
import { createAppRouter } from "./router.tsx";
import { queryClient, stateStream } from "./services.ts";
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

// The state of the babyphone arrives by a stream that writes each state into the cache of the answers.
stateStream.start();

const router = createAppRouter(queryClient);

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
