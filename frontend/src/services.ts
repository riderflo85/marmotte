import { QueryClient } from "@tanstack/react-query";

import { AlarmController } from "./connection/alarm.ts";
import { WebAudioAlarmPlayer } from "./connection/webAudioAlarm.ts";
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
