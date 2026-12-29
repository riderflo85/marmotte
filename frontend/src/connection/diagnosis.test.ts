import { describe, expect, it } from "vitest";

import { formatDuration } from "../state/babyphone.ts";
import {
  ALARM_MESSAGE,
  diagnose,
  DURABLE_CUT_MS,
  durableCutMessage,
  isDurableCut,
  isLiveProblem,
  problemMessage,
  type Problem,
} from "./diagnosis.ts";

/** A connection with nothing wrong. */
const HEALTHY = { online: true, babyphoneSilent: false, liveTrouble: "none" } as const;

describe("diagnose", () => {
  it("offline wins over everything", () => {
    // GIVEN a device without a network, with a silent babyphone and a broken live
    const input = { online: false, babyphoneSilent: true, liveTrouble: "broken" } as const;

    // WHEN the cause is looked for
    // THEN it is the device
    expect(diagnose(input)).toBe("device-offline");
  });

  it("a silent babyphone wins over the live", () => {
    // GIVEN a device on the network, a silent babyphone and a frozen live
    const input = { online: true, babyphoneSilent: true, liveTrouble: "frozen" } as const;

    // WHEN the cause is looked for
    // THEN it is the babyphone
    expect(diagnose(input)).toBe("babyphone-silent");
  });

  it("a broken live with a live stream is the live", () => {
    // GIVEN a babyphone that answers and a live that does not come
    // WHEN the cause is looked for
    // THEN it is the live
    expect(diagnose({ ...HEALTHY, liveTrouble: "broken" })).toBe("live-broken");
  });

  it("frozen image", () => {
    // GIVEN a babyphone that answers and an image that stopped
    // WHEN the cause is looked for
    // THEN it is the image
    expect(diagnose({ ...HEALTHY, liveTrouble: "frozen" })).toBe("image-frozen");
  });

  it("nothing wrong gives null", () => {
    // GIVEN a device on the network, a babyphone that answers and a live that plays
    // WHEN the cause is looked for
    // THEN there is none
    expect(diagnose(HEALTHY)).toBeNull();
  });
});

describe("problemMessage", () => {
  it("every problem has a message", () => {
    // GIVEN the four causes
    const expected: Record<Problem, { title: string; detail: string }> = {
      "device-offline": { title: "Cet appareil n'a plus de réseau.", detail: "Vérifie son Wi-Fi." },
      "babyphone-silent": {
        title: "Le babyphone ne répond pas.",
        detail: "Es-tu sur le même Wi-Fi que lui ? Est-il branché ?",
      },
      "live-broken": {
        title: "Le live est en panne sur le babyphone, nouvel essai…",
        detail: "Les alertes continuent.",
      },
      "image-frozen": { title: "Image figée, reconnexion…", detail: "" },
    };

    // WHEN each one is written for the screen
    // THEN it has its title and its detail (the record above has a key per problem: `tsc` refuses a missing one)
    for (const [problem, message] of Object.entries(expected)) {
      expect(problemMessage(problem as Problem, true)).toEqual(message);
    }
  });

  it("the strong warning and the alarm have their texts", () => {
    // GIVEN the messages that do not come from `diagnose`
    // THEN the live that does not come back says that the alerts go on, and the alarm says since when
    expect(durableCutMessage(true)).toEqual({ title: "Le live ne revient pas.", detail: "Les alertes continuent." });
    expect(ALARM_MESSAGE).toBe("Le babyphone ne répond plus depuis 2 min.");
  });

  it("says nothing about the alerts unless they go on", () => {
    // GIVEN alerts that do not go on
    // WHEN the causes that would say they go on are written
    // THEN they keep their title and say nothing about the alerts
    expect(problemMessage("live-broken", false)).toEqual({
      title: "Le live est en panne sur le babyphone, nouvel essai…",
      detail: "",
    });
    expect(durableCutMessage(false)).toEqual({ title: "Le live ne revient pas.", detail: "" });
  });

  it("the alarm names the same delay as the durable cut", () => {
    // GIVEN the delay after which a cut is durable
    // WHEN the alarm message is read
    // THEN it names that delay, written as the screens write durations
    expect(ALARM_MESSAGE).toContain(formatDuration(DURABLE_CUT_MS / 1000));
  });
});

describe("isDurableCut", () => {
  it("a cut becomes durable at 120 s", () => {
    // GIVEN a cut that began at a known instant
    const since = 1_000_000;

    // THEN it is not durable a millisecond before 120 s, and is at 120 s
    expect(DURABLE_CUT_MS).toBe(120_000);
    expect(isDurableCut(since, since + DURABLE_CUT_MS - 1)).toBe(false);
    expect(isDurableCut(since, since + DURABLE_CUT_MS)).toBe(true);
    expect(isDurableCut(since, since + DURABLE_CUT_MS + 60_000)).toBe(true);
  });

  it("no cut is never durable", () => {
    // GIVEN no cut at all
    // THEN it is not durable, whatever the time
    expect(isDurableCut(null, 10 * DURABLE_CUT_MS)).toBe(false);
  });
});

describe("isLiveProblem", () => {
  it.each([
    ["device-offline", false],
    ["babyphone-silent", false],
    ["live-broken", true],
    ["image-frozen", true],
  ] as const)("tells whether %s lies in the live", (problem, expected) => {
    // GIVEN a cause
    // WHEN asked whether the live is what is wrong
    // THEN only a live that does not come, or an image that stopped, says yes
    expect(isLiveProblem(problem)).toBe(expected);
  });
});
