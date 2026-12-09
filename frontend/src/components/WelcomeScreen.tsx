import { openApp } from "../services.ts";
import { WelcomeFlow } from "./WelcomeFlow.tsx";

/**
 * The screen of the first launch (`/welcome`). When the flow is over, the rule of the opening applies (`openApp`): the
 * live when the babyphone is in service, the state otherwise, and Back does not return to the welcome.
 */
export function WelcomeScreen() {
  const finish = (): void => {
    // The opening does not throw by itself; a failure of the router would otherwise be lost in a promise nobody reads.
    openApp().catch((error: unknown) => {
      console.error("The opening of the app failed.", error);
    });
  };
  return <WelcomeFlow onDone={finish} />;
}
