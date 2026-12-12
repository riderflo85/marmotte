/** A point, in pixels: a finger on the screen, or a place of the image. */
export type Point = { x: number; y: number };

/** The size of a zone, in pixels. */
export type Size = { width: number; height: number };

/**
 * How the image is shown in its zone: magnified `scale` times, then moved by `x` and `y` pixels. The origin is the
 * top left corner of the zone, so a point `p` of the image (in pixels of the zone) is shown at `p * scale + (x, y)`;
 * that is the CSS `transform: translate(x, y) scale(scale)` with `transform-origin: 0 0`.
 *
 * https://developer.mozilla.org/en-US/docs/Web/CSS/transform
 * https://developer.mozilla.org/en-US/docs/Web/CSS/transform-origin
 */
export type ZoomState = { scale: number; x: number; y: number };

/** The smallest scale: the whole image, as the zone shows it. */
export const MIN_SCALE = 1;

/** The largest scale: the image magnified 4 times. */
export const MAX_SCALE = 4;

/** The image as it is: not magnified, not moved. */
export const NO_ZOOM: ZoomState = { scale: MIN_SCALE, x: 0, y: 0 };

function clamp(value: number, min: number, max: number): number {
  return Math.min(max, Math.max(min, value));
}

/**
 * The same zoom, moved the least it takes for the magnified image to cover the whole zone: its top left corner is not
 * past the one of the zone (`x`, `y` at most 0) and its bottom right corner is not short of the one of the zone (at
 * least `size * (1 - scale)`). At scale 1 both bounds are 0: the image cannot move.
 */
function covering(zoom: ZoomState, box: Size): ZoomState {
  return {
    scale: zoom.scale,
    x: clamp(zoom.x, box.width * (1 - zoom.scale), 0),
    y: clamp(zoom.y, box.height * (1 - zoom.scale), 0),
  };
}

/**
 * The zoom of a pinch: the one it started from (`start`), with the scale changed by how much the fingers moved apart
 * (`distance` over `startDistance`, between 1 and 4 whatever they do), and moved so that the point of the image that was
 * under `center` when the pinch began is still under it. `center` is where the fingers were at the start, in pixels of
 * the zone; a pinch that also drags the image adds the move of the fingers with `panZoom`. The image always covers the
 * zone: a zoom out near an edge slides it back instead of showing the ground.
 *
 * Fingers that started at no distance (`startDistance` is 0) give no ratio: the zoom does not change.
 */
export function pinchZoom(
  start: ZoomState,
  startDistance: number,
  distance: number,
  center: Point,
  box: Size,
): ZoomState {
  if (startDistance <= 0) {
    return start;
  }
  const scale = clamp(start.scale * (distance / startDistance), MIN_SCALE, MAX_SCALE);
  // The image point under `center` is `(center - start) / start.scale`; the new move puts it back under `center`.
  const ratio = scale / start.scale;
  return covering(
    { scale, x: center.x - (center.x - start.x) * ratio, y: center.y - (center.y - start.y) * ratio },
    box,
  );
}

/**
 * The zoom after the image was dragged by (`dx`, `dy`) pixels. It stops at the edges: the magnified image always covers
 * the whole zone, and at scale 1 it does not move. When the drag moves nothing (scale 1, or an edge already reached),
 * the zoom given comes back as it is, the same object: the screen has nothing to draw again.
 */
export function panZoom(zoom: ZoomState, dx: number, dy: number, box: Size): ZoomState {
  const moved = covering({ scale: zoom.scale, x: zoom.x + dx, y: zoom.y + dy }, box);
  return moved.x === zoom.x && moved.y === zoom.y ? zoom : moved;
}

/** The distance between two points, in pixels. */
export function distanceBetween(a: Point, b: Point): number {
  return Math.hypot(a.x - b.x, a.y - b.y);
}

/** The point half way between two points: where the two fingers of a pinch hold the image. */
export function midpoint(a: Point, b: Point): Point {
  return { x: (a.x + b.x) / 2, y: (a.y + b.y) / 2 };
}
