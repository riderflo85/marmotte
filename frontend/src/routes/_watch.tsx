import { createFileRoute } from "@tanstack/react-router";

import { WatchLayout } from "../components/WatchLayout.tsx";

// Layout route without a path of its own (its name starts with `_`): the state (`/`) and the live (`/live`) share it,
// so that it can hold the live session across the two screens (`WatchLayout`).
// https://tanstack.com/router/latest/docs/framework/react/routing/routing-concepts#pathless-layout-routes
export const Route = createFileRoute("/_watch")({ component: WatchLayout });
