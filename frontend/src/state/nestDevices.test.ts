import { describe, expect, it } from "vitest";

import { makeNest, makePhone, makeState } from "../test/stateFixture.ts";
import { devicesByPerson, removalBlock } from "./recipients.ts";

const PEOPLE = [
  { id: 1, name: "Parent A", is_admin: true },
  { id: 2, name: "Parent B", is_admin: false },
];
const A = makePhone({ id: 1, person_id: 1 });
const B = makePhone({ id: 2, person_id: 2 });
const B2 = makePhone({ id: 3, person_id: 2 });

describe("devicesByPerson", () => {
  it("groups the devices by person, the one who calls first", () => {
    // GIVEN the device that calls is of Parent B
    const nest = makeNest({ people: PEOPLE, phone_id: 3, person_id: 2 });

    // WHEN
    const groups = devicesByPerson([A, B, B2], nest);

    // THEN their devices first, this one at the top
    expect(groups.map((group) => [group.person?.name, group.devices.map((device) => device.id)])).toEqual([
      ["Parent B", [3, 2]],
      ["Parent A", [1]],
    ]);
  });

  it("keeps every device while the nest is not read, or does not know its person yet", () => {
    expect(devicesByPerson([A, B], undefined)).toEqual([{ person: null, devices: [A, B] }]);
    const late = makePhone({ id: 9, person_id: 9 });
    const groups = devicesByPerson([late, A], makeNest({ people: PEOPLE }));
    expect(groups.map((group) => group.devices)).toEqual([[A], [late]]);
  });
});

describe("removalBlock", () => {
  const nest = makeNest({ people: PEOPLE });

  it("keeps the last device of the super admin", () => {
    expect(removalBlock(makeState({ recipients: [A, B] }), A, nest)).toBe("last_admin_device");
    const other = makePhone({ id: 4, person_id: 1 });
    expect(removalBlock(makeState({ recipients: [A, other] }), A, nest)).toBeNull();
  });

  it("keeps the last recipient in service", () => {
    const muted = makePhone({ id: 1, person_id: 1, receives_alerts: false });
    const running = makeState({ mode: "sieste", service: "sieste", recipients: [muted, B] });
    expect(removalBlock(running, B, nest)).toBe("last_recipient");
    expect(removalBlock(makeState({ recipients: [muted, B] }), B, nest)).toBeNull();
  });
});
