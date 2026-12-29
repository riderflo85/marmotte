import { describe, expect, it } from "vitest";

import { type DeepPartial, makePhone, makeState } from "../test/stateFixture.ts";
import type { StateOut } from "../api/generated";
import { alertsCut, alertsGoOn, failureWarnings } from "./failures.ts";

const CANNOT_LEAVE = "Les alertes ne peuvent pas partir";
const MISSED = "Des pleurs peuvent être manqués";
const SENDING = "Envoi des notifications en panne";

/** A state whose alerts have a phone to reach: `overrides` change what the test needs. */
function armed(overrides: DeepPartial<StateOut> = {}): StateOut {
  return makeState({ recipients: [makePhone()], ...overrides });
}

describe("failureWarnings", () => {
  it("says nothing when nothing is failing", () => {
    // GIVEN / WHEN / THEN
    expect(failureWarnings(armed())).toEqual([]);
  });

  it.each<[string, DeepPartial<StateOut>, string, string, string]>([
    ["a silent micro", { mic: { status: "silent" } }, "mic", CANNOT_LEAVE, "Le micro est en panne."],
    ["a failed test", { mic: { status: "test_failed" } }, "mic", CANNOT_LEAVE, "Le micro est en panne."],
    ["a failed micro", { mic: { warning: "failed" } }, "mic", CANNOT_LEAVE, "Le micro est en panne."],
    ["an unstable micro", { mic: { warning: "unstable" } }, "mic", MISSED, "Le micro s'arrête souvent."],
    [
      "a failed detection",
      { detection: { warning: "failed" } },
      "detection",
      CANNOT_LEAVE,
      "La détection est en panne.",
    ],
    [
      "an unstable detection",
      { detection: { warning: "unstable" } },
      "detection",
      MISSED,
      "La détection s'arrête souvent.",
    ],
    [
      "no internet",
      { network: { internet_lost: true } },
      "internet",
      "Aucune alerte ne peut partir",
      "Le babyphone n'a pas internet.",
    ],
    [
      "a failed sending",
      { sending: { warning: "failed" } },
      "sending",
      SENDING,
      "Pendant une Sieste, les alertes de pleur passent par le service de secours.",
    ],
    [
      "an unstable sending",
      { sending: { warning: "unstable" } },
      "sending",
      "Envoi des notifications instable",
      "Pendant une Sieste, les alertes de pleur passent par le service de secours.",
    ],
  ])("warns about %s", (_case, overrides, id, title, detail) => {
    // GIVEN / WHEN / THEN
    expect(failureWarnings(armed(overrides))).toEqual([{ id, title, detail }]);
  });

  it.each(["silent", "setup", "countdown", "sieste"] as const)(
    "says what stands in for the sending in every mode: %s",
    (mode) => {
      // GIVEN a failed sending and nothing else
      const [sending] = failureWarnings(armed({ mode, sending: { warning: "failed" } }));

      // THEN
      expect(sending?.detail).toBe("Pendant une Sieste, les alertes de pleur passent par le service de secours.");
    },
  );

  it("says that nothing leaves when the sending fails and the alerts are cut", () => {
    // GIVEN a failed sending on the setup Wi-Fi, which has no warning of its own here
    const state = armed({ sending: { warning: "failed" }, network: { link: "setup" } });

    // WHEN / THEN
    expect(failureWarnings(state)).toEqual([{ id: "sending", title: SENDING, detail: "Les alertes ne partent plus." }]);
  });

  it.each(["failed", "unstable"] as const)("says that nothing leaves with no phone to reach: %s", (warning) => {
    // GIVEN no recipient
    const [sending] = failureWarnings(makeState({ sending: { warning } }));

    // THEN
    expect(sending?.detail).toBe("Les alertes ne partent plus.");
  });

  it("gives the gravest first", () => {
    // GIVEN everything failing at once
    const state = armed({
      mic: { warning: "failed" },
      detection: { warning: "failed" },
      network: { internet_lost: true },
      sending: { warning: "failed" },
    });

    // WHEN / THEN
    expect(failureWarnings(state).map((warning) => warning.id)).toEqual(["mic", "detection", "internet", "sending"]);
  });

  it("puts the internet before what is only unstable, the micro before the detection", () => {
    // GIVEN
    const state = armed({
      mic: { warning: "unstable" },
      detection: { warning: "unstable" },
      network: { internet_lost: true },
      sending: { warning: "unstable" },
    });

    // WHEN / THEN
    expect(failureWarnings(state).map((warning) => warning.id)).toEqual(["internet", "mic", "detection", "sending"]);
  });

  it("warns once about a micro that is failed now and was unstable", () => {
    // GIVEN
    const warnings = failureWarnings(armed({ mic: { status: "silent", warning: "unstable" } }));

    // THEN
    expect(warnings).toEqual([{ id: "mic", title: CANNOT_LEAVE, detail: "Le micro est en panne." }]);
  });
});

describe("alertsCut", () => {
  it.each<[string, DeepPartial<StateOut>, boolean]>([
    ["nothing failing", {}, false],
    ["a detection stopped, not yet announced", { detection: { status: "failed" } }, true],
    ["a failed detection", { detection: { warning: "failed" } }, true],
    ["a silent micro", { mic: { status: "silent" } }, true],
    ["a failed test of the micro", { mic: { status: "test_failed" } }, true],
    ["a failed micro", { mic: { warning: "failed" } }, true],
    ["no internet", { network: { internet_lost: true } }, true],
    ["the setup Wi-Fi", { network: { link: "setup" } }, true],
    ["an unstable detection", { detection: { warning: "unstable" } }, false],
    ["an unstable micro", { mic: { warning: "unstable" } }, false],
    ["a failed sending alone", { sending: { status: "failed", warning: "failed" } }, false],
    ["a failed camera", { camera: { status: "failed" } }, false],
    ["a detection not known yet", { detection: { status: "unknown" } }, false],
    ["no recipient", { recipients: [] }, true],
    ["an invalid subscription", { recipients: [makePhone({ subscription_valid: false })] }, true],
    ["a phone that receives no alert", { recipients: [makePhone({ receives_alerts: false })] }, true],
  ])("with %s: %j -> %s", (_case, overrides, cut) => {
    // GIVEN / WHEN / THEN
    expect(alertsCut(armed(overrides))).toBe(cut);
  });
});

describe("alertsGoOn", () => {
  it.each([
    ["starting", false],
    ["setup", false],
    ["countdown", false],
    ["sieste", true],
    ["silent", false],
    ["maintenance", false],
  ] as const)("in the mode %s: %s", (mode, goOn) => {
    // GIVEN / WHEN / THEN
    expect(alertsGoOn(armed({ mode }))).toBe(goOn);
  });

  it.each<[string, DeepPartial<StateOut>]>([
    ["no recipient", { recipients: [] }],
    ["an invalid subscription", { recipients: [makePhone({ subscription_valid: false })] }],
    ["a failed detection", { detection: { status: "failed" } }],
  ])("is false in a Sieste with %s", (_case, overrides) => {
    // GIVEN / WHEN / THEN
    expect(alertsGoOn(armed({ mode: "sieste", ...overrides }))).toBe(false);
  });
});
