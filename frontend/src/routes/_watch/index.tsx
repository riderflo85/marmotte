import { createFileRoute } from "@tanstack/react-router";

import { StatusScreen } from "../../components/StatusScreen.tsx";

// The state screen, the home of the app: `index.tsx` is the `/` path of its layout route.
// https://tanstack.com/router/latest/docs/framework/react/routing/file-based-routing
export const Route = createFileRoute("/_watch/")({ component: StatusScreen });
