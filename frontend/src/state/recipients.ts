import { patchPhone } from "../api/generated";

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
