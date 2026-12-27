import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";

import { configureApiClient } from "../api/client.ts";
import "../styles/variables.css";
import "../styles/base.css";
import { SetupPage } from "./SetupPage.tsx";

// The entry of the setup page (`wifi.html`): no router, no state stream, no service worker.

configureApiClient();

// `networkMode: "always"`: this Wi-Fi has no internet, and a browser that says it is offline must not pause the page.
// https://tanstack.com/query/latest/docs/framework/react/guides/network-mode
const queryClient = new QueryClient({ defaultOptions: { queries: { networkMode: "always" } } });

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    {/* https://tanstack.com/query/latest/docs/framework/react/reference/QueryClientProvider */}
    <QueryClientProvider client={queryClient}>
      <SetupPage />
    </QueryClientProvider>
  </StrictMode>,
);
