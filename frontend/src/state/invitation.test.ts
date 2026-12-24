import { describe, expect, it } from "vitest";

import { makePhone } from "../test/stateFixture.ts";
import { codeText, isVoid, joinedDevice, type Target } from "./invitation.ts";

const MINE = makePhone({ id: 1, name: "iPhone", person_id: 1 });
const THEIRS = makePhone({ id: 2, name: "Tablette", person_id: 2 });

function target(overrides: Partial<Target> = {}): Target {
  return { personId: 2, replacesId: null, deviceIds: [1, 2], personIds: [1, 2], ...overrides };
}

describe("joinedDevice", () => {
  it("is a new device of the invited person", () => {
    // GIVEN a new device of that person, and one of somebody else
    const other = makePhone({ id: 3, person_id: 1 });
    const joined = makePhone({ id: 4, person_id: 2 });

    // WHEN, THEN
    expect(joinedDevice(target(), [MINE, THEIRS, other])).toBeUndefined();
    expect(joinedDevice(target(), [MINE, THEIRS, other, joined])).toBe(joined);
  });

  it("is a device of a person nobody had, for a new name", () => {
    // GIVEN
    const another = makePhone({ id: 3, person_id: 2 });
    const joined = makePhone({ id: 4, person_id: 7 });

    // WHEN, THEN
    expect(joinedDevice(target({ personId: null }), [MINE, THEIRS, another])).toBeUndefined();
    expect(joinedDevice(target({ personId: null }), [MINE, THEIRS, joined])).toBe(joined);
  });

  it("sees a replacement, where the number of devices does not grow", () => {
    // GIVEN the invitation replaces the tablet
    const joined = makePhone({ id: 3, person_id: 2 });

    // WHEN, THEN the old one must be gone
    expect(joinedDevice(target({ replacesId: 2 }), [MINE, joined])).toBe(joined);
    expect(joinedDevice(target({ replacesId: 2 }), [MINE, THEIRS, joined])).toBeUndefined();
  });

  it("is nobody when a device only left", () => {
    expect(joinedDevice(target({ replacesId: 2 }), [MINE])).toBeUndefined();
  });
});

describe("isVoid", () => {
  it("is for an invited person whose devices all left", () => {
    expect(isVoid(target(), [MINE])).toBe(true);
  });

  it("is not for a person who had no device yet when the invitation was asked", () => {
    // GIVEN they have just joined: the nest knows them, the state has not brought their device
    const asked = target({ personId: 3 });

    // WHEN, THEN
    expect(isVoid(asked, [MINE, THEIRS])).toBe(false);
  });
});

describe("codeText", () => {
  it("cuts the code in two, to be read aloud", () => {
    expect(codeText("ABC234")).toBe("ABC 234");
  });
});
