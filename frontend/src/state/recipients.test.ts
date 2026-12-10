import { describe, expect, it } from "vitest";

import { useFakeApi } from "../test/fakeApi.ts";
import { turnAlertsOn } from "./recipients.ts";

describe("turnAlertsOn", () => {
  it("does nothing for no device, and sends no request", async () => {
    // GIVEN a babyphone with no route at all (a request would fail the test)
    useFakeApi({});

    // WHEN the alerts are turned on for no device
    // THEN it ends with nothing to report, and nothing was thrown
    await expect(turnAlertsOn([])).resolves.toEqual({ total: 0, failures: [] });
  });

  it("asks the babyphone for each device, with the alerts on", async () => {
    // GIVEN a babyphone that records the bodies it gets
    const bodies: Record<string, unknown> = {};
    const record = (id: number) => async (request: Request) => {
      bodies[`phone ${id}`] = await request.json();
      return Response.json({ id });
    };
    useFakeApi({ "PATCH /api/phones/2": record(2), "PATCH /api/phones/3": record(3) });

    // WHEN the alerts are turned on for two devices
    const result = await turnAlertsOn([2, 3]);

    // THEN both were asked, and nothing failed
    expect(result).toEqual({ total: 2, failures: [] });
    expect(bodies).toEqual({ "phone 2": { receives_alerts: true }, "phone 3": { receives_alerts: true } });
  });

  it("a device that fails does not stop the others, and the failure is given back", async () => {
    // GIVEN a babyphone that refuses one of two devices
    useFakeApi({
      "PATCH /api/phones/2": { body: { id: 2 } },
      "PATCH /api/phones/3": { status: 404, body: { detail: "Not found.", code: "not_found" } },
    });

    // WHEN the alerts are turned on for both
    const result = await turnAlertsOn([2, 3]);

    // THEN one went through, and the failure of the other is given back
    expect(result.total).toBe(2);
    expect(result.failures).toHaveLength(1);
    expect(result.failures[0]).toMatchObject({ status: 404, code: "not_found" });
  });

  it("throws the first failure when every device failed", async () => {
    // GIVEN a babyphone that refuses both devices
    useFakeApi({
      "PATCH /api/phones/2": { status: 404, body: { detail: "Not found.", code: "not_found" } },
      "PATCH /api/phones/3": { status: 404, body: { detail: "Not found.", code: "not_found" } },
    });

    // WHEN the alerts are turned on for both
    // THEN the whole fails, with the refusal
    await expect(turnAlertsOn([2, 3])).rejects.toMatchObject({ status: 404, code: "not_found" });
  });
});
