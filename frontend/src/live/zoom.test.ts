import { describe, expect, it } from "vitest";

import {
  distanceBetween,
  MAX_SCALE,
  midpoint,
  MIN_SCALE,
  NO_ZOOM,
  panZoom,
  pinchZoom,
  type Point,
  type Size,
  type ZoomState,
} from "./zoom.ts";

/** The zone of the image in the tests: 400 by 300 pixels. */
const BOX: Size = { width: 400, height: 300 };

/** The point of the image that is shown at `shown` (a position in the zone), for a given zoom. */
function imagePointUnder(shown: Point, zoom: ZoomState): Point {
  return { x: (shown.x - zoom.x) / zoom.scale, y: (shown.y - zoom.y) / zoom.scale };
}

describe("the bounds of the zoom", () => {
  it("are 1 and 4, and no zoom is the whole image", () => {
    // THEN the scale goes from 1 to 4, and no zoom is the image as it is
    expect(MIN_SCALE).toBe(1);
    expect(MAX_SCALE).toBe(4);
    expect(NO_ZOOM).toEqual({ scale: 1, x: 0, y: 0 });
  });
});

describe("pinchZoom", () => {
  it("scale stays between 1 and 4", () => {
    // GIVEN fingers at the middle of the zone, 100 px apart when the pinch began
    const center = { x: 200, y: 150 };

    // WHEN they spread far apart
    const spread = pinchZoom(NO_ZOOM, 100, 10_000, center, BOX);

    // THEN the image is magnified 4 times, not more
    expect(spread.scale).toBe(MAX_SCALE);

    // WHEN they come close, from a zoom that is already magnified
    const magnified = pinchZoom(NO_ZOOM, 100, 200, center, BOX);
    const closed = pinchZoom(magnified, 100, 1, center, BOX);

    // THEN the image is back to its size, not smaller
    expect(magnified.scale).toBe(2);
    expect(closed).toEqual(NO_ZOOM);

    // WHEN they spread again from the largest zoom
    const stillSpread = pinchZoom(spread, 100, 500, center, BOX);

    // THEN it stays at 4
    expect(stillSpread.scale).toBe(MAX_SCALE);
  });

  it("scale follows the distance between the fingers", () => {
    // GIVEN a pinch that began at 1x with fingers 100 px apart, and one that began at 2x
    const center = { x: 200, y: 150 };

    // WHEN the fingers are 150 px apart
    const fromOne = pinchZoom(NO_ZOOM, 100, 150, center, BOX);
    const fromTwo = pinchZoom({ scale: 2, x: -100, y: -75 }, 100, 150, center, BOX);

    // THEN the scale is the one of the start times the ratio of the distances
    expect(fromOne.scale).toBeCloseTo(1.5);
    expect(fromTwo.scale).toBeCloseTo(3);
  });

  it("the point under the fingers stays in place", () => {
    // GIVEN fingers on a point that is not the middle, on an image already magnified and moved
    const start: ZoomState = { scale: 2, x: -150, y: -60 };
    const center = { x: 100, y: 220 };
    const imagePoint = imagePointUnder(center, start);

    // WHEN the fingers spread to 1.5 times their distance
    const pinched = pinchZoom(start, 100, 150, center, BOX);

    // THEN the same point of the image is still under the fingers
    expect(pinched.scale).toBeCloseTo(3);
    const after = imagePointUnder(center, pinched);
    expect(after.x).toBeCloseTo(imagePoint.x);
    expect(after.y).toBeCloseTo(imagePoint.y);
  });

  it("the point under the fingers stays in place from no zoom, too", () => {
    // GIVEN fingers on the top left of the zone, on the whole image
    const center = { x: 60, y: 40 };

    // WHEN they spread to double their distance
    const pinched = pinchZoom(NO_ZOOM, 80, 160, center, BOX);

    // THEN the point of the image under them (60, 40) is still there, which moves the image up and left
    expect(pinched).toEqual({ scale: 2, x: -60, y: -40 });
  });

  it("never uncovers the zone, also when it zooms out near an edge", () => {
    // GIVEN an image magnified 4 times and moved to its bottom right edge
    const start: ZoomState = { scale: 4, x: -1200, y: -900 };

    // WHEN the fingers come together at the top left of the zone
    const pinched = pinchZoom(start, 100, 50, { x: 0, y: 0 }, BOX);

    // THEN the image, now 2 times, still covers the whole zone (its moves stay between 1 - scale times the size and 0)
    expect(pinched.scale).toBe(2);
    expect(pinched.x).toBe(-400);
    expect(pinched.y).toBe(-300);
  });

  it("keeps the zoom when the fingers started on the same spot", () => {
    // GIVEN a pinch whose fingers were at no distance when it began (no ratio can be made)
    const start: ZoomState = { scale: 2, x: -100, y: -50 };

    // WHEN the fingers move apart
    const pinched = pinchZoom(start, 0, 120, { x: 200, y: 150 }, BOX);

    // THEN nothing changes, and nothing is NaN
    expect(pinched).toEqual(start);
  });
});

describe("panZoom", () => {
  it("moves the image with the fingers", () => {
    // GIVEN an image magnified 2 times, at its top left
    const state: ZoomState = { scale: 2, x: 0, y: 0 };

    // WHEN the finger drags it 50 px left and 20 px up
    const moved = panZoom(state, -50, -20, BOX);

    // THEN the image follows
    expect(moved).toEqual({ scale: 2, x: -50, y: -20 });
  });

  it("panning stops at the edges", () => {
    // GIVEN an image magnified 2 times (it can move by 400 px at most, 300 px high)
    const state: ZoomState = { scale: 2, x: -380, y: -290 };

    // WHEN the finger drags it far beyond its bottom right edge
    const past = panZoom(state, -1_000, -1_000, BOX);

    // THEN it stops there: the zone is still covered
    expect(past).toEqual({ scale: 2, x: -400, y: -300 });

    // WHEN the finger drags it far beyond its top left edge
    const before = panZoom(state, 5_000, 5_000, BOX);

    // THEN it stops there too
    expect(before).toEqual({ scale: 2, x: 0, y: 0 });
  });

  it("no panning at scale 1", () => {
    // WHEN a finger drags the whole image
    const moved = panZoom(NO_ZOOM, 80, -60, BOX);

    // THEN it does not move
    expect(moved).toEqual(NO_ZOOM);
  });

  it("gives the same state back when nothing moves, so that a drag that moves nothing draws nothing", () => {
    // GIVEN an image that is not magnified, and one that is at its edge
    const atEdge: ZoomState = { scale: 2, x: -400, y: -300 };

    // WHEN a finger drags the first one anywhere, and the second one further past its edge
    const notMagnified = panZoom(NO_ZOOM, 80, -60, BOX);
    const stopped = panZoom(atEdge, -50, -50, BOX);

    // THEN each is the very same object (the screen sees no change)
    expect(notMagnified).toBe(NO_ZOOM);
    expect(stopped).toBe(atEdge);
  });

  it("brings back inside what was out of bounds, without a move", () => {
    // GIVEN a state that would leave a band of the zone empty (the zone grew since)
    const state: ZoomState = { scale: 2, x: -500, y: -10 };

    // WHEN it is panned by nothing
    const moved = panZoom(state, 0, 0, BOX);

    // THEN it is brought back to the edge
    expect(moved).toEqual({ scale: 2, x: -400, y: -10 });
  });
});

describe("the distance and the middle of two fingers", () => {
  it("gives the distance between them", () => {
    // THEN a 3 4 5 triangle
    expect(distanceBetween({ x: 0, y: 0 }, { x: 30, y: 40 })).toBe(50);
  });

  it("gives the point half way between them", () => {
    // THEN the middle
    expect(midpoint({ x: 10, y: 20 }, { x: 30, y: 60 })).toEqual({ x: 20, y: 40 });
  });
});
