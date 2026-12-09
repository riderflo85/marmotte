import { useNavigate } from "@tanstack/react-router";

import { WelcomeFlow } from "./WelcomeFlow.tsx";

/**
 * The screen of the first launch (`/welcome`). When the flow is over the parent goes to the state screen; the rule of
 * the opening (the live when the babyphone is in service) is applied there, not here.
 */
export function WelcomeScreen() {
  // https://tanstack.com/router/latest/docs/framework/react/api/router/useNavigateHook
  const navigate = useNavigate();
  return <WelcomeFlow onDone={() => void navigate({ to: "/" })} />;
}
