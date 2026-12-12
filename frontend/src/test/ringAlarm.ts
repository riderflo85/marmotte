import { act } from "@testing-library/react";
import { onTestFinished, vi } from "vitest";

import { alarm, alarmPlayer } from "../services.ts";

/**
 * Makes the alarm of the app ring (the babyphone has been silent for longer than 2 min, in service), without a sound,
 * and puts it back at the end of the test. `unlocked` says whether the browser lets the player make a sound.
 */
export function ringAlarm(unlocked: boolean): void {
  vi.spyOn(alarmPlayer, "start").mockImplementation(() => {});
  vi.spyOn(alarmPlayer, "stop").mockImplementation(() => {});
  vi.spyOn(alarmPlayer, "isUnlocked").mockReturnValue(unlocked);
  const input = {
    reachedSinceOpening: true,
    maintenanceAtLastContact: false,
    visible: true,
    visibleSince: 0,
  };
  act(() => {
    alarm.update({ ...input, lastContactAt: 1, inServiceAtLastContact: true });
  });
  onTestFinished(() => {
    // The babyphone "speaks again" (another last contact) out of service: the alarm is armed again and quiet.
    alarm.update({ ...input, lastContactAt: 2, inServiceAtLastContact: false });
  });
}
