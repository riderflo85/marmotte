import { type CSSProperties, type RefObject, useCallback, useEffect, useRef, useState } from "react";

import {
  distanceBetween,
  midpoint,
  MIN_SCALE,
  NO_ZOOM,
  panZoom,
  pinchZoom,
  type Point,
  type Size,
  type ZoomState,
} from "./zoom.ts";

/** Two touches of the image in less than this make a double touch, which brings the image back to its size. */
export const DOUBLE_TAP_MS = 300;

/** How far a finger may move, in pixels, and still make a touch: past it, it is a drag. */
const TAP_SLOP_PX = 10;

/**
 * What takes its own touches: a finger that goes down on one is not the zoom's, so the button gets its click as it
 * would anywhere else.
 */
const CONTROLS = "button, a, input, select, textarea, [role='button']";

/** What a pinch is measured from: the zoom and the fingers when the second finger went down. */
type Pinch = { start: ZoomState; startDistance: number; startCenter: Point };

/**
 * The zoom with the fingers of a zone, on the pointer events (no touch events): two fingers magnify the image from 1
 * to 4 times around the middle of the fingers, one finger drags the magnified image (it never leaves the zone
 * uncovered), and two quick touches bring it back to its size.
 *
 * `ref` is the zone that is touched. It must carry `touch-action: none` (CSS), or the browser scrolls and zooms the
 * page with the same fingers. The hook gives the `style` of what is magnified, which is not necessarily the zone: it
 * can be the image alone, with buttons over it that stay where they are. A finger that goes down on a button, a link or
 * a field of the zone is not followed, captured or held back: the control gets its touch whole. A single touch of the
 * image does nothing.
 *
 * `reset()` brings the image back to its size (a new live starts unzoomed).
 *
 * https://developer.mozilla.org/en-US/docs/Web/API/Pointer_events
 * https://developer.mozilla.org/en-US/docs/Web/API/Pointer_events/Pinch_zoom_gestures
 * https://developer.mozilla.org/en-US/docs/Web/CSS/touch-action
 * https://react.dev/reference/react/useRef
 */
export function usePinchZoom(ref: RefObject<HTMLElement | null>): { style: CSSProperties; reset: () => void } {
  const [zoom, setZoom] = useState<ZoomState>(NO_ZOOM);
  // The same zoom, for the listeners: they live as long as the zone, and read it when a finger moves, not when the
  // screen is drawn.
  const zoomRef = useRef<ZoomState>(NO_ZOOM);
  // What the two fingers on the zone started from, `null` when there are not two of them (or the zoom was reset).
  const pinchRef = useRef<Pinch | null>(null);
  // Runs while a first touch waits for a second one.
  const tapTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  const show = useCallback((next: ZoomState): void => {
    zoomRef.current = next;
    setZoom(next);
  }, []);

  const reset = useCallback((): void => {
    pinchRef.current = null;
    show(NO_ZOOM);
  }, [show]);

  useEffect(() => {
    const zone = ref.current;
    if (zone === null) {
      return;
    }
    // The fingers on the zone's own part (not on a control), by pointer id, in pixels of the zone. Two at most.
    const fingers = new Map<number, Point>();
    // The finger that may be a touch: alone on the zone since it went down, and not moved much.
    let tap: { pointerId: number; origin: Point } | null = null;

    // https://developer.mozilla.org/en-US/docs/Web/API/Element/getBoundingClientRect
    const measure = (event: PointerEvent): { point: Point; box: Size } => {
      const rect = zone.getBoundingClientRect();
      return {
        point: { x: event.clientX - rect.left, y: event.clientY - rect.top },
        box: { width: rect.width, height: rect.height },
      };
    };

    /** The two fingers, or `null` when they are not two. */
    const pair = (): [Point, Point] | null => {
      const [first, second] = fingers.values();
      return first !== undefined && second !== undefined ? [first, second] : null;
    };

    /** The pinch the two fingers on the zone start now, `null` when they are not two. */
    const startPinch = (): Pinch | null => {
      const both = pair();
      return both === null
        ? null
        : { start: zoomRef.current, startDistance: distanceBetween(...both), startCenter: midpoint(...both) };
    };

    /** A touch ended: a second one in time is a double touch. */
    const touched = (): void => {
      if (tapTimerRef.current !== null) {
        clearTimeout(tapTimerRef.current);
        tapTimerRef.current = null;
        reset();
        return;
      }
      tapTimerRef.current = setTimeout(() => {
        tapTimerRef.current = null;
      }, DOUBLE_TAP_MS);
    };

    // https://developer.mozilla.org/en-US/docs/Web/API/Element/pointerdown_event
    // https://developer.mozilla.org/en-US/docs/Web/API/Element/setPointerCapture
    // https://developer.mozilla.org/en-US/docs/Web/API/Element/closest
    const onPointerDown = (event: PointerEvent): void => {
      // A mouse button other than the main one has nothing to do with the zoom; a third finger is left out.
      if (event.button !== 0 || fingers.size >= 2) {
        return;
      }
      if (event.target instanceof Element && event.target.closest(CONTROLS) !== null) {
        return;
      }
      // The zone keeps the finger, so that it is followed when it leaves the zone, and the page does not get its end.
      // A finger that cannot be captured (it is no longer on the screen: `NotFoundError`, or the zone is no longer in
      // the document: `InvalidStateError`) is not followed: its end would not come to the zone.
      try {
        zone.setPointerCapture(event.pointerId);
      } catch (error) {
        if (error instanceof DOMException) {
          return;
        }
        throw error;
      }
      const { point } = measure(event);
      fingers.set(event.pointerId, point);
      // A second finger starts a pinch (at its first move); a first finger is a touch while it stays.
      pinchRef.current = null;
      tap = fingers.size === 1 ? { pointerId: event.pointerId, origin: point } : null;
    };

    // https://developer.mozilla.org/en-US/docs/Web/API/Element/pointermove_event
    const onPointerMove = (event: PointerEvent): void => {
      const before = fingers.get(event.pointerId);
      if (before === undefined) {
        return;
      }
      // A pinch that starts here counts from where the fingers were before this move (or from where the reset left it).
      pinchRef.current ??= startPinch();
      const { point, box } = measure(event);
      fingers.set(event.pointerId, point);
      if (tap?.pointerId === event.pointerId && distanceBetween(point, tap.origin) > TAP_SLOP_PX) {
        tap = null;
      }
      const both = pair();
      const pinch = pinchRef.current;
      if (both === null || pinch === null) {
        // One finger: it drags the image.
        show(panZoom(zoomRef.current, point.x - before.x, point.y - before.y, box));
        return;
      }
      // Two fingers: they magnify the image around where they began, and drag it along with their middle.
      const center = midpoint(...both);
      const pinched = pinchZoom(pinch.start, pinch.startDistance, distanceBetween(...both), pinch.startCenter, box);
      show(panZoom(pinched, center.x - pinch.startCenter.x, center.y - pinch.startCenter.y, box));
    };

    /** A finger left the zone: the pinch it was part of is over, and the other finger goes on alone. */
    const lift = (event: PointerEvent): boolean => {
      if (!fingers.delete(event.pointerId)) {
        return false;
      }
      pinchRef.current = null;
      return true;
    };

    // https://developer.mozilla.org/en-US/docs/Web/API/Element/pointerup_event
    const onPointerUp = (event: PointerEvent): void => {
      if (!lift(event)) {
        return;
      }
      const wasTouch = tap?.pointerId === event.pointerId;
      tap = null;
      if (wasTouch) {
        touched();
      }
    };

    // The browser took the finger for itself, or the zone lost the capture of it (the document took it, the zone left
    // the page) without the end of the finger coming: it is no longer followed, and whatever it was doing is not a
    // touch. After a normal end the finger is gone already, and this does nothing.
    // https://developer.mozilla.org/en-US/docs/Web/API/Element/pointercancel_event
    // https://developer.mozilla.org/en-US/docs/Web/API/Element/lostpointercapture_event
    const onPointerCancel = (event: PointerEvent): void => {
      if (lift(event)) {
        tap = null;
      }
    };

    zone.addEventListener("pointerdown", onPointerDown);
    zone.addEventListener("pointermove", onPointerMove);
    zone.addEventListener("pointerup", onPointerUp);
    zone.addEventListener("pointercancel", onPointerCancel);
    zone.addEventListener("lostpointercapture", onPointerCancel);

    // A zone whose size changes (a phone turned to landscape) no longer fits the offsets the image was moved by: it
    // could show a band of ground. The image goes back to its size. The first report only tells the size the zone has
    // when the observer starts; a browser without `ResizeObserver` has nothing to report.
    // https://developer.mozilla.org/en-US/docs/Web/API/ResizeObserver
    let observer: ResizeObserver | null = null;
    if (typeof ResizeObserver !== "undefined") {
      let size: Size | null = null;
      observer = new ResizeObserver((entries) => {
        const { width, height } = entries[entries.length - 1]?.contentRect ?? zone.getBoundingClientRect();
        if (size !== null && (size.width !== width || size.height !== height)) {
          reset();
        }
        size = { width, height };
      });
      observer.observe(zone);
    }

    return () => {
      observer?.disconnect();
      zone.removeEventListener("pointerdown", onPointerDown);
      zone.removeEventListener("pointermove", onPointerMove);
      zone.removeEventListener("pointerup", onPointerUp);
      zone.removeEventListener("pointercancel", onPointerCancel);
      zone.removeEventListener("lostpointercapture", onPointerCancel);
      if (tapTimerRef.current !== null) {
        clearTimeout(tapTimerRef.current);
        tapTimerRef.current = null;
      }
    };
  }, [ref, reset, show]);

  // At scale 1 the image has no transform at all (a transformed video is a layer of its own, for nothing).
  // https://developer.mozilla.org/en-US/docs/Web/CSS/transform
  // https://developer.mozilla.org/en-US/docs/Web/CSS/transform-origin
  const style: CSSProperties =
    zoom.scale === MIN_SCALE
      ? {}
      : { transform: `translate(${zoom.x}px, ${zoom.y}px) scale(${zoom.scale})`, transformOrigin: "0 0" };
  return { style, reset };
}
