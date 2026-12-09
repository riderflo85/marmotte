import { QueryClient } from "@tanstack/react-query";

import { AlarmController } from "./connection/alarm.ts";
import { WebAudioAlarmPlayer } from "./connection/webAudioAlarm.ts";
import type { OpeningController } from "./state/opening.ts";
import { StateStream } from "./state/stateStream.ts";

/**
 * The cache of the answers of the babyphone, shared by the whole app.
 *
 * One retry: a request that fails once gets a second chance, then the screen shows the failure.
 *
 * https://tanstack.com/query/latest/docs/framework/react/reference/QueryClient
 * https://tanstack.com/query/latest/docs/framework/react/guides/query-retries
 */
export const queryClient = new QueryClient({ defaultOptions: { queries: { retry: 1 } } });

/**
 * The follower of the state of the babyphone: it reads the stream of states and writes each one into `queryClient`.
 * Created here, started by `main.tsx` at launch: building it opens nothing.
 */
export const stateStream = new StateStream(queryClient);

/**
 * What rings the alarm on this device: beeps by Web Audio and a vibration. Building it makes no sound and creates no
 * audio context (the browser allows one only after a touch): `main.tsx` unlocks it at the first touch.
 */
export const alarmPlayer = new WebAudioAlarmPlayer();

/**
 * The alarm that rings when the babyphone has said nothing for 2 min while in service. `main.tsx` starts the monitor that
 * feeds it; the screens read it with `useAlarm`.
 */
export const alarm = new AlarmController(alarmPlayer, () => Date.now());

/** The opening of the app, once `main.tsx` has built it (it needs the router, which is built after this module). */
let appOpening: Pick<OpeningController, "open"> | null = null;

/**
 * Hands the opening of the app to the screens: `main.tsx` gives it once the router exists, and a test gives its own
 * (`null` takes it away).
 */
export function provideOpening(opening: Pick<OpeningController, "open"> | null): void {
  appOpening = opening;
}

/**
 * Applies the rules of the opening now: the first launch calls it when it ends (the parent goes where the app opens
 * when the babyphone is in service). Before `provideOpening` there is nothing to apply: that is a wiring mistake, said
 * in the console, and the parent stays where they are.
 */
export function openApp(): Promise<void> {
  if (appOpening === null) {
    console.warn("The opening of the app is not wired: nothing was done (`provideOpening` was not called).");
    return Promise.resolve();
  }
  return appOpening.open();
}
