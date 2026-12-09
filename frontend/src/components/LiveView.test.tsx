import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, onTestFinished, vi } from "vitest";

import { getStateQueryKey } from "../api/generated/@tanstack/react-query.gen";
import type { StateOut } from "../api/generated";
import { DURABLE_CUT_MS } from "../connection/diagnosis.ts";
import { SOUND_KEPT_MUTED_KEY } from "../live/sound.ts";
import { fakeLiveSource, type FakeLiveSource, fakeStream } from "../test/fakeLiveSource.ts";
import { makeState } from "../test/stateFixture.ts";
import { LiveView } from "./LiveView.tsx";
import styles from "./LiveView.module.css";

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
  const { container } = render(
    <QueryClientProvider client={queryClient}>
      <LiveView session={source} />
    </QueryClientProvider>,
  );
  const video = (): HTMLVideoElement => container.querySelector("video")!;
  return { source, queryClient, video };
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
    renderLive({ source: fakeLiveSource({ status: "retrying", trouble: "broken", troubleSince: Date.now() }) });

    // THEN the banner says the live is broken on the babyphone
    expect(screen.getByRole("status")).toHaveTextContent("Le live est en panne sur le babyphone, nouvel essai…");
  });

  it("a live cut for 2 min shows the strong warning", () => {
    // GIVEN a live that was lost 2 min ago
    stubPlay({ allowSound: true });
    renderLive({
      source: fakeLiveSource({ status: "retrying", trouble: "broken", troubleSince: Date.now() - DURABLE_CUT_MS }),
    });

    // THEN the warning is the strong one
    expect(screen.getByRole("alert")).toHaveTextContent("Le live ne revient pas.");
    expect(screen.getByRole("alert")).toHaveTextContent("Les alertes continuent.");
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
});
