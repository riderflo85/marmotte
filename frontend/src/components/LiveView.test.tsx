import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, type Mock, onTestFinished, vi } from "vitest";

import { getStateQueryKey } from "../api/generated/@tanstack/react-query.gen";
import type { StateOut } from "../api/generated";
import { DURABLE_CUT_MS, steadyNow } from "../connection/diagnosis.ts";
import { SOUND_KEPT_MUTED_KEY } from "../live/sound.ts";
import { DOUBLE_TAP_MS } from "../live/usePinchZoom.ts";
import { fakeLiveSource, type FakeLiveSource, fakeStream } from "../test/fakeLiveSource.ts";
import { stubMatchMedia } from "../test/fakeMatchMedia.ts";
import { makePhone, makeState } from "../test/stateFixture.ts";
import { streamIs } from "../test/stream.ts";
import { LiveView } from "./LiveView.tsx";
import styles from "./LiveView.module.css";
import { WIDE_QUERY } from "./useMediaQuery.ts";

/** The policy of the fake browser: whether it lets a video play with its sound (a touch of the user does). */
type Autoplay = { allowSound: boolean };

/**
 * Replaces `play()` of a media element: a browser that refuses (`NotAllowedError`) to start a video with its sound
 * while `policy.allowSound` is false, and starts a muted one. jsdom plays nothing. `mutedAtCall` tells, for each call,
 * whether the element was muted when it was made.
 *
 * https://developer.mozilla.org/en-US/docs/Web/API/HTMLMediaElement/play
 * https://developer.mozilla.org/en-US/docs/Web/Media/Guides/Autoplay
 */
function stubPlay(policy: Autoplay) {
  const mutedAtCall: boolean[] = [];
  const play = vi.spyOn(HTMLMediaElement.prototype, "play").mockImplementation(function (this: HTMLMediaElement) {
    mutedAtCall.push(this.muted);
    if (!this.muted && !policy.allowSound) {
      return Promise.reject(new DOMException("play() failed because the user didn't interact.", "NotAllowedError"));
    }
    return Promise.resolve();
  });
  return { play, mutedAtCall };
}

/** Renders the live on a session that plays, in a cache that holds the state (a Sieste by default). */
function renderLive(options: { source?: FakeLiveSource; state?: StateOut } = {}) {
  const source = options.source ?? fakeLiveSource();
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  queryClient.setQueryData(getStateQueryKey(), options.state ?? makeState({ mode: "sieste", service: "sieste" }));
  const { container, unmount } = render(
    <QueryClientProvider client={queryClient}>
      <LiveView session={source} />
    </QueryClientProvider>,
  );
  const video = (): HTMLVideoElement => container.querySelector("video")!;
  // The zone of the zoom is the root of the live. jsdom measures nothing: it is given 400 by 300 pixels at the top left.
  const zone = container.firstElementChild as HTMLElement;
  vi.spyOn(zone, "getBoundingClientRect").mockReturnValue({
    x: 0,
    y: 0,
    left: 0,
    top: 0,
    width: 400,
    height: 300,
    right: 400,
    bottom: 300,
    toJSON: () => ({}),
  });
  return { source, queryClient, video, zone, unmount };
}

/**
 * A finger on the screen, for the tests of the zoom. The page of the zoom takes a finger that goes down on the image
 * with `setPointerCapture`, so its next events come to the zone; a finger that goes down on a button is not captured,
 * and its next events stay on the button.
 *
 * https://developer.mozilla.org/en-US/docs/Web/API/Element/setPointerCapture
 */
function finger(zone: HTMLElement, video: HTMLElement, pointerId: number) {
  let target: Element = zone;
  const init = (x: number, y: number) => ({ pointerId, pointerType: "touch", clientX: x, clientY: y, button: 0 });
  let at = { x: 0, y: 0 };
  return {
    /** Puts the finger down; `false` when the page called `preventDefault` on it. */
    down(x: number, y: number, on: Element = video): boolean {
      target = on === video ? zone : on;
      at = { x, y };
      return fireEvent.pointerDown(on, init(x, y));
    },
    move(x: number, y: number): void {
      at = { x, y };
      fireEvent.pointerMove(target, init(x, y));
    },
    up(): void {
      fireEvent.pointerUp(target, init(at.x, at.y));
      this.lostCapture();
    },
    cancel(): void {
      fireEvent.pointerCancel(target, init(at.x, at.y));
      this.lostCapture();
    },
    /** The browser lets go of the capture of a finger that lifts or is cancelled; a test can also make it happen alone. */
    lostCapture(): void {
      if (target === zone) {
        fireEvent.lostPointerCapture(zone, init(at.x, at.y));
      }
    },
  };
}

/** Gives the elements a `setPointerCapture` (jsdom has none), and counts its calls. */
function stubPointerCapture(): Mock<(pointerId: number) => void> {
  const setPointerCapture = vi.fn<(pointerId: number) => void>();
  Object.defineProperty(Element.prototype, "setPointerCapture", { configurable: true, value: setPointerCapture });
  onTestFinished(() => {
    Reflect.deleteProperty(Element.prototype, "setPointerCapture");
  });
  return setPointerCapture;
}

/**
 * Gives the page a `ResizeObserver` that the test drives, for the rest of the current test (jsdom has none): `report`
 * tells the size of the zone, as the browser does (once when the observer starts, then at each change).
 *
 * https://developer.mozilla.org/en-US/docs/Web/API/ResizeObserver
 */
function stubResizeObserver() {
  let callback: ResizeObserverCallback = () => {};
  const observe = vi.fn<(target: Element) => void>();
  const disconnect = vi.fn<() => void>();
  class FakeResizeObserver {
    constructor(onResize: ResizeObserverCallback) {
      callback = onResize;
    }
    observe = observe;
    unobserve = vi.fn();
    disconnect = disconnect;
  }
  vi.stubGlobal("ResizeObserver", FakeResizeObserver);
  onTestFinished(() => {
    vi.unstubAllGlobals();
  });
  return {
    observe,
    disconnect,
    report(width: number, height: number): void {
      act(() => {
        callback([{ contentRect: { width, height } } as ResizeObserverEntry], {} as ResizeObserver);
      });
    },
  };
}

/** Lets the promises settle (the rejection of a `play()` comes a moment after the call). */
async function settle(): Promise<void> {
  await act(async () => {});
}

describe("LiveView", () => {
  beforeEach(() => {
    localStorage.clear();
  });

  afterEach(() => {
    vi.restoreAllMocks();
    localStorage.clear();
  });

  it("gives the stream of the live to the video element, to play inline", () => {
    // GIVEN a live that plays
    stubPlay({ allowSound: true });
    const { source, video } = renderLive();

    // THEN the video element plays its stream, inline (iPhone) and by itself
    expect(video().srcObject).toBe(source.snapshot().stream);
    expect(video()).toHaveAttribute("playsinline");
    expect(video()).toHaveAttribute("autoplay");
  });

  it("follows the stream when the live opens a new one, and lets it go when the live closes", () => {
    // GIVEN a live that plays
    stubPlay({ allowSound: true });
    const { source, video } = renderLive();

    // WHEN the live opens a new stream (after a close)
    const next = fakeStream();
    act(() => {
      source.set({ stream: next });
    });

    // THEN the video element plays the new one
    expect(video().srcObject).toBe(next);

    // WHEN the live closes
    act(() => {
      source.set({ status: "closed", stream: null });
    });

    // THEN the video element plays nothing
    expect(video().srcObject).toBeNull();
  });

  it("starts with sound when the browser lets it", async () => {
    // GIVEN a browser that lets a video play with its sound
    const { mutedAtCall } = stubPlay({ allowSound: true });

    // WHEN the live is shown
    const { video } = renderLive();
    await settle();

    // THEN it plays with its sound (never muted), with no prompt, and the button says the sound is on
    expect(video().muted).toBe(false);
    expect(mutedAtCall.length).toBeGreaterThan(0);
    expect(mutedAtCall.every((muted) => !muted)).toBe(true);
    expect(screen.queryByRole("button", { name: "Toucher pour le son" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Son : activé" })).toBeInTheDocument();
  });

  it("starts muted with a touch for sound prompt when play is refused", async () => {
    // GIVEN a browser that refuses a video with its sound (iPhone, often a PC)
    const { mutedAtCall } = stubPlay({ allowSound: false });

    // WHEN the live is shown
    const { video } = renderLive();
    await settle();

    // THEN it tried with the sound first, then the image plays muted, and a large prompt asks for a touch
    expect(mutedAtCall[0]).toBe(false);
    expect(mutedAtCall.at(-1)).toBe(true);
    expect(video().muted).toBe(true);
    expect(screen.getByRole("button", { name: "Toucher pour le son" })).toBeInTheDocument();
  });

  it("touch for sound unmutes", async () => {
    // GIVEN a live that started muted because the browser refused
    const policy = { allowSound: false };
    const { play } = stubPlay(policy);
    const { video } = renderLive();
    await settle();
    const calls = play.mock.calls.length;

    // WHEN the parent touches the prompt (a touch is what the browser waits for)
    policy.allowSound = true;
    fireEvent.click(screen.getByRole("button", { name: "Toucher pour le son" }));

    // THEN the sound is on at once, inside the touch, and the prompt goes
    expect(video().muted).toBe(false);
    expect(play).toHaveBeenCalledTimes(calls + 1);
    await settle();
    expect(screen.queryByRole("button", { name: "Toucher pour le son" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Son : activé" })).toBeInTheDocument();
    expect(video().muted).toBe(false);
  });

  it("keeps the prompt when the browser refuses the touch too", async () => {
    // GIVEN a live that started muted, and a browser that refuses all the same
    stubPlay({ allowSound: false });
    const { video } = renderLive();
    await settle();

    // WHEN the parent touches the prompt
    fireEvent.click(screen.getByRole("button", { name: "Toucher pour le son" }));
    await settle();

    // THEN the image still plays, muted, and the prompt is still there
    expect(video().muted).toBe(true);
    expect(screen.getByRole("button", { name: "Toucher pour le son" })).toBeInTheDocument();
  });

  it("tries the sound again when the live opens a new stream", async () => {
    // GIVEN a live that started muted because the browser refused
    const policy = { allowSound: false };
    const { mutedAtCall } = stubPlay(policy);
    const { source, video } = renderLive();
    await settle();
    expect(screen.getByRole("button", { name: "Toucher pour le son" })).toBeInTheDocument();

    // WHEN the app comes back and the live opens a new stream, and the browser now lets the sound play
    policy.allowSound = true;
    const calls = mutedAtCall.length;
    act(() => {
      source.set({ stream: fakeStream() });
    });
    await settle();

    // THEN the new stream is started with its sound, and the prompt is gone
    expect(mutedAtCall.length).toBeGreaterThan(calls);
    expect(mutedAtCall.slice(calls).every((muted) => !muted)).toBe(true);
    expect(video().muted).toBe(false);
    expect(screen.queryByRole("button", { name: "Toucher pour le son" })).not.toBeInTheDocument();
  });

  it("ignores the refusal that comes for a stream that was replaced meanwhile", async () => {
    // GIVEN a first start whose answer is slow, then a new stream that the browser lets play with its sound
    let refuse = (): void => {};
    const slow = new Promise<void>((_resolve, reject) => {
      refuse = () => reject(new DOMException("play() failed.", "NotAllowedError"));
    });
    vi.spyOn(HTMLMediaElement.prototype, "play").mockReturnValueOnce(slow).mockResolvedValue();
    const { source, video } = renderLive({ source: fakeLiveSource({ status: "connecting" }) });
    act(() => {
      source.set({ stream: fakeStream() });
    });
    await settle();
    expect(video().muted).toBe(false);

    // WHEN the old start is refused at last
    refuse();
    await settle();

    // THEN it changes nothing for the video that plays now: still with its sound, no prompt
    expect(video().muted).toBe(false);
    expect(screen.queryByRole("button", { name: "Toucher pour le son" })).not.toBeInTheDocument();
  });

  it("checks the sound again when the first data arrives", async () => {
    // GIVEN a live that is opening: the video started with its sound on an empty stream, and the browser let it
    const policy = { allowSound: true };
    stubPlay(policy);
    const { source, video } = renderLive({ source: fakeLiveSource({ status: "connecting" }) });
    await settle();
    expect(video().muted).toBe(false);
    expect(screen.queryByRole("button", { name: "Toucher pour le son" })).not.toBeInTheDocument();

    // WHEN the sound arrives, and the browser, which judges it only now, refuses it
    policy.allowSound = false;
    act(() => {
      source.set({ status: "playing" });
    });
    await settle();

    // THEN the image plays muted, with the prompt
    expect(video().muted).toBe(true);
    expect(screen.getByRole("button", { name: "Toucher pour le son" })).toBeInTheDocument();
  });

  it("kept muted starts muted without the prompt", async () => {
    // GIVEN a device that kept the sound muted
    localStorage.setItem(SOUND_KEPT_MUTED_KEY, "1");
    const { mutedAtCall } = stubPlay({ allowSound: true });

    // WHEN the live is shown
    const { video } = renderLive();
    await settle();

    // THEN it plays muted at once (never with the sound), with no prompt, and the button shows it
    expect(video().muted).toBe(true);
    expect(mutedAtCall.length).toBeGreaterThan(0);
    expect(mutedAtCall.every(Boolean)).toBe(true);
    expect(screen.queryByRole("button", { name: "Toucher pour le son" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Son : coupé et gardé" })).toBeInTheDocument();
  });

  it("the button cycles on, muted, kept muted, on, and the device keeps kept muted only", async () => {
    // GIVEN a live with its sound on
    stubPlay({ allowSound: true });
    const { video } = renderLive();
    await settle();

    // WHEN the parent presses the button
    fireEvent.click(screen.getByRole("button", { name: "Son : activé" }));

    // THEN the sound is muted for this live, and nothing is kept
    expect(video().muted).toBe(true);
    expect(screen.getByRole("button", { name: "Son : coupé pour ce live" })).toBeInTheDocument();
    expect(localStorage.getItem(SOUND_KEPT_MUTED_KEY)).toBeNull();

    // WHEN the parent presses it again
    fireEvent.click(screen.getByRole("button", { name: "Son : coupé pour ce live" }));

    // THEN the sound stays muted, and the device keeps it
    expect(video().muted).toBe(true);
    expect(screen.getByRole("button", { name: "Son : coupé et gardé" })).toBeInTheDocument();
    expect(localStorage.getItem(SOUND_KEPT_MUTED_KEY)).toBe("1");

    // WHEN the parent presses it a third time
    fireEvent.click(screen.getByRole("button", { name: "Son : coupé et gardé" }));

    // THEN the sound is on, and nothing is kept
    expect(video().muted).toBe(false);
    expect(screen.getByRole("button", { name: "Son : activé" })).toBeInTheDocument();
    expect(localStorage.getItem(SOUND_KEPT_MUTED_KEY)).toBeNull();
  });

  it("pressing the button for the sound plays inside the touch, and the prompt gives way when muting", async () => {
    // GIVEN a live that started muted because the browser refused
    const policy = { allowSound: false };
    const { play } = stubPlay(policy);
    renderLive();
    await settle();

    // WHEN the parent mutes on purpose with the button (it was on, the browser kept it muted)
    fireEvent.click(screen.getByRole("button", { name: "Son : activé" }));

    // THEN the prompt is gone: the parent chose silence
    expect(screen.queryByRole("button", { name: "Toucher pour le son" })).not.toBeInTheDocument();

    // WHEN the parent goes through kept muted back to the sound, with a browser that now lets it play
    fireEvent.click(screen.getByRole("button", { name: "Son : coupé pour ce live" }));
    policy.allowSound = true;
    const calls = play.mock.calls.length;
    fireEvent.click(screen.getByRole("button", { name: "Son : coupé et gardé" }));

    // THEN the sound is asked for inside the press
    expect(play).toHaveBeenCalledTimes(calls + 1);
    await settle();
    expect(screen.queryByRole("button", { name: "Toucher pour le son" })).not.toBeInTheDocument();
  });

  it("logs a play that fails for another reason, and leaves the sound on", async () => {
    // GIVEN a browser whose `play()` fails for a reason that is not the autoplay policy
    const warn = vi.spyOn(console, "warn").mockImplementation(() => {});
    vi.spyOn(HTMLMediaElement.prototype, "play").mockRejectedValue(new DOMException("No source.", "NotSupportedError"));

    // WHEN the live is shown
    const { video } = renderLive();
    await settle();

    // THEN the failure is logged, nothing is thrown, and there is no prompt: the sound is not what failed
    expect(warn).toHaveBeenCalled();
    expect(video().muted).toBe(false);
    expect(screen.queryByRole("button", { name: "Toucher pour le son" })).not.toBeInTheDocument();
  });

  it("ignores a refusal that comes late, after the parent muted the sound", async () => {
    // GIVEN a first start whose answer is slow
    let refuse = (): void => {};
    const slow = new Promise<void>((_resolve, reject) => {
      refuse = () => reject(new DOMException("play() failed.", "NotAllowedError"));
    });
    vi.spyOn(HTMLMediaElement.prototype, "play").mockReturnValueOnce(slow).mockResolvedValue();
    const { video } = renderLive({ source: fakeLiveSource({ status: "connecting" }) });
    await settle();

    // WHEN the parent presses the button to mute, and the browser refuses the sound only then
    fireEvent.click(screen.getByRole("button", { name: "Son : activé" }));
    refuse();
    await settle();

    // THEN there is no prompt for a sound the parent no longer wants: the button says muted, and so does the video
    expect(screen.queryByRole("button", { name: "Toucher pour le son" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Son : coupé pour ce live" })).toBeInTheDocument();
    expect(video().muted).toBe(true);
  });

  it("does not log an abort: the stream changed while the request was pending", async () => {
    // GIVEN a browser that aborts the pending `play()` request
    const warn = vi.spyOn(console, "warn").mockImplementation(() => {});
    vi.spyOn(HTMLMediaElement.prototype, "play").mockRejectedValue(
      new DOMException("The play() request was interrupted by a new load request.", "AbortError"),
    );

    // WHEN the live is shown
    const { video } = renderLive();
    await settle();

    // THEN nothing is logged, and there is no prompt: the sound is not what failed
    expect(warn).not.toHaveBeenCalled();
    expect(video().muted).toBe(false);
    expect(screen.queryByRole("button", { name: "Toucher pour le son" })).not.toBeInTheDocument();
  });

  it("works where the browser gives no storage: the button still cycles", async () => {
    // GIVEN a browser that refuses the storage of the device (cookies blocked)
    const warn = vi.spyOn(console, "warn").mockImplementation(() => {});
    vi.spyOn(window, "localStorage", "get").mockImplementation(() => {
      throw new DOMException("The operation is insecure.", "SecurityError");
    });
    stubPlay({ allowSound: true });

    // WHEN the live is shown
    const { video } = renderLive();
    await settle();

    // THEN it starts with the sound on, and the failure was logged
    expect(screen.getByRole("button", { name: "Son : activé" })).toBeInTheDocument();
    expect(warn).toHaveBeenCalled();

    // WHEN the parent presses the button three times, nothing is thrown and the state cycles
    fireEvent.click(screen.getByRole("button", { name: "Son : activé" }));
    expect(screen.getByRole("button", { name: "Son : coupé pour ce live" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Son : coupé pour ce live" }));
    expect(screen.getByRole("button", { name: "Son : coupé et gardé" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Son : coupé et gardé" }));
    await settle();

    // THEN the sound is on again
    expect(screen.getByRole("button", { name: "Son : activé" })).toBeInTheDocument();
    expect(video().muted).toBe(false);
  });

  it("night shows the image in grey", () => {
    // GIVEN a camera in the night position
    stubPlay({ allowSound: true });
    const { video } = renderLive({
      state: makeState({ mode: "sieste", service: "sieste", camera: { day_night: "night" } }),
    });

    // THEN the image carries the class that turns it grey
    expect(styles.night).toBeTruthy();
    expect(video()).toHaveClass(styles.night!);
  });

  it("day shows the image in colour", () => {
    // GIVEN a camera in the day position
    stubPlay({ allowSound: true });
    const { video } = renderLive();

    // THEN the image does not carry it
    expect(styles.night).toBeTruthy();
    expect(video()).not.toHaveClass(styles.night!);
  });

  it("turns grey and back with the state of the camera", async () => {
    // GIVEN a live by day
    stubPlay({ allowSound: true });
    const { queryClient, video } = renderLive();

    // WHEN the stream says it is night
    act(() => {
      queryClient.setQueryData(
        getStateQueryKey(),
        makeState({ mode: "sieste", service: "sieste", camera: { day_night: "night" } }),
      );
    });

    // THEN the image is grey
    await waitFor(() => expect(video()).toHaveClass(styles.night!));

    // WHEN the stream says it is day again
    act(() => {
      queryClient.setQueryData(getStateQueryKey(), makeState({ mode: "sieste", service: "sieste" }));
    });

    // THEN the image has its colours
    await waitFor(() => expect(video()).not.toHaveClass(styles.night!));
  });

  it("shows the mode over the image", () => {
    // GIVEN a babyphone in the Sieste
    stubPlay({ allowSound: true });
    renderLive();

    // THEN the title of the mode is shown
    expect(screen.getByText("Sieste")).toBeInTheDocument();
  });

  it.each([
    ["silent", { status: "silent", lastMessageAt: 1_000, reachedSinceOpening: true }, "true"],
    ["connecting again", { status: "connecting", lastMessageAt: 1_000, reachedSinceOpening: true }, "true"],
    ["live", { status: "live", lastMessageAt: 1_000, reachedSinceOpening: true }, "false"],
    [
      "connecting for the first time",
      { status: "connecting", lastMessageAt: null, reachedSinceOpening: false },
      "false",
    ],
  ] as const)("greys the mode title when the state is an old one: %s", (_case, snapshot, stale) => {
    // GIVEN a stream in a given state
    stubPlay({ allowSound: true });
    streamIs(snapshot);

    // WHEN the live is shown
    renderLive();

    // THEN the title of the mode is marked as old (greyed by the style) only when the state is
    expect(screen.getByText("Sieste")).toHaveAttribute("data-stale", stale);
  });

  it("counts the countdown down in the mode title", () => {
    // GIVEN a babyphone that starts the Sieste in 25 s, on a fake clock
    vi.useFakeTimers();
    onTestFinished(() => {
      vi.useRealTimers();
    });
    stubPlay({ allowSound: true });
    renderLive({ state: makeState({ mode: "countdown", service: "sieste", countdown_remaining_s: 25 }) });
    expect(screen.getByText("Sieste dans 25 s")).toBeInTheDocument();

    // WHEN 10 s go by
    act(() => {
      vi.advanceTimersByTime(10_000);
    });

    // THEN the title counts down
    expect(screen.getByText("Sieste dans 15 s")).toBeInTheDocument();
  });

  it("shows the day or night toggle over the image", () => {
    // GIVEN a live
    stubPlay({ allowSound: true });
    renderLive();

    // THEN the parent can choose the day or the night
    expect(screen.getByRole("button", { name: "Jour" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Nuit" })).toBeInTheDocument();
  });

  it("audio only shows the message", () => {
    // GIVEN a live that plays the sound alone, the camera being down
    stubPlay({ allowSound: true });
    renderLive({ source: fakeLiveSource({ status: "audio-only" }) });

    // THEN the message says it
    expect(screen.getByText("Caméra indisponible, son seul")).toBeInTheDocument();
  });

  it("does not show that message while the image plays", () => {
    // GIVEN a live that plays the image
    stubPlay({ allowSound: true });
    renderLive();

    // THEN there is no such message
    expect(screen.queryByText("Caméra indisponible, son seul")).not.toBeInTheDocument();
  });

  it("says it is connecting until something arrives", () => {
    // GIVEN a live that is opening
    stubPlay({ allowSound: true });
    const { source } = renderLive({ source: fakeLiveSource({ status: "connecting" }) });

    // THEN the screen says so, instead of a black image with no word
    expect(screen.getByText("Connexion au live…")).toBeInTheDocument();

    // WHEN the image arrives
    act(() => {
      source.set({ status: "playing" });
    });

    // THEN the message goes
    expect(screen.queryByText("Connexion au live…")).not.toBeInTheDocument();
  });

  it("shows why the live is cut", () => {
    // GIVEN a live that was lost, the babyphone answering
    stubPlay({ allowSound: true });
    renderLive({ source: fakeLiveSource({ status: "retrying", trouble: "broken", troubleSince: steadyNow() }) });

    // THEN the banner says the live is broken on the babyphone
    expect(screen.getByRole("status")).toHaveTextContent("Le live est en panne sur le babyphone, nouvel essai…");
  });

  it("a live cut for 2 min shows the strong warning", () => {
    // GIVEN a live that was lost 2 min ago
    stubPlay({ allowSound: true });
    renderLive({
      source: fakeLiveSource({ status: "retrying", trouble: "broken", troubleSince: steadyNow() - DURABLE_CUT_MS }),
      state: makeState({ mode: "sieste", service: "sieste", recipients: [makePhone()] }),
    });

    // THEN the warning is the strong one
    expect(screen.getByRole("alert")).toHaveTextContent("Le live ne revient pas.");
    expect(screen.getByRole("alert")).toHaveTextContent("Les alertes continuent.");
  });

  it("shows one warning only, the gravest, and the restart", () => {
    // GIVEN a phone, a detection and a sending that failed
    stubMatchMedia({ [WIDE_QUERY]: false });
    stubPlay({ allowSound: true });
    renderLive({
      state: makeState({
        mode: "sieste",
        service: "sieste",
        detection: { status: "failed", warning: "failed" },
        sending: { status: "failed", warning: "failed" },
        reboot_allowed: true,
      }),
    });

    // THEN
    expect(screen.getByRole("alert")).toHaveTextContent("La détection est en panne.");
    expect(screen.queryByText("Envoi des notifications en panne")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Redémarrer le babyphone" })).toBeInTheDocument();
  });

  it("leaves the restart to the state on a wide screen", () => {
    // GIVEN a tablet
    stubMatchMedia({ [WIDE_QUERY]: true });
    stubPlay({ allowSound: true });

    // WHEN
    renderLive({ state: makeState({ detection: { warning: "failed" }, reboot_allowed: true }) });

    // THEN
    expect(screen.getByRole("alert")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Redémarrer le babyphone" })).not.toBeInTheDocument();
  });

  it("opens the window of the restart outside the zone of the zoom", () => {
    // GIVEN a phone
    stubMatchMedia({ [WIDE_QUERY]: false });
    stubPlay({ allowSound: true });
    const { zone } = renderLive({ state: makeState({ reboot_allowed: true }) });

    // WHEN
    fireEvent.click(screen.getByRole("button", { name: "Redémarrer le babyphone" }));

    // THEN
    expect(zone).not.toContainElement(screen.getByRole("dialog"));
  });

  describe("the screen", () => {
    /** Gives `navigator` a Screen Wake Lock API that counts the locks it gives and the ones released. */
    function provideWakeLock(): { requested: () => number; released: () => number } {
      let requested = 0;
      let released = 0;
      Object.defineProperty(navigator, "wakeLock", {
        configurable: true,
        value: {
          request: async () => {
            requested += 1;
            return { released: false, release: async () => (released += 1), addEventListener: () => {} };
          },
        },
      });
      onTestFinished(() => {
        Reflect.deleteProperty(navigator, "wakeLock");
      });
      return { requested: () => requested, released: () => released };
    }

    it("stays on while the live is open, and is let go when it closes", async () => {
      // GIVEN a browser with the Screen Wake Lock API, and a live that plays
      const wakeLock = provideWakeLock();
      stubPlay({ allowSound: true });
      const { source } = renderLive();
      await settle();

      // THEN the screen is kept on
      expect(wakeLock.requested()).toBe(1);
      expect(wakeLock.released()).toBe(0);

      // WHEN the live closes
      act(() => {
        source.set({ status: "closed", stream: null });
      });
      await settle();

      // THEN the lock is released
      expect(wakeLock.released()).toBe(1);
    });

    it("is not kept on by a live that is not open", async () => {
      // GIVEN a live that was never opened
      const wakeLock = provideWakeLock();
      stubPlay({ allowSound: true });
      renderLive({ source: fakeLiveSource({ status: "idle", stream: null }) });
      await settle();

      // THEN no lock is asked for
      expect(wakeLock.requested()).toBe(0);
    });
  });

  describe("the zoom", () => {
    /** What the image is shown with: `""` when it is not magnified. */
    const transformOf = (video: HTMLVideoElement): string => video.style.transform;

    beforeEach(() => {
      // The double touch is a delay, and the tests do not wait for it.
      vi.useFakeTimers();
      stubPointerCapture();
      stubPlay({ allowSound: true });
    });

    afterEach(() => {
      vi.useRealTimers();
    });

    /** Two fingers spread on the middle of the image to 2 times their distance, then lifted: the image is 2x. */
    function zoomTwice(zone: HTMLElement, video: HTMLElement): void {
      const first = finger(zone, video, 1);
      const second = finger(zone, video, 2);
      first.down(150, 150);
      second.down(250, 150);
      first.move(100, 150);
      second.move(300, 150);
      first.up();
      second.up();
    }

    /** A quick touch of the image with one finger. */
    function tap(zone: HTMLElement, video: HTMLElement, x = 200, y = 150): void {
      const one = finger(zone, video, 1);
      one.down(x, y);
      one.up();
    }

    it("two fingers magnify the image around the middle of the fingers", () => {
      // GIVEN a live
      const { zone, video } = renderLive();
      expect(transformOf(video())).toBe("");
      const first = finger(zone, video(), 1);
      const second = finger(zone, video(), 2);

      // WHEN two fingers 100 px apart spread to 200 px, around the middle of the image
      first.down(150, 150);
      second.down(250, 150);
      first.move(100, 150);
      second.move(300, 150);

      // THEN the image is magnified 2 times, and the point under the fingers (the middle) has not moved
      expect(transformOf(video())).toBe("translate(-200px, -150px) scale(2)");
      // AND it is magnified from the top left corner of the zone, the origin the move is counted from
      expect(video().style.transformOrigin).toBe("0px 0px");
    });

    it("scale stops at 4", () => {
      // GIVEN two fingers close together
      const { zone, video } = renderLive();
      const first = finger(zone, video(), 1);
      const second = finger(zone, video(), 2);
      first.down(190, 150);
      second.down(210, 150);

      // WHEN they spread to ten times their distance
      second.move(400, 150);

      // THEN the image is magnified 4 times, and no more
      expect(transformOf(video())).toContain("scale(4)");
    });

    it("the fingers that go together drag the image while they pinch", () => {
      // GIVEN two fingers 100 px apart, around the middle
      const { zone, video } = renderLive();
      const first = finger(zone, video(), 1);
      const second = finger(zone, video(), 2);
      first.down(150, 150);
      second.down(250, 150);

      // WHEN they spread to 200 px and the middle of the two moves 20 px to the left
      first.move(80, 150);
      second.move(280, 150);

      // THEN the image is magnified, and moved with them (the first point under the fingers follows them)
      expect(transformOf(video())).toBe("translate(-220px, -150px) scale(2)");
    });

    it("one finger drags the magnified image, and it stops at the edges", () => {
      // GIVEN an image magnified 2 times: it is moved by (-200, -150), the middle of its extent
      const { zone, video } = renderLive();
      zoomTwice(zone, video());
      expect(transformOf(video())).toBe("translate(-200px, -150px) scale(2)");

      // WHEN one finger drags it 50 px to the right
      const one = finger(zone, video(), 3);
      one.down(100, 100);
      one.move(150, 100);

      // THEN the image follows the finger
      expect(transformOf(video())).toBe("translate(-150px, -150px) scale(2)");

      // WHEN the finger goes far on, past the edge of the image
      one.move(900, 100);

      // THEN the image stops at its left edge: the zone stays covered
      expect(transformOf(video())).toBe("translate(0px, -150px) scale(2)");
    });

    it("lifting one finger of a pinch leaves the other to drag, with no jump", () => {
      // GIVEN two fingers that magnified the image 2 times and are still down
      const { zone, video } = renderLive();
      const first = finger(zone, video(), 1);
      const second = finger(zone, video(), 2);
      first.down(150, 150);
      second.down(250, 150);
      first.move(100, 150);
      second.move(300, 150);

      // WHEN the first is lifted, and the second drags 10 px to the left
      first.up();
      second.move(290, 150);

      // THEN the image is still 2 times, moved by those 10 px only
      expect(transformOf(video())).toBe("translate(-210px, -150px) scale(2)");
    });

    it("a third finger changes nothing", () => {
      // GIVEN two fingers that magnified the image 2 times and are still down
      const { zone, video } = renderLive();
      const first = finger(zone, video(), 1);
      const second = finger(zone, video(), 2);
      first.down(150, 150);
      second.down(250, 150);
      first.move(100, 150);
      second.move(300, 150);
      const setPointerCapture = Element.prototype.setPointerCapture as unknown as Mock<(pointerId: number) => void>;
      setPointerCapture.mockClear();

      // WHEN a third finger goes down, moves far, and lifts
      const third = finger(zone, video(), 3);
      third.down(10, 10);
      third.move(390, 290);
      third.up();

      // THEN the zoom is the same, and the zone did not capture it
      expect(transformOf(video())).toBe("translate(-200px, -150px) scale(2)");
      expect(setPointerCapture).not.toHaveBeenCalled();

      // AND the two first fingers go on pinching: spread to 300 px, the image is magnified 3 times
      first.move(50, 150);
      second.move(350, 150);
      expect(transformOf(video())).toBe("translate(-400px, -300px) scale(3)");
    });

    it("a finger cancelled in the middle of a pinch ends it, and the other drags with no jump", () => {
      // GIVEN two fingers that magnified the image 2 times and are still down
      const { zone, video } = renderLive();
      const first = finger(zone, video(), 1);
      const second = finger(zone, video(), 2);
      first.down(150, 150);
      second.down(250, 150);
      first.move(100, 150);
      second.move(300, 150);

      // WHEN the browser cancels the first finger, and the second drags 10 px to the left
      first.cancel();
      second.move(290, 150);

      // THEN the image is still 2 times, moved by those 10 px only
      expect(transformOf(video())).toBe("translate(-210px, -150px) scale(2)");
    });

    it("a finger that loses its capture is let go", () => {
      // GIVEN two fingers that magnified the image 2 times and are still down
      const { zone, video } = renderLive();
      const first = finger(zone, video(), 1);
      const second = finger(zone, video(), 2);
      first.down(150, 150);
      second.down(250, 150);
      first.move(100, 150);
      second.move(300, 150);

      // WHEN the second finger loses its capture with no end (the page took it, the zone left the document)
      second.lostCapture();
      first.move(110, 150);

      // THEN only the first finger is followed: it drags the image by its 10 px, it does not pinch
      expect(transformOf(video())).toBe("translate(-190px, -150px) scale(2)");
    });

    it("a finger whose capture fails is not followed", () => {
      // GIVEN an image magnified, and a browser that refuses to capture the pointer 2 (it is no longer active)
      const { zone, video } = renderLive();
      zoomTwice(zone, video());
      const setPointerCapture = Element.prototype.setPointerCapture as unknown as Mock<(pointerId: number) => void>;
      setPointerCapture.mockImplementation((pointerId) => {
        if (pointerId === 2) {
          throw new DOMException("No active pointer with that id.", "NotFoundError");
        }
      });

      // WHEN a finger goes down and drags, and the refused one goes down and moves far
      const first = finger(zone, video(), 1);
      const second = finger(zone, video(), 2);
      first.down(100, 100);
      second.down(300, 100);
      second.move(390, 100);
      first.move(130, 100);

      // THEN the refused finger is left out: the first one drags the image alone, it does not pinch
      expect(transformOf(video())).toBe("translate(-170px, -150px) scale(2)");
    });

    it("no panning at scale 1", () => {
      // GIVEN a live that is not magnified
      const { zone, video } = renderLive();

      // WHEN one finger drags the image
      const one = finger(zone, video(), 1);
      one.down(100, 100);
      one.move(300, 250);
      one.up();

      // THEN nothing moves
      expect(transformOf(video())).toBe("");
    });

    it("double tap resets the zoom", () => {
      // GIVEN an image magnified
      const { zone, video } = renderLive();
      zoomTwice(zone, video());
      expect(transformOf(video())).toContain("scale(2)");

      // WHEN the parent touches it twice, 100 ms apart
      tap(zone, video());
      act(() => {
        vi.advanceTimersByTime(100);
      });
      tap(zone, video());

      // THEN the image is back to its size
      expect(transformOf(video())).toBe("");
    });

    it("a double tap is two touches in less than 300 ms", () => {
      // GIVEN an image magnified
      const { zone, video } = renderLive();
      zoomTwice(zone, video());

      // WHEN two touches come a little more than 300 ms apart
      tap(zone, video());
      act(() => {
        vi.advanceTimersByTime(DOUBLE_TAP_MS + 1);
      });
      tap(zone, video());

      // THEN they are two single touches: the image stays magnified
      expect(DOUBLE_TAP_MS).toBe(300);
      expect(transformOf(video())).toContain("scale(2)");

      // WHEN a third touch comes just after the second
      act(() => {
        vi.advanceTimersByTime(DOUBLE_TAP_MS - 1);
      });
      tap(zone, video());

      // THEN the second and the third make a double touch
      expect(transformOf(video())).toBe("");
    });

    it("a single tap changes nothing, whatever the zoom", () => {
      // GIVEN a live that is not magnified, then one that is
      const { zone, video } = renderLive();
      tap(zone, video());
      expect(transformOf(video())).toBe("");
      act(() => {
        vi.advanceTimersByTime(1_000);
      });
      zoomTwice(zone, video());

      // WHEN one touch comes, and nothing follows
      tap(zone, video());
      act(() => {
        vi.advanceTimersByTime(1_000);
      });

      // THEN the zoom is the same
      expect(transformOf(video())).toBe("translate(-200px, -150px) scale(2)");
    });

    it("a drag is not a touch: two drags in a row do not reset", () => {
      // GIVEN an image magnified
      const { zone, video } = renderLive();
      zoomTwice(zone, video());

      // WHEN the parent drags it twice, 100 ms apart
      for (const x of [100, 130]) {
        const one = finger(zone, video(), 1);
        one.down(x, 100);
        one.move(x + 50, 100);
        one.up();
        act(() => {
          vi.advanceTimersByTime(100);
        });
      }

      // THEN it is still magnified
      expect(transformOf(video())).toContain("scale(2)");
    });

    it("a touch that is cancelled is not a touch", () => {
      // GIVEN an image magnified
      const { zone, video } = renderLive();
      zoomTwice(zone, video());

      // WHEN a finger goes down and the browser cancels it (it keeps the touch for itself), then a touch comes
      const cancelled = finger(zone, video(), 1);
      cancelled.down(200, 150);
      cancelled.cancel();
      act(() => {
        vi.advanceTimersByTime(100);
      });
      tap(zone, video());

      // THEN only one touch counted: the image stays magnified
      expect(transformOf(video())).toContain("scale(2)");
    });

    it("the two touches of a pinch do not make a double touch", () => {
      // GIVEN an image magnified by a pinch, whose two fingers were lifted one after the other
      const { zone, video } = renderLive();
      zoomTwice(zone, video());

      // WHEN a touch follows at once
      tap(zone, video());

      // THEN the pinch counted for no touch: this one is the first, and the image stays magnified
      expect(transformOf(video())).toContain("scale(2)");
    });

    it("takes the fingers of the image by pointer capture", () => {
      // GIVEN a live, and a browser that has pointer capture
      const { zone, video } = renderLive();
      const setPointerCapture = Element.prototype.setPointerCapture as unknown as Mock<(pointerId: number) => void>;

      // WHEN a finger goes down on the image
      finger(zone, video(), 7).down(100, 100);

      // THEN the zone captures it, so that its moves are followed outside the zone too
      expect(setPointerCapture).toHaveBeenCalledWith(7);
    });

    it("a new stream starts unzoomed", () => {
      // GIVEN an image magnified
      const { source, zone, video } = renderLive();
      zoomTwice(zone, video());
      expect(transformOf(video())).toContain("scale(2)");

      // WHEN the live opens a new stream (a new try)
      act(() => {
        source.set({ stream: fakeStream() });
      });

      // THEN the image is back to its size
      expect(transformOf(video())).toBe("");
    });

    it("leaves the zoom to the video only, not to what is shown over it", () => {
      // GIVEN an image magnified
      const { zone, video } = renderLive();
      zoomTwice(zone, video());

      // THEN the video carries the zoom, and nothing else in the zone has a style of its own (title, buttons, banners)
      expect(transformOf(video())).toContain("scale(2)");
      expect([...zone.querySelectorAll("[style]")]).toEqual([video()]);
    });

    it("the sound button still works, and its touches are the button's own", async () => {
      // GIVEN an image magnified
      const setPointerCapture = Element.prototype.setPointerCapture as unknown as Mock<(pointerId: number) => void>;
      const { zone, video } = renderLive();
      zoomTwice(zone, video());
      setPointerCapture.mockClear();
      const button = screen.getByRole("button", { name: "Son : activé" });

      // WHEN a finger touches the button (down, up, click), twice in a row, and drags on it
      const one = finger(zone, video(), 1);
      const notPrevented = one.down(10, 10, button);
      one.move(300, 200);
      one.up();
      fireEvent.click(button);
      one.down(10, 10, button);
      one.up();
      fireEvent.click(screen.getByRole("button", { name: "Son : coupé pour ce live" }));
      await settle();

      // THEN the button works: it went from on to muted to kept muted
      expect(screen.getByRole("button", { name: "Son : coupé et gardé" })).toBeInTheDocument();
      // AND the page did not take the touch: no capture, no `preventDefault`, no drag, no double touch
      expect(notPrevented).toBe(true);
      expect(setPointerCapture).not.toHaveBeenCalled();
      expect(transformOf(video())).toBe("translate(-200px, -150px) scale(2)");
    });

    it("touch for sound still works after a touch of the image", async () => {
      // GIVEN a live that started muted because the browser refused the sound
      vi.restoreAllMocks();
      const policy = { allowSound: false };
      stubPlay(policy);
      const { zone, video } = renderLive();
      await settle();
      expect(video().muted).toBe(true);

      // WHEN the parent touches the image once, then the prompt
      tap(zone, video());
      const setPointerCapture = Element.prototype.setPointerCapture as unknown as Mock<(pointerId: number) => void>;
      setPointerCapture.mockClear();
      policy.allowSound = true;
      const prompt = screen.getByRole("button", { name: "Toucher pour le son" });
      const one = finger(zone, video(), 1);
      const notPrevented = one.down(200, 150, prompt);
      one.up();
      fireEvent.click(prompt);
      await settle();

      // THEN the touch of the prompt was its own (not captured, not prevented)
      expect(notPrevented).toBe(true);
      expect(setPointerCapture).not.toHaveBeenCalled();
      // AND the sound is on, the prompt is gone, and the image has not been magnified
      expect(video().muted).toBe(false);
      expect(screen.queryByRole("button", { name: "Toucher pour le son" })).not.toBeInTheDocument();
      expect(transformOf(video())).toBe("");
    });

    it("a zone that changes size (a phone turned) brings the image back to its size", () => {
      // GIVEN an image magnified, and a browser that tells the size of the zone
      const resize = stubResizeObserver();
      const { zone, video } = renderLive();
      expect(resize.observe).toHaveBeenCalledWith(zone);
      resize.report(400, 300);
      zoomTwice(zone, video());
      expect(transformOf(video())).toContain("scale(2)");

      // WHEN the browser tells the same size again, nothing changed
      resize.report(400, 300);

      // THEN the image stays magnified
      expect(transformOf(video())).toContain("scale(2)");

      // WHEN the zone changes size (the phone goes to landscape)
      resize.report(300, 400);

      // THEN the image is back to its size
      expect(transformOf(video())).toBe("");
    });

    it("does not reset the zoom for the size the zone has when the observer starts", () => {
      // GIVEN a browser that tells the size of the zone once the observer started, after a pinch
      const resize = stubResizeObserver();
      const { zone, video } = renderLive();
      zoomTwice(zone, video());

      // WHEN that first size comes
      resize.report(400, 300);

      // THEN the image stays magnified
      expect(transformOf(video())).toContain("scale(2)");
    });

    it("stops observing the zone when the live goes away", () => {
      // GIVEN a live whose zone is observed
      const resize = stubResizeObserver();
      const { unmount } = renderLive();
      expect(resize.disconnect).not.toHaveBeenCalled();

      // WHEN the live goes away
      unmount();

      // THEN the observer is disconnected
      expect(resize.disconnect).toHaveBeenCalledTimes(1);
    });

    it("takes its listeners off the zone when the live goes away", () => {
      // GIVEN a live, and a touch that waits for a second one
      const { zone, video, unmount } = renderLive();
      const removed: string[] = [];
      const removeEventListener = zone.removeEventListener.bind(zone);
      vi.spyOn(zone, "removeEventListener").mockImplementation((type, listener, options) => {
        removed.push(type);
        removeEventListener(type, listener, options);
      });
      const setTimer = vi.spyOn(globalThis, "setTimeout");
      const clearTimer = vi.spyOn(globalThis, "clearTimeout");
      tap(zone, video());
      const waiting =
        setTimer.mock.results[setTimer.mock.calls.findIndex(([, delay]) => delay === DOUBLE_TAP_MS)]?.value;
      expect(waiting).toBeDefined();

      // WHEN the live goes away
      unmount();

      // THEN the pointer events are no longer listened to, and the wait for the second touch is dropped
      expect(removed.sort()).toEqual([
        "lostpointercapture",
        "pointercancel",
        "pointerdown",
        "pointermove",
        "pointerup",
      ]);
      expect(clearTimer).toHaveBeenCalledWith(waiting);
    });
  });
});

describe("LiveView, the climate", () => {
  const NO_SENSOR = {
    temperature_c: null,
    temperature_level: null,
    humidity: null,
    humidity_level: null,
    age_s: null,
  };

  it("shows the temperature and the humidity under the mode, and nothing else", () => {
    // GIVEN / WHEN
    renderLive();

    // THEN
    const line = screen.getByText(/19,4 °C/).parentElement!;
    expect(line.previousElementSibling).toHaveTextContent("Sieste");
    expect(screen.getByText(/48 %/)).toBeInTheDocument();
    expect(screen.queryByText(/mesuré/)).not.toBeInTheDocument();
    expect(line).toHaveAttribute("data-stale", "false");
  });

  it("greys the climate with the title when the state is old", () => {
    // GIVEN a silent babyphone
    streamIs({ status: "silent", lastMessageAt: Date.now() - 60_000, reachedSinceOpening: true });

    // WHEN
    renderLive();

    // THEN
    expect(screen.getByText(/19,4 °C/).parentElement).toHaveAttribute("data-stale", "true");
  });

  it("shows nothing without a sensor", () => {
    // GIVEN / WHEN
    renderLive({ state: makeState({ climate: NO_SENSOR }) });

    // THEN
    expect(screen.queryByText(/°C|%|Capteur/)).not.toBeInTheDocument();
  });

  it.each([[{ temperature_c: 52, hot: false }], [{ temperature_c: 82, hot: true }]])(
    "never shows the board: %j",
    (board) => {
      // GIVEN / WHEN
      renderLive({ state: makeState({ board }) });

      // THEN
      expect(screen.queryByText(/Babyphone :|chauffe/)).not.toBeInTheDocument();
    },
  );
});
