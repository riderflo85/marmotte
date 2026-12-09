import { useSearch } from "@tanstack/react-router";

import { SetupFlow } from "./SetupFlow.tsx";

/** The screen of the setup (`/setup`): the flow, on the step the address names. */
export function SetupScreen() {
  // The parameters of the address of `/setup`, as `validateSearch` typed them (the step, the first when it is wrong).
  // https://tanstack.com/router/latest/docs/framework/react/api/router/useSearchHook
  // https://tanstack.com/router/latest/docs/framework/react/guide/search-params#search-params-in-components
  const { step } = useSearch({ from: "/setup" });
  return <SetupFlow step={step} />;
}
