import { createRootRouteWithContext } from "@tanstack/react-router";

import { AppShell } from "../components/AppShell.tsx";
import { Banners } from "../components/Banners.tsx";
import { ErrorScreen, NotFoundScreen } from "../components/RouteProblems.tsx";
import type { RouterContext } from "../router.tsx";

// The root route wraps every screen in the shell (header, banners, nav bar), and gives the shell the banners of the app
// (connection, alarm, mode change, new version, reminder of the notifications). Its context type is `RouterContext`.
// An address with no screen, and a screen that fails, say so in French (otherwise the router writes its own English).
// https://tanstack.com/router/latest/docs/framework/react/api/router/createRootRouteWithContextFunction
// https://tanstack.com/router/latest/docs/framework/react/guide/router-context
// https://tanstack.com/router/latest/docs/framework/react/guide/not-found-errors
// https://tanstack.com/router/latest/docs/framework/react/api/router/errorComponentComponent
export const Route = createRootRouteWithContext<RouterContext>()({
  component: () => <AppShell banners={<Banners />} />,
  notFoundComponent: NotFoundScreen,
  errorComponent: ErrorScreen,
});
