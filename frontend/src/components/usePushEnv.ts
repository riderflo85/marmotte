import { useState } from "react";

import { defaultPushEnv, type PushEnv } from "../device/notifications.ts";

/**
 * What the notifications of a screen use of the browser: `env` if the screen was given one (a test does), otherwise the
 * real one, read once when the screen first shows.
 *
 * https://react.dev/reference/react/useState#avoiding-recreating-the-initial-state
 */
export function usePushEnv(env?: PushEnv): PushEnv {
  const [pushEnv] = useState<PushEnv>(() => env ?? defaultPushEnv());
  return pushEnv;
}
