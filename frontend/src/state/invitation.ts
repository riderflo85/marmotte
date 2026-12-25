/*
 * What the app can tell of an invitation it asked (no React).
 */
import type { PhoneOut } from "../api/generated";

/** Who was invited, and the devices of the state when the invitation was asked. */
export type Target = {
  /** The person who gets the new device, `null` for a new one. */
  personId: number | null;
  /** The device that the new one replaces, or `null`. */
  replacesId: number | null;
  deviceIds: number[];
  personIds: number[];
};

/**
 * The device that this invitation let in, as far as the devices tell: one that was not there, of the invited person (of
 * a person nobody had, for a new name), and the replaced one gone. The number of devices says nothing: a replacement
 * does not grow it. Two invitations of a new person at the same time cannot be told apart.
 */
export function joinedDevice(target: Target, devices: PhoneOut[]): PhoneOut | undefined {
  if (devices.some((device) => device.id === target.replacesId)) {
    return undefined;
  }
  return devices.find(
    (device) =>
      !target.deviceIds.includes(device.id) &&
      (target.personId === null ? !target.personIds.includes(device.person_id) : device.person_id === target.personId),
  );
}

/**
 * Whether the babyphone cannot honour this invitation any more: the device to replace is gone, or the invited person has
 * left: they had a device when it was asked, and have none. Without one then, they have only just joined and the state
 * is behind. Ask only once `joinedDevice` found nobody: a replacement removes the old device too.
 */
export function isVoid(target: Target, devices: PhoneOut[]): boolean {
  const replacedGone = target.replacesId !== null && !devices.some((device) => device.id === target.replacesId);
  const personLeft =
    target.personId !== null &&
    target.personIds.includes(target.personId) &&
    !devices.some((device) => device.person_id === target.personId);
  return replacedGone || personLeft;
}

/** An invitation code as it is read aloud: « ABC 234 ». */
export function codeText(code: string): string {
  return `${code.slice(0, 3)} ${code.slice(3)}`;
}
