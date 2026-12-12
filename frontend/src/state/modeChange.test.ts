import { describe, expect, it } from "vitest";

import type { StateOut } from "../api/generated";
import { makeState } from "../test/stateFixture.ts";
import { modeChangeText } from "./modeChange.ts";

/** A state of the babyphone with the given service (the mode follows it as it does in the babyphone). */
function withService(service: StateOut["service"]): StateOut {
  return makeState({
    service,
    mode: service === "none" ? "setup" : service === "sieste" ? "sieste" : "silent",
  });
}

describe("modeChangeText", () => {
  it.each([
    ["none", "sieste", "Sieste lancée"],
    ["none", "silent", "Surveillance lancée"],
    ["sieste", "none", "Sieste terminée"],
    ["silent", "none", "Surveillance terminée"],
    ["silent", "sieste", "Sieste lancée"],
    ["sieste", "silent", "Surveillance lancée"],
  ] as const)("%s to %s says « %s »", (before, after, text) => {
    // GIVEN two states that differ by their service
    // WHEN the change is described
    // THEN the text says what was launched or ended
    expect(modeChangeText(withService(before), withService(after))).toBe(text);
  });

  it.each(["none", "sieste", "silent"] as const)("the same service (%s) is no change", (service) => {
    // GIVEN two states with the same service
    // WHEN the change is described
    // THEN there is nothing to say
    expect(modeChangeText(withService(service), withService(service))).toBeNull();
  });

  it("the countdown ending is no change: the service is the same", () => {
    // GIVEN the babyphone that goes from the countdown to the sieste (same service)
    const countdown = makeState({ mode: "countdown", service: "sieste", countdown_remaining_s: 1 });
    const sieste = makeState({ mode: "sieste", service: "sieste" });

    // WHEN the change is described
    // THEN there is nothing to say: nobody launched or ended anything
    expect(modeChangeText(countdown, sieste)).toBeNull();
  });

  it("a restart that keeps the service is no change", () => {
    // GIVEN a babyphone in the sieste that restarts (the mode is `starting`, the service is kept)
    const running = makeState({ mode: "sieste", service: "sieste" });
    const starting = makeState({ mode: "starting", service: "sieste", startup_remaining_s: 100 });

    // WHEN the change is described
    // THEN there is nothing to say
    expect(modeChangeText(running, starting)).toBeNull();
  });
});
