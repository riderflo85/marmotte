import { describe, expect, it } from "vitest";

import { makePhone, makeState } from "../test/stateFixture.ts";
import {
  formatDuration,
  hasValidRecipient,
  isInService,
  isLastRecipientInService,
  modeTitle,
  remainingSeconds,
} from "./babyphone.ts";

describe("isInService", () => {
  it("starting with a service is in service", () => {
    // GIVEN a babyphone that starts again with a sieste launched before the reboot
    const state = makeState({ mode: "starting", service: "sieste" });

    // WHEN we ask whether it is in service
    // THEN it is: the service counts, not the mode
    expect(isInService(state)).toBe(true);
  });

  it("setup without service is not in service", () => {
    // GIVEN a babyphone in the setup, nothing launched
    const state = makeState({ mode: "setup", service: "none" });

    // WHEN we ask whether it is in service
    // THEN it is not
    expect(isInService(state)).toBe(false);
  });

  it("countdown is in service", () => {
    // GIVEN a babyphone in the countdown of a sieste
    const state = makeState({ mode: "countdown", service: "sieste", countdown_remaining_s: 20 });

    // WHEN we ask whether it is in service
    // THEN it is
    expect(isInService(state)).toBe(true);
  });

  it("silent surveillance is in service", () => {
    // GIVEN a babyphone in the silent surveillance
    const state = makeState({ mode: "silent", service: "silent" });

    // WHEN we ask whether it is in service
    // THEN it is
    expect(isInService(state)).toBe(true);
  });
});

describe("remainingSeconds", () => {
  it("counts down from the time of reception", () => {
    // GIVEN a duration of 90 s received at 1000 ms
    // WHEN 30 s have passed
    const remaining = remainingSeconds(90, 1_000, 31_000);

    // THEN 60 s remain
    expect(remaining).toBe(60);
  });

  it("rounds up", () => {
    // GIVEN a duration of 10 s received at 0 ms
    // WHEN 2.6 s have passed
    const remaining = remainingSeconds(10, 0, 2_600);

    // THEN 8 s remain (7.4 rounded up, not to the nearest)
    expect(remaining).toBe(8);
  });

  it("remaining never goes below zero", () => {
    // GIVEN a duration of 5 s received at 0 ms
    // WHEN 12 s have passed
    const remaining = remainingSeconds(5, 0, 12_000);

    // THEN nothing remains, not a negative number
    expect(remaining).toBe(0);
  });

  it("never exceeds the duration received if the clock goes back", () => {
    // GIVEN a duration of 30 s received at 10 000 ms
    // WHEN the clock of the phone is set back by 4 s
    const remaining = remainingSeconds(30, 10_000, 6_000);

    // THEN 30 s remain, not more
    expect(remaining).toBe(30);
  });

  it("rounds a fraction received up, and never exceeds it rounded up", () => {
    // GIVEN a duration with a fraction (the babyphone sends floats), received at 10 000 ms
    // WHEN no time has passed, or the clock of the phone was set back
    // THEN the duration rounded up remains
    expect(remainingSeconds(29.4, 10_000, 10_000)).toBe(30);
    expect(remainingSeconds(29.4, 10_000, 6_000)).toBe(30);

    // WHEN 9.5 s have passed
    // THEN 20 s remain (19.9 rounded up)
    expect(remainingSeconds(29.4, 10_000, 19_500)).toBe(20);
  });

  it("gives null for no duration", () => {
    // GIVEN no countdown
    // WHEN its remaining time is asked
    // THEN there is none
    expect(remainingSeconds(null, 0, 5_000)).toBeNull();
  });
});

describe("formatDuration", () => {
  it.each([
    [0, "0 s"],
    [45, "45 s"],
    [59, "59 s"],
    [60, "1 min"],
    [90, "1 min 30"],
    [125, "2 min 5"],
    [120, "2 min"],
    [3599, "59 min 59"],
    [3600, "1 h"],
    [3659, "1 h"],
    [3660, "1 h 01"],
    [29_100, "8 h 05"],
    [28_800, "8 h"],
    [37_800, "10 h 30"],
    [90_000, "25 h"],
  ])("writes %i s as « %s »", (seconds, text) => {
    // GIVEN a number of seconds
    // WHEN it is written
    // THEN it reads as the text
    expect(formatDuration(seconds)).toBe(text);
  });
});

describe("modeTitle", () => {
  it("shows the time left of the start-up", () => {
    // GIVEN a babyphone that starts, 90 s from being ready
    const state = makeState({ mode: "starting", startup_remaining_s: 90 });

    // WHEN its title is asked
    // THEN it says how long is left
    expect(modeTitle(state, null, 90)).toBe("Démarrage… encore 1 min 30");
  });

  it("shows no time when the start-up has none left", () => {
    // GIVEN a babyphone that starts, with the time shown counted down to 0 while the next message is awaited
    const state = makeState({ mode: "starting", startup_remaining_s: 3 });

    // WHEN its title is asked
    // THEN it does not say « encore 0 s »
    expect(modeTitle(state, null, 0)).toBe("Démarrage…");
  });

  it("shows no time while the start-up has none", () => {
    // GIVEN a babyphone that starts, with no time to give
    const state = makeState({ mode: "starting" });

    // WHEN its title is asked
    // THEN it says it starts
    expect(modeTitle(state, null, null)).toBe("Démarrage…");
  });

  it("names the setup", () => {
    expect(modeTitle(makeState({ mode: "setup" }), null, null)).toBe("Mise en place");
  });

  it("shows the time left of the countdown", () => {
    // GIVEN a countdown with 25 s left
    const state = makeState({ mode: "countdown", service: "sieste", countdown_remaining_s: 30 });

    // WHEN its title is asked with the time that is left now
    // THEN it says how long until the sieste
    expect(modeTitle(state, 25, null)).toBe("Sieste dans 25 s");
  });

  it("shows no time when the countdown has none left", () => {
    // GIVEN a countdown counted down to 0 while the next message is awaited
    const state = makeState({ mode: "countdown", service: "sieste", countdown_remaining_s: 3 });

    // WHEN its title is asked
    // THEN it does not say « dans 0 s »
    expect(modeTitle(state, 0, null)).toBe("Sieste");
  });

  it("names the sieste", () => {
    expect(modeTitle(makeState({ mode: "sieste", service: "sieste" }), null, null)).toBe("Sieste");
  });

  it("names the silent surveillance", () => {
    expect(modeTitle(makeState({ mode: "silent", service: "silent" }), null, null)).toBe("Surveillance silencieuse");
  });

  it("names the maintenance", () => {
    expect(modeTitle(makeState({ mode: "maintenance" }), null, null)).toBe("Maintenance");
  });
});

describe("hasValidRecipient", () => {
  it("is false with no recipient", () => {
    // GIVEN no phone at all, and a phone that does not receive the alerts
    // THEN there is no valid recipient
    expect(hasValidRecipient(makeState({ recipients: [] }))).toBe(false);
    expect(hasValidRecipient(makeState({ recipients: [makePhone({ receives_alerts: false })] }))).toBe(false);
  });

  it("is false with a recipient whose subscription is invalid", () => {
    // GIVEN a phone that receives the alerts, with an invalid subscription
    const state = makeState({ recipients: [makePhone({ subscription_valid: false })] });

    // THEN there is no valid recipient
    expect(hasValidRecipient(state)).toBe(false);
  });

  it("is true with a recipient whose subscription is valid", () => {
    // GIVEN an invalid recipient and a valid one
    const state = makeState({
      recipients: [makePhone({ id: 1, subscription_valid: false }), makePhone({ id: 2 })],
    });

    // THEN there is a valid recipient
    expect(hasValidRecipient(state)).toBe(true);
  });
});

describe("isLastRecipientInService", () => {
  it("is true for the only recipient while in service", () => {
    // GIVEN a babyphone in service, and one phone that receives the alerts
    const state = makeState({
      service: "sieste",
      recipients: [makePhone({ id: 1 }), makePhone({ id: 2, receives_alerts: false })],
    });

    // THEN phone 1 is the last recipient
    expect(isLastRecipientInService(state, 1)).toBe(true);
  });

  it("is false out of service", () => {
    // GIVEN a babyphone with no service, and one phone that receives the alerts
    const state = makeState({ service: "none", recipients: [makePhone({ id: 1 })] });

    // THEN the phone may stop receiving them
    expect(isLastRecipientInService(state, 1)).toBe(false);
  });

  it("is true while the only other recipient has an invalid subscription, and false for that one", () => {
    // GIVEN a babyphone in service, and a second recipient that cannot be reached
    const state = makeState({
      service: "silent",
      recipients: [makePhone({ id: 1 }), makePhone({ id: 2, subscription_valid: false })],
    });

    // THEN phone 1 is the last one that can be reached, and phone 2 takes nothing away by leaving
    expect(isLastRecipientInService(state, 1)).toBe(true);
    expect(isLastRecipientInService(state, 2)).toBe(false);
  });

  it("is false for a phone that does not receive the alerts", () => {
    // GIVEN a babyphone in service, where phone 1 receives the alerts and phone 2 does not
    const state = makeState({
      service: "sieste",
      recipients: [makePhone({ id: 1 }), makePhone({ id: 2, receives_alerts: false })],
    });

    // THEN phone 2 has nothing to stop
    expect(isLastRecipientInService(state, 2)).toBe(false);
  });

  it("is false for a phone the babyphone does not know", () => {
    // GIVEN a babyphone in service with one recipient
    const state = makeState({ service: "sieste", recipients: [makePhone({ id: 1 })] });

    // THEN an unknown phone is not the last recipient
    expect(isLastRecipientInService(state, 99)).toBe(false);
  });
});
