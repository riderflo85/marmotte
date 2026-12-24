import { createRootRouteWithContext, redirect } from "@tanstack/react-router";

import type { StateOut } from "../api/generated";
import { getStateQueryKey } from "../api/generated/@tanstack/react-query.gen";
import { AppShell } from "../components/AppShell.tsx";
import { Banners } from "../components/Banners.tsx";
import { ErrorScreen, NotFoundScreen } from "../components/RouteProblems.tsx";
import type { RouterContext } from "../router.tsx";
import { pairing } from "../services.ts";
import { isInService } from "../state/babyphone.ts";
import { UNPAIRED_PATH, WELCOME_PATH } from "../state/opening.ts";

// The root route wraps every screen in the shell (header, banners, nav bar), and gives the shell the banners of the app
// (connection, alarm, mode change, new version, reminder of the notifications). Its context type is `RouterContext`.
// An address with no screen, and a screen that fails, say so in French (otherwise the router writes its own English).
// https://tanstack.com/router/latest/docs/framework/react/api/router/createRootRouteWithContextFunction
// https://tanstack.com/router/latest/docs/framework/react/guide/router-context
// https://tanstack.com/router/latest/docs/framework/react/guide/not-found-errors
// https://tanstack.com/router/latest/docs/framework/react/api/router/errorComponentComponent
export const Route = createRootRouteWithContext<RouterContext>()({
  // The guard of the pairing, run at each navigation, at a removal, and at a change of the pairing while on the screen of
  // the removal (`followPairing`): a removed device has
  // the screen of its removal and the first launch, nothing else (Back would show a babyphone that does not answer), and
  // a device paired again leaves the screen of the removal. While nothing is known, nothing is redirected or delayed.
  // https://tanstack.com/router/latest/docs/framework/react/api/router/RouteOptionsType#beforeload-method
  // https://tanstack.com/router/latest/docs/framework/react/api/router/redirectFunction
  beforeLoad: ({ context, location }) => {
    const status = pairing.snapshot();
    if (status === "unpaired" && location.pathname !== UNPAIRED_PATH && location.pathname !== WELCOME_PATH) {
      throw redirect({ to: pairing.wasPaired() ? UNPAIRED_PATH : WELCOME_PATH, replace: true });
    }
    if (status === "paired" && location.pathname === UNPAIRED_PATH) {
      const state = context.queryClient.getQueryData<StateOut>(getStateQueryKey());
      throw redirect({ to: state !== undefined && isInService(state) ? "/live" : "/", replace: true });
    }
  },
  component: () => <AppShell banners={<Banners />} />,
  notFoundComponent: NotFoundScreen,
  errorComponent: ErrorScreen,
});
