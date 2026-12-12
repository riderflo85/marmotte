import { createFileRoute, redirect } from "@tanstack/react-router";

import type { StateOut } from "../api/generated";
import { getStateQueryKey } from "../api/generated/@tanstack/react-query.gen";
import { SetupScreen } from "../components/SetupScreen.tsx";
import { isInService } from "../state/babyphone.ts";
import { validateSetupSearch } from "../state/setupStep.ts";

export const Route = createFileRoute("/setup")({
  // `validateSearch` types the `?step=` parameter of the address and gives it a value when it is missing or wrong.
  // https://tanstack.com/router/latest/docs/framework/react/guide/search-params#validating-search-params
  validateSearch: validateSetupSearch,
  // `beforeLoad` runs before the screen is shown, with the cache of the answers in its context. A babyphone that is in
  // service (the Sieste or the Surveillance launched and not ended) has nothing to set up: the redirect sends the parent
  // back to the state. The state is the last one the stream wrote; none yet means no redirect (the setup is shown, and
  // the babyphone refuses what it cannot do).
  // The redirect is made on opening only: a babyphone that goes into service while the setup is open (another device
  // launched it) does not move the screen (D113: the screen changes by itself only at opening and after this device's
  // own action); its buttons grey out with their reason instead.
  // https://tanstack.com/router/latest/docs/framework/react/api/router/RouteOptionsType#beforeload-method
  // https://tanstack.com/router/latest/docs/framework/react/api/router/redirectFunction
  // https://tanstack.com/router/latest/docs/framework/react/guide/router-context
  beforeLoad: ({ context }) => {
    // https://tanstack.com/query/latest/docs/reference/QueryClient#queryclientgetquerydata
    const state = context.queryClient.getQueryData<StateOut>(getStateQueryKey());
    if (state !== undefined && isInService(state)) {
      throw redirect({ to: "/" });
    }
  },
  component: SetupScreen,
});
