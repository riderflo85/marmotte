import { createRootRouteWithContext } from "@tanstack/react-router";

import { AppShell } from "../components/AppShell.tsx";
import { Banners } from "../components/Banners.tsx";
import type { RouterContext } from "../router.tsx";

// The root route wraps every screen in the shell (header, banners, nav bar), and gives the shell the banners of the app
// (connection, alarm, mode change, new version, reminder of the notifications). Its context type is `RouterContext`.
// https://tanstack.com/router/latest/docs/framework/react/api/router/createRootRouteWithContextFunction
// https://tanstack.com/router/latest/docs/framework/react/guide/router-context
export const Route = createRootRouteWithContext<RouterContext>()({
  component: () => <AppShell banners={<Banners />} />,
});
