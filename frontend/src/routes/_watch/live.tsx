import { createFileRoute } from "@tanstack/react-router";

import { StatusScreen } from "../../components/StatusScreen.tsx";

// The live is drawn by the layout (`WatchLayout`), which holds its session. What the route itself shows is the state:
// the second pane of a wide screen, as on `/` (a phone has no second pane: the layout shows the live alone).
// https://tanstack.com/router/latest/docs/framework/react/routing/file-based-routing
export const Route = createFileRoute("/_watch/live")({ component: StatusScreen });
