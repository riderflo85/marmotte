import { expect, type Locator, type Page, type Route, test } from "@playwright/test";

import type {
  ChooseNetworkIn,
  ErrorOut,
  GetNearbyNetworksResponse,
  GetNestResponse,
  GetNetworksResponse,
  GetPairingResponse,
  GetPreferencesResponse,
  GetSetupWifiResponse,
  GetStateResponse,
  GetVapidKeyResponse,
  JoinNestIn,
  ListPhonesResponse,
  LiveOfferIn,
  NestOut,
  PostEndResponse,
  PostInvitationResponse,
  PostJoinResponse,
  PostMicTestResponse,
  PostNestResponse,
  PostNetworkResponse,
  PostOfferResponse,
  PostPhoneRemovalResponse,
  PostSetupWifiJoinResponse,
  PostSiesteResponse,
  PostSilentResponse,
  SiesteIn,
  StateOut,
} from "../src/api/generated";
import { WELCOME_DONE_KEY } from "../src/device/identity.ts";
import { makeNearby } from "../src/test/nearbyFixture.ts";
import { makeNest, makeNetworks, makePreferences } from "../src/test/stateFixture.ts";

/** The invitation code that the fake babyphone gives, and the only one it lets in. */
export const INVITATION_CODE = "ABC234";

/** Wrong codes the babyphone takes before the caller has to wait, and that wait (`nest/utils/attempts.py`). */
const MAX_ATTEMPTS = 5;
const ATTEMPTS_WAIT_S = 300;

/** What the setup page reads on a babyphone that just opened its setup Wi-Fi. */
export const SETUP_WIFI: GetSetupWifiResponse = {
  networks: [makeNearby({ ssid: "Maison", saved: true }), makeNearby()],
  scanning: false,
  joining: null,
  last_failure: null,
  app_url: "https://marmotte.example",
  certificate_ends_at: null,
};

/** What a journey starts from. */
export type Scenario = {
  /** The state of the babyphone: `GET /api/state` and the stream of events give it (`setState` changes it). */
  state: StateOut;
  /** The babyphone does not answer: its requests stay open and are never answered (`setSilent` changes it). */
  silent?: boolean;
  /** Whether the first launch is over on this device. `true` unless the journey is the first launch itself. */
  welcomeDone?: boolean;
  /**
   * Whether the babyphone knows this device (`true` by default). If not, every closed route answers 401 `not_paired`
   * until the device has created or joined the nest.
   */
  paired?: boolean;
  /** For a device that is not paired: whether a nest exists (`true` by default). */
  nestExists?: boolean;
  /** The nest as this device reads it (`makeNest()` by default). */
  nest?: NestOut;
  /** The saved networks as the app reads them (`makeNetworks()` by default): an addition or a removal changes them. */
  networks?: Omit<GetNetworksResponse, "setup_open">;
  /** What the setup page reads. Given, the babyphone is on its setup Wi-Fi: the pairing and the networks say so. */
  setupWifi?: GetSetupWifiResponse;
};

/** What a journey holds of the faked babyphone. */
export type FakeBabyphone = {
  /** Changes the state that the babyphone gives: the app has it at its next read, within a second for the stream. */
  setState(state: StateOut): void;
  /** Changes the saved networks, as when the babyphone ends an attempt. */
  setNetworks(networks: Omit<GetNetworksResponse, "setup_open">): void;
  /** Changes what the setup page reads; `undefined` closes the setup Wi-Fi. */
  setSetupWifi(setupWifi: GetSetupWifiResponse | undefined): void;
  /** Makes the babyphone stop answering (`true`: the requests that come stay open), or answer again (`false`). */
  setSilent(silent: boolean): void;
  /** Another device removes this one from the nest: from now on, its key is refused. */
  removeThisDevice(): void;
  /** The requests of the app, in order: `GET /api/state`, or `POST /api/modes/sieste {"countdown_s":30}` with a body. */
  requests(): string[];
};

/** What the page does in place of the browser: a live that works, and timeouts that follow the clock of Playwright. */
function installFakeBrowser(): void {
  // The timeouts of the app's requests (`AbortSignal.timeout`, 8 s and 25 s) are the browser's own: they would count
  // real seconds, out of reach of the clock of Playwright. This one counts on `setTimeout`, which the clock drives.
  // https://developer.mozilla.org/en-US/docs/Web/API/AbortSignal/timeout_static
  AbortSignal.timeout = (milliseconds: number): AbortSignal => {
    const controller = new AbortController();
    setTimeout(() => controller.abort(new DOMException("The operation timed out.", "TimeoutError")), milliseconds);
    return controller.signal;
  };

  // The image of the babyphone: a canvas that changes all the time, so that its track keeps sending frames.
  let canvas: HTMLCanvasElement | null = null;
  function videoTrack(): MediaStreamTrack {
    if (canvas === null) {
      const drawn = document.createElement("canvas");
      drawn.width = 320;
      drawn.height = 180;
      const context = drawn.getContext("2d");
      if (context === null) {
        throw new Error("The canvas of the fake camera has no 2D context.");
      }
      let frame = 0;
      setInterval(() => {
        frame += 1;
        context.fillStyle = `hsl(${(frame * 7) % 360} 60% 45%)`;
        context.fillRect(0, 0, 320, 180);
        context.fillStyle = "#fff";
        context.fillRect((frame * 4) % 300, 80, 20, 20);
      }, 40);
      canvas = drawn;
    }
    // https://developer.mozilla.org/en-US/docs/Web/API/HTMLCanvasElement/captureStream
    return canvas.captureStream(25).getVideoTracks()[0];
  }

  // A connection that does what the app asks of the real one: an offer, an answer applied, a track, a connection made,
  // and statistics whose `framesDecoded` grows (the app judges the image frozen otherwise). The fields are set in the
  // constructor, not as class fields: Playwright sends this function to the page as text.
  // https://developer.mozilla.org/en-US/docs/Web/API/RTCPeerConnection
  let connections = 0;
  class FakePeerConnection extends EventTarget {
    connectionState: RTCPeerConnectionState;
    iceGatheringState: RTCIceGatheringState;
    localDescription: { type: "offer"; sdp: string } | null;
    ontrack: ((event: { track: MediaStreamTrack }) => void) | null;
    onconnectionstatechange: (() => void) | null;
    frames: number;
    number: number;

    constructor(configuration?: RTCConfiguration) {
      super();
      // No request leaves the app: a live with an ICE server would ask a STUN server somewhere on the internet.
      if (configuration?.iceServers !== undefined && configuration.iceServers.length > 0) {
        throw new Error("The live must not use an ICE server: no request may leave the local network.");
      }
      connections += 1;
      this.number = connections;
      this.connectionState = "new";
      this.iceGatheringState = "complete";
      this.localDescription = null;
      this.ontrack = null;
      this.onconnectionstatechange = null;
      this.frames = 0;
    }

    addTransceiver(): void {
      // Nothing to keep: the connection gets the image whatever was asked.
    }

    // A new offer for each connection: the relay posts an offer to go2rtc once, so the same one must never come twice.
    async createOffer(): Promise<{ type: "offer"; sdp: string }> {
      return { type: "offer", sdp: `v=0\r\ns=offer of the fake connection ${this.number}\r\n` };
    }

    async setLocalDescription(description: { type: "offer"; sdp: string }): Promise<void> {
      this.localDescription = description;
    }

    async setRemoteDescription(): Promise<void> {
      // The answer is applied: the image arrives, then the connection is made, a moment after (as with a network).
      setTimeout(() => {
        if (this.connectionState === "closed") {
          return;
        }
        const track = videoTrack();
        this.ontrack?.({ track });
        this.connectionState = "connected";
        this.onconnectionstatechange?.();
        this.dispatchEvent(new Event("connectionstatechange"));
      }, 50);
    }

    // https://developer.mozilla.org/en-US/docs/Web/API/RTCPeerConnection/getStats
    // https://developer.mozilla.org/en-US/docs/Web/API/RTCInboundRtpStreamStats/framesDecoded
    async getStats(): Promise<Map<string, Record<string, unknown>>> {
      if (this.connectionState === "connected") {
        this.frames += 25;
      }
      return new Map([
        [
          "video-in",
          {
            id: "video-in",
            type: "inbound-rtp",
            kind: "video",
            framesDecoded: this.frames,
            bytesReceived: this.frames * 1_000,
          },
        ],
      ]);
    }

    close(): void {
      this.connectionState = "closed";
    }
  }
  // WebKit also has the old name.
  Object.defineProperty(window, "RTCPeerConnection", { configurable: true, writable: true, value: FakePeerConnection });
  Object.defineProperty(window, "webkitRTCPeerConnection", {
    configurable: true,
    writable: true,
    value: FakePeerConnection,
  });
}

/**
 * Puts a babyphone that does not exist in place of the real one, for the page of a journey: the requests to its API are
 * answered by this module, the stream of events included, and the browser gets a live that works (`installFakeBrowser`).
 *
 * The page may not reach anything outside its own origin (a font, a script, a STUN server): a request that does makes
 * the test fail. It fails too when the app asks the babyphone for something that this module does not know.
 *
 * - The stream is answered the way the real one is, a state at each connection, except that it then ends (with
 *   `retry: 1000`): the browser connects again every second, and gets the state of the moment.
 * - A launch, an end, a micro test and the removal of a device change the state, as the babyphone does.
 * - The pairing answers as the babyphone does, except that it takes any label and security code: only the invitation
 *   code is checked. The rules that refuse a removal are left to the tests of the back.
 * - `silent`: a request stays open for ever, so that the app's own limits apply (8 s for a request, 20 s of silence on the
 *   stream). Use the clock of Playwright (`page.clock.install()` before `page.goto`) to get past them.
 */
export async function installFakeBabyphone(page: Page, scenario: Scenario): Promise<FakeBabyphone> {
  let state = scenario.state;
  let silent = scenario.silent ?? false;
  let paired = scenario.paired ?? true;
  let nestExists = scenario.nestExists ?? true;
  let wrongCodes = 0;
  let networks = scenario.networks ?? makeNetworks();
  let setupWifi = scenario.setupWifi;
  const requests: string[] = [];
  const offers = new Set<string>();

  const baseURL = test.info().project.use.baseURL;
  if (baseURL === undefined) {
    throw new Error("The project has no baseURL: the journeys cannot tell the origin of the app.");
  }
  const origin = new URL(baseURL).origin;

  // The browser of the page: the live and the timeouts, then the end of the first launch unless the journey is the first
  // launch. Both run before the scripts of the page, at each load.
  // https://playwright.dev/docs/api/class-page#page-add-init-script
  await page.addInitScript(installFakeBrowser);
  if (scenario.welcomeDone !== false) {
    await page.addInitScript((key: string) => {
      try {
        // The value that the app keeps once the first launch is over (`setWelcomeDone`).
        window.localStorage.setItem(key, "true");
      } catch {
        // A page without an origin (`about:blank`) has no storage: there is nothing to mark.
      }
    }, WELCOME_DONE_KEY);
  }

  // Nothing leaves the app's own origin: a request to another one fails the test, and is cut.
  // https://playwright.dev/docs/api/class-page#page-route
  await page.route(
    (url) => url.origin !== origin,
    async (route) => {
      expect.soft(new URL(route.request().url()).origin, "The app requested a URL outside its own origin").toBe(origin);
      await route.abort("blockedbyclient");
    },
  );

  // The body of an answer has the type that the API declares for it (`T` is the generated type of the response, given by
  // each case below), so that a fake cannot drift from the API without `tsc` saying so.
  const reply = <T>(route: Route, json: T, status = 200): Promise<void> => route.fulfill({ status, json });

  // The API of the babyphone is answered here. A request that is not fulfilled stays open.
  // https://playwright.dev/docs/network#modify-requests
  // https://playwright.dev/docs/api/class-route#route-fulfill
  await page.route(
    (url) => url.origin === origin && url.pathname.startsWith("/api/"),
    async (route) => {
      const request = route.request();
      const key = `${request.method()} ${new URL(request.url()).pathname}`;
      const body = request.postData();
      requests.push(body === null ? key : `${key} ${body}`);
      if (silent) {
        // Never answered: the request stays open.
        return;
      }

      // Only the ways into the nest and the setup page answer a device that is not paired.
      if (!paired && !/^\/api\/(pairing|setup-wifi)/.test(new URL(request.url()).pathname)) {
        return reply<ErrorOut>(route, { code: "not_paired", detail: "This device is not paired." }, 401);
      }

      const removal = /^POST \/api\/phones\/(\d+)\/remove$/.exec(key);
      if (removal !== null) {
        const id = Number(removal[1]);
        state = { ...state, recipients: state.recipients.filter((phone) => phone.id !== id) };
        return reply<PostPhoneRemovalResponse>(route, undefined, 204);
      }

      const networkRemoval = /^POST \/api\/networks\/([^/]+)\/remove$/.exec(key);
      if (networkRemoval !== null) {
        const id = decodeURIComponent(networkRemoval[1]);
        networks = { ...networks, saved: networks.saved.filter((network) => network.id !== id) };
        return route.fulfill({ status: 204 });
      }

      switch (key) {
        case "GET /api/pairing":
          return reply<GetPairingResponse>(route, { nest_exists: nestExists, setup_open: setupWifi !== undefined });
        case "POST /api/pairing/nest":
          if (nestExists) {
            return reply<ErrorOut>(route, { code: "nest_exists", detail: "The nest already exists." }, 409);
          }
          nestExists = true;
          paired = true;
          return reply<PostNestResponse>(route, { phone_id: 1, receives_alerts: false }, 201);
        case "POST /api/pairing/join": {
          if (wrongCodes >= MAX_ATTEMPTS) {
            // The fake has no clock: the wait is over at the next try, which the app only sends once its own is.
            wrongCodes = 0;
            return reply<ErrorOut>(
              route,
              { code: "too_many_attempts", detail: "Too many wrong attempts.", retry_after_s: ATTEMPTS_WAIT_S },
              429,
            );
          }
          const { invitation_code: code } = JSON.parse(body ?? "{}") as Partial<JoinNestIn>;
          if (code !== INVITATION_CODE) {
            wrongCodes += 1;
            return reply<ErrorOut>(
              route,
              { code: "pairing_refused", detail: "These codes do not open the nest." },
              409,
            );
          }
          paired = true;
          return reply<PostJoinResponse>(route, { phone_id: 2, receives_alerts: false }, 201);
        }
        case "POST /api/nest/invitations":
          return reply<PostInvitationResponse>(
            route,
            { code: INVITATION_CODE, expires_in_s: 300, app_url: origin },
            201,
          );
        case "GET /api/state":
          return reply<GetStateResponse>(route, state);
        case "GET /api/state/events":
          // A state at the connection, then the end of the stream: the browser connects again after `retry`.
          // https://developer.mozilla.org/en-US/docs/Web/API/Server-sent_events/Using_server-sent_events#event_stream_format
          // https://developer.mozilla.org/en-US/docs/Web/API/EventSource
          return route.fulfill({
            status: 200,
            headers: { "content-type": "text/event-stream", "cache-control": "no-cache" },
            body: `retry: 1000\ndata: ${JSON.stringify(state satisfies GetStateResponse)}\n\n`,
          });
        case "GET /api/preferences":
          return reply<GetPreferencesResponse>(route, makePreferences());
        case "GET /api/networks":
          return reply<GetNetworksResponse>(route, { ...networks, setup_open: setupWifi !== undefined });
        case "GET /api/networks/nearby": {
          const nearby = ["Maison", "Livebox-1234"].map((ssid) =>
            makeNearby({ ssid, saved: networks.saved.some((network) => network.ssid === ssid) }),
          );
          return reply<GetNearbyNetworksResponse>(route, { networks: nearby, scanning: false });
        }
        // On the setup Wi-Fi the network is joined now, and saved once that works; elsewhere it is only saved.
        case "POST /api/networks": {
          const { ssid } = JSON.parse(body ?? "{}") as ChooseNetworkIn;
          const joining = setupWifi !== undefined;
          networks = joining
            ? { ...networks, joining: ssid, last_failure: null }
            : { ...networks, saved: [...networks.saved, { id: ssid, ssid, in_use: false }] };
          return reply<PostNetworkResponse>(route, { joining }, 202);
        }
        case "GET /api/setup-wifi":
          if (setupWifi === undefined) {
            return reply<ErrorOut>(route, { code: "setup_wifi_closed", detail: "The setup Wi-Fi is closed." }, 403);
          }
          return reply<GetSetupWifiResponse>(route, setupWifi);
        // As the babyphone: every reading says the attempt until it ends, and the failure of the one before is gone.
        case "POST /api/setup-wifi/join": {
          const { ssid } = JSON.parse(body ?? "{}") as ChooseNetworkIn;
          if (setupWifi !== undefined) {
            setupWifi = { ...setupWifi, joining: ssid, last_failure: null };
          }
          return reply<PostSetupWifiJoinResponse>(route, { joining: true }, 202);
        }
        // The searches and the reports of a gesture: taken, with nothing to answer.
        case "POST /api/networks/scan":
        case "POST /api/setup-wifi/scan":
          return route.fulfill({ status: 202 });
        case "POST /api/networks/touch":
        case "POST /api/setup-wifi/touch":
          return route.fulfill({ status: 204 });
        case "GET /api/nest":
          return reply<GetNestResponse>(route, scenario.nest ?? makeNest());
        case "GET /api/phones":
          return reply<ListPhonesResponse>(route, state.recipients);
        case "GET /api/notifications/vapid-key":
          return reply<GetVapidKeyResponse>(route, { public_key: "fake-vapid-key" });
        case "POST /api/live/offer": {
          const { sdp } = JSON.parse(body ?? "{}") as Partial<LiveOfferIn>;
          expect
            .soft(
              sdp !== undefined && !offers.has(sdp),
              "The live posted an offer twice: each try needs its own connection and its own offer",
            )
            .toBe(true);
          if (sdp !== undefined) {
            offers.add(sdp);
          }
          return reply<PostOfferResponse>(route, { sdp: "v=0\r\ns=fake answer\r\n", video: true });
        }
        case "POST /api/modes/sieste": {
          const { countdown_s: countdown } = JSON.parse(body ?? "{}") as SiesteIn;
          state = { ...state, mode: "countdown", service: "sieste", countdown_remaining_s: countdown ?? 45 };
          return reply<PostSiesteResponse>(route, state);
        }
        case "POST /api/modes/silent":
          state = { ...state, mode: "silent", service: "silent", countdown_remaining_s: null };
          return reply<PostSilentResponse>(route, state);
        case "POST /api/modes/end":
          state = { ...state, mode: "setup", service: "none", countdown_remaining_s: null };
          return reply<PostEndResponse>(route, state);
        // As the babyphone: 202 with no body when a restart may repair something. The journey drives what follows.
        case "POST /api/reboot":
          if (!state.reboot_allowed) {
            return reply<ErrorOut>(
              route,
              { code: "reboot_not_needed", detail: "The babyphone cannot be restarted now." },
              409,
            );
          }
          return route.fulfill({ status: 202 });
        case "POST /api/mic-test":
          state = { ...state, mic_test: { state: "running", remaining_s: 5 } };
          return reply<PostMicTestResponse>(route, state, 202);
        default:
          expect
            .soft(false, `The fake babyphone has no answer for ${key} (add one if the app is meant to ask for it)`)
            .toBe(true);
          return reply<ErrorOut>(route, { code: "not_found", detail: "Unknown to the fake babyphone." }, 404);
      }
    },
  );

  return {
    setState(next) {
      state = next;
    },
    setNetworks(next) {
      networks = next;
    },
    setSetupWifi(next) {
      setupWifi = next;
    },
    setSilent(next) {
      silent = next;
    },
    removeThisDevice() {
      paired = false;
    },
    requests() {
      return [...requests];
    },
  };
}

/**
 * The live of the page, where the mode is written over the image: the live pane of a wide screen (a region named "Live"),
 * or the whole screen of a phone on `/live` (`data-bleed`, which takes the margins of the shell off). It leaves out the
 * state screen that a wide screen shows beside it, which writes the mode too.
 */
export function liveScreen(page: Page): Locator {
  return page.getByRole("region", { name: "Live" }).or(page.locator("[data-bleed]"));
}

/**
 * Checks that the live of the page shows an image: the video is there, "Connexion au live…" is gone (the connection made
 * and the frames counted by the app, from the statistics of the fake connection), and the video plays a stream that holds
 * a live track of the camera.
 *
 * Chromium also gives the size of the image, which proves a frame reached the video. The WebKit that Playwright runs on
 * Linux does not size a video to which a track is added after the stream was given to it, which is what the app does
 * (the tracks come after the answer): there the image itself is checked on the devices.
 */
export async function expectLivePlaying(page: Page): Promise<void> {
  const video = page.locator("video");
  await expect(video).toBeVisible();
  await expect(page.getByText("Connexion au live…")).toBeHidden();
  await expect
    .poll(() =>
      video.evaluate((element: HTMLVideoElement) =>
        element.srcObject instanceof MediaStream
          ? element.srcObject.getVideoTracks().filter((track) => track.readyState === "live").length
          : 0,
      ),
    )
    .toBe(1);
  if (page.context().browser()?.browserType().name() === "chromium") {
    await expect.poll(() => video.evaluate((element: HTMLVideoElement) => element.videoWidth)).toBeGreaterThan(0);
  }
}
