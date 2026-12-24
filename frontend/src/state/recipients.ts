import { type NestOut, patchPhone, type PersonOut, type PhoneOut, type StateOut } from "../api/generated";
import { isLastRecipientInService } from "./babyphone.ts";

/** What turning the alerts on for several devices came to: how many were asked, and the failures of those that failed. */
export type BatchResult = { total: number; failures: unknown[] };

/**
 * Turns the alerts on for each device of `ids`, all together (`PATCH /api/phones/{id}`): a device that fails does not
 * stop the others. With no device there is nothing to ask, and nothing to report. When every device fails, that is the
 * failure of the whole: the first one is thrown (it says what happened); a partial failure is given back, for the
 * screen to report it.
 */
export async function turnAlertsOn(ids: number[]): Promise<BatchResult> {
  if (ids.length === 0) {
    return { total: 0, failures: [] };
  }
  const results = await Promise.allSettled(
    ids.map((id) => patchPhone({ path: { phone_id: id }, body: { receives_alerts: true }, throwOnError: true })),
  );
  const failures = results.flatMap((result) => (result.status === "rejected" ? [result.reason as unknown] : []));
  if (failures.length === ids.length) {
    throw failures[0];
  }
  return { total: ids.length, failures };
}

/** The devices of one person; `person` is `null` while the nest does not say who has them. */
export type DeviceGroup = { person: PersonOut | null; devices: PhoneOut[] };

/** The devices grouped by person, the person who calls first and their calling device at the top. */
export function devicesByPerson(devices: PhoneOut[], nest: NestOut | undefined): DeviceGroup[] {
  const people = [...(nest?.people ?? [])].sort(
    (a, b) => Number(b.id === nest?.person_id) - Number(a.id === nest?.person_id),
  );
  const groups: DeviceGroup[] = people.map((person) => ({
    person,
    devices: devices
      .filter((device) => device.person_id === person.id)
      .sort((a, b) => Number(b.id === nest?.phone_id) - Number(a.id === nest?.phone_id)),
  }));
  // The stream may bring a new person before the nest is read again.
  groups.push({
    person: null,
    devices: devices.filter((device) => !people.some((person) => person.id === device.person_id)),
  });
  return groups.filter((group) => group.devices.length > 0);
}

/** Why a device cannot be removed, in the order the babyphone refuses, or `null`. */
export function removalBlock(
  state: StateOut,
  device: PhoneOut,
  nest: NestOut,
): "last_admin_device" | "last_recipient" | null {
  const isAdmins = nest.people.some((person) => person.id === device.person_id && person.is_admin);
  if (isAdmins && state.recipients.filter((other) => other.person_id === device.person_id).length === 1) {
    return "last_admin_device";
  }
  return isLastRecipientInService(state, device.id) ? "last_recipient" : null;
}
