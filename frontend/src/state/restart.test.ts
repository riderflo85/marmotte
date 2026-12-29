import { describe, expect, it } from "vitest";

import type { Mode } from "../api/generated";
import { followRestart, RESTART_MAX_MS, type RestartWatch, watchRestart } from "./restart.ts";
import type { StreamStatus } from "./stateStream.ts";

/** Follows a restart asked at 0 through `steps`, one a second; `null` once it is over. */
function follow(mode: Mode, steps: [Mode, StreamStatus][]): RestartWatch | null {
  let watch: RestartWatch | null = watchRestart(0, mode, "live");
  steps.forEach(([nextMode, status], index) => {
    watch = watch && followRestart(watch, (index + 1) * 1000, nextMode, status);
  });
  return watch;
}

describe("followRestart", () => {
  it("lasts while nothing happens, and stays the same object", () => {
    // GIVEN
    const watch = watchRestart(0, "sieste", "live");

    // WHEN / THEN
    expect(followRestart(watch, 1000, "sieste", "live")).toBe(watch);
  });

  it("ends when the mode passes to starting", () => {
    expect(follow("sieste", [["starting", "live"]])).toBeNull();
  });

  it("does not end on a mode that was starting already", () => {
    expect(follow("starting", [["starting", "live"]])).not.toBeNull();
  });

  it("ends when the mode passes to starting again", () => {
    // GIVEN a babyphone touched while starting, which then reached its mode
    // WHEN it starts again
    expect(
      follow("starting", [
        ["sieste", "live"],
        ["starting", "live"],
      ]),
    ).toBeNull();
  });

  it.each<StreamStatus>(["silent", "connecting"])("ends at the first state after the stream was %s", (status) => {
    // GIVEN a stream that left `live`: nothing came yet
    expect(follow("silent", [["silent", status]])).not.toBeNull();

    // WHEN a state comes, THEN it is over (the Surveillance never goes through `starting`)
    expect(
      follow("silent", [
        ["silent", status],
        ["silent", "live"],
      ]),
    ).toBeNull();
  });

  it("remembers the cut through the silence and the reconnection", () => {
    expect(
      follow("silent", [
        ["silent", "silent"],
        ["silent", "connecting"],
        ["silent", "live"],
      ]),
    ).toBeNull();
  });

  it("does not take a stream that was connecting already for a cut", () => {
    // GIVEN a button touched while the stream was connecting
    const watch = watchRestart(0, "sieste", "connecting");

    // WHEN a second goes by, then its first message comes
    const waiting = followRestart(watch, 1000, "sieste", "connecting")!;

    // THEN the babyphone has not restarted yet
    expect(followRestart(waiting, 2000, "sieste", "live")).not.toBeNull();
  });

  it("ends after 3 min at most", () => {
    // GIVEN
    const watch = watchRestart(5000, "silent", "live");

    // WHEN / THEN
    expect(RESTART_MAX_MS).toBe(180_000);
    expect(followRestart(watch, 5000 + RESTART_MAX_MS - 1, "silent", "live")).toBe(watch);
    expect(followRestart(watch, 5000 + RESTART_MAX_MS, "silent", "live")).toBeNull();
  });
});
