import { beforeEach, describe, expect, it } from "vitest";

import { isOwnModeChange, noteOwnModeAction, OWN_ACTION_MS, resetOwnModeActionsForTests } from "./ownActions.ts";

beforeEach(() => {
  resetOwnModeActionsForTests();
});

describe("own mode actions", () => {
  it("own for 5 s, then not", () => {
    // GIVEN this device launched a mode at t = 10 000 ms
    noteOwnModeAction(10_000);

    // THEN a change of the mode is its own at that moment and until the end of the 5 s, and not after
    expect(OWN_ACTION_MS).toBe(5_000);
    expect(isOwnModeChange(10_000)).toBe(true);
    expect(isOwnModeChange(10_000 + OWN_ACTION_MS - 1)).toBe(true);
    expect(isOwnModeChange(10_000 + OWN_ACTION_MS)).toBe(false);
    expect(isOwnModeChange(10_000 + 60_000)).toBe(false);
  });

  it("is not own when this device did nothing", () => {
    // GIVEN this device launched nothing
    // THEN a change of the mode comes from elsewhere
    expect(isOwnModeChange(10_000)).toBe(false);
  });

  it("a new action opens the window again", () => {
    // GIVEN a first action, then a second one 4 s later
    noteOwnModeAction(10_000);
    noteOwnModeAction(14_000);

    // THEN the window runs from the second action
    expect(isOwnModeChange(18_999)).toBe(true);
    expect(isOwnModeChange(19_000)).toBe(false);
  });

  it("is not own before the action (a clock that was set back)", () => {
    // GIVEN an action at t = 10 000 ms
    noteOwnModeAction(10_000);

    // THEN an instant before it is not covered
    expect(isOwnModeChange(9_999)).toBe(false);
  });
});
