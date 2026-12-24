import { onTestFinished, vi } from "vitest";

import { fakeApi, type FakeRoute, useFakeApi } from "./fakeApi.ts";
import { type FakeWebRtc, fakeWebRtc } from "./fakeWebRtc.ts";
import { makeNest } from "./stateFixture.ts";

/** What `stubLive` gives: the fake WebRTC, and the relay the live talks to. */
export type FakeLive = FakeWebRtc & {
  /** What the relay answers to the next offer: a test changes it (`video: false` for a camera that is down). */
  answer: { sdp: string; video: boolean };
  /** The offers the relay received, in order. */
  offers: string[];
};

/**
 * Gives the app a live that connects to nothing, for the rest of the current test, for what opens a live by itself
 * (`useLiveSession` builds its session with the browser's `RTCPeerConnection` and `MediaStream`, and the relay is
 * asked by the generated client): the browser's connection and stream are those of `fakeWebRtc`, and the relay answers
 * `answer` (with video at first). Call it inside the test, before the app renders.
 *
 * `extraRoutes` is what the babyphone answers to the other requests of the screen (`useFakeApi` takes the same routes):
 * a screen that shows the live and asks for something else too gets both from the one fake API.
 */
export function stubLive(extraRoutes: Record<string, FakeRoute> = {}): FakeLive {
  const webrtc = fakeWebRtc();
  const live: FakeLive = { ...webrtc, answer: { sdp: "v=0 answer", video: true }, offers: [] };
  // `new RTCPeerConnection(config)` gives the object the constructor returns, when it is an object.
  vi.stubGlobal(
    "RTCPeerConnection",
    class {
      constructor(config: RTCConfiguration) {
        return webrtc.createPeerConnection(config);
      }
    },
  );
  vi.stubGlobal(
    "MediaStream",
    class {
      constructor() {
        return webrtc.createStream();
      }
    },
  );
  const routes: Record<string, FakeRoute> = {
    // The screens that ask which device this is get an answer; a test that cares gives its own.
    "GET /api/nest": { body: makeNest() },
    ...extraRoutes,
    "POST /api/live/offer": async (request: Request): Promise<Response> => {
      const { sdp } = (await request.json()) as { sdp: string };
      live.offers.push(sdp);
      return Response.json(live.answer);
    },
  };
  // The offer has its own `fetch` (it waits longer than the other requests): it wraps the one of the page.
  // eslint-disable-next-line react-hooks/rules-of-hooks -- test helper, not a hook
  useFakeApi(routes);
  vi.stubGlobal("fetch", fakeApi(routes));
  onTestFinished(() => {
    vi.unstubAllGlobals();
  });
  return live;
}
