import { useEffect, useRef, useState } from "react";

import { DayNight } from "../api/generated";
import { useScreenWakeLock } from "../connection/hooks.ts";
import { deviceStorage } from "../device/storage.ts";
import { loadSoundState, nextSoundState, saveSoundState, type SoundState } from "../live/sound.ts";
import { type LiveSource, useLiveSnapshot } from "../live/useLiveSession.ts";
import { usePinchZoom } from "../live/usePinchZoom.ts";
import { modeTitle, remainingSeconds } from "../state/babyphone.ts";
import { useBabyphoneState, useNow, useStreamSnapshot } from "../state/hooks.ts";
import { isOldState } from "../state/stateStream.ts";
import { ClimateLine } from "./ClimateLine.tsx";
import { DayNightToggle } from "./DayNightToggle.tsx";
import { FailureWarning } from "./FailureWarning.tsx";
import styles from "./LiveView.module.css";
import { useRegisterLiveView } from "./liveViews.ts";
import { ProblemBanner } from "./ProblemBanner.tsx";
import { RebootButton } from "./RebootButton.tsx";
import { SoundButton } from "./SoundButton.tsx";
import { useMediaQuery, WIDE_QUERY } from "./useMediaQuery.ts";

/**
 * Starts the video. `false` when the browser refuses to play it with its sound until the parent has touched the page
 * (`NotAllowedError`: its autoplay policy); `true` otherwise. Any other failure is logged, not thrown: it is not about
 * the sound, and the live retries by itself. An `AbortError` is not even logged: it is what a pending request gets when
 * the stream changes.
 *
 * https://developer.mozilla.org/en-US/docs/Web/API/HTMLMediaElement/play
 * https://developer.mozilla.org/en-US/docs/Web/Media/Guides/Autoplay
 */
async function play(video: HTMLVideoElement): Promise<boolean> {
  try {
    await video.play();
    return true;
  } catch (error) {
    if (error instanceof DOMException && error.name === "NotAllowedError") {
      return false;
    }
    // `AbortError`: a new stream (or none) was given to the element while the request was pending, as meant.
    if (!(error instanceof DOMException && error.name === "AbortError")) {
      console.warn("The live could not be played.", error);
    }
    return true;
  }
}

/**
 * Starts the video with the sound the screen wants. When the browser refuses (`play`), the image plays muted instead
 * and `onRefused` is called, to ask the parent for a touch. Nothing is done for a start that `isStale` calls out of
 * date: the video element plays something else by then.
 */
async function startVideo(video: HTMLVideoElement, isStale: () => boolean, onRefused: () => void): Promise<void> {
  if ((await play(video)) || isStale()) {
    return;
  }
  // https://developer.mozilla.org/en-US/docs/Web/API/HTMLMediaElement/muted
  video.muted = true;
  onRefused();
  await play(video);
}

type LiveViewProps = {
  /** The live to show: a `LiveSession`, opened and closed by whoever holds it (`useLiveSession`). */
  session: LiveSource;
};

/**
 * The live: the image and the sound of the camera, with over the image the mode of the babyphone, the temperature and
 * the humidity of the room, the gravest failure of the babyphone with the restart that may repair it (on a wide screen
 * the restart is on the state, next to the live), why the live is cut if it is, "Caméra indisponible, son seul" when
 * only the sound arrives, the button of the sound and the switch of the day and the night. It keeps the screen on for
 * as long as the live is open.
 *
 * The zoom (`usePinchZoom`): the zone of the live is the whole screen of it, and the fingers magnify the image from 1 to
 * 4 times, drag it, and bring it back to its size with a double touch. Only the video is magnified: the title, the
 * messages and the buttons stay where they are, and a finger that goes down on a button is the button's.
 *
 * The sound: the live tries to start with it. When the browser refuses, the image starts muted with a large "Toucher
 * pour le son", whose touch puts the sound on. The state of the button (on, muted for this live, muted and kept by the
 * device) starts from what the device kept. Unmuting happens inside the touch of the parent, which is what a browser
 * waits for.
 *
 * The live says why it is cut over its image (`ProblemBanner`): it tells the banners of the app that it is on the
 * screen (`useRegisterLiveView`), so that they do not say it a second time.
 */
export function LiveView({ session }: LiveViewProps) {
  useRegisterLiveView();
  const wide = useMediaQuery(WIDE_QUERY);
  const { status, stream, trouble, troubleSince } = useLiveSnapshot(session);
  const { state, receivedAt } = useBabyphoneState();
  const now = useNow();
  // The title is the state of the last message: greyed when it may be an old one (silent, or reconnecting).
  const oldState = isOldState(useStreamSnapshot());
  const videoRef = useRef<HTMLVideoElement>(null);
  const zoneRef = useRef<HTMLDivElement>(null);
  const zoom = usePinchZoom(zoneRef);
  const [sound, setSound] = useState<SoundState>(() => {
    const storage = deviceStorage();
    return storage === null ? "on" : loadSoundState(storage);
  });
  // The stream for which the browser refused the sound: a new stream (a new live) tries the sound again. A refusal only
  // counts while the sound is on: one that comes late, after the parent pressed the button to mute, is about a sound
  // nobody wants any more.
  const [refusedStream, setRefusedStream] = useState<MediaStream | null>(null);
  const refused = sound === "on" && stream !== null && refusedStream === stream;
  const muted = sound !== "on" || refused;

  // The video element plays the stream of the live, and starts at once: the stream exists before its tracks, so that
  // the browser decides on the sound as early as it can. `muted` was already set by React when this runs.
  // https://react.dev/reference/react/useEffect
  // https://developer.mozilla.org/en-US/docs/Web/API/HTMLMediaElement/srcObject
  useEffect(() => {
    const video = videoRef.current;
    if (video === null) {
      return;
    }
    video.srcObject = stream;
    if (stream === null) {
      return;
    }
    // A result that comes after the stream was replaced or dropped is not about the video that is playing now.
    let stale = false;
    void startVideo(
      video,
      () => stale,
      () => setRefusedStream(stream),
    );
    return () => {
      stale = true;
    };
  }, [stream]);

  // When the live receives something, the start is checked again: the stream was empty when the video started, and a
  // browser may judge the sound only once the sound track is there, and stop a video it had let start.
  const receiving = status === "playing" || status === "audio-only";
  useEffect(() => {
    const video = videoRef.current;
    if (!receiving || video === null || stream === null) {
      return;
    }
    let stale = false;
    void startVideo(
      video,
      () => stale,
      () => setRefusedStream(stream),
    );
    return () => {
      stale = true;
    };
  }, [receiving, stream]);

  // A new stream (a new try of the live) starts unzoomed.
  const resetZoom = zoom.reset;
  useEffect(() => {
    resetZoom();
  }, [stream, resetZoom]);

  // Open, whatever it plays: connecting, playing, sound alone, or trying again.
  useScreenWakeLock(status !== "idle" && status !== "closed");

  // The state of the button follows the press, and the video follows it inside the press (a browser wants the touch).
  const pressSound = (): void => {
    const next = nextSoundState(sound);
    setSound(next);
    const storage = deviceStorage();
    if (storage !== null) {
      saveSoundState(storage, next);
    }
    // The parent chose: a refusal of the browser is no longer what the screen is about.
    setRefusedStream(null);
    const video = videoRef.current;
    if (video === null) {
      return;
    }
    video.muted = next !== "on";
    if (next === "on") {
      void play(video).then((allowed) => {
        if (!allowed) {
          video.muted = true;
          setRefusedStream(stream);
        }
      });
    }
  };

  // The large prompt: unmute and play inside the touch.
  const touchForSound = (): void => {
    const video = videoRef.current;
    if (video === null) {
      return;
    }
    video.muted = false;
    void play(video).then((allowed) => {
      if (allowed) {
        setRefusedStream(null);
      } else {
        video.muted = true;
        void play(video);
      }
    });
  };

  const night = state?.camera.day_night === DayNight.NIGHT;
  const title =
    state === undefined
      ? null
      : modeTitle(
          state,
          remainingSeconds(state.countdown_remaining_s, receivedAt, now),
          remainingSeconds(state.startup_remaining_s, receivedAt, now),
        );

  return (
    <div ref={zoneRef} className={styles.live}>
      <div className={styles.stage}>
        {/* `playsInline`: on an iPhone, the video plays in the page and not in full screen. The sound is handled
            above (`muted` is a property of the element, React sets it). */}
        {/* https://developer.mozilla.org/en-US/docs/Web/HTML/Reference/Elements/video#playsinline */}
        {/* https://developer.mozilla.org/en-US/docs/Web/CSS/filter-function/grayscale */}
        {/* `style`: the zoom, on the video alone. */}
        <video
          ref={videoRef}
          className={night ? `${styles.video} ${styles.night}` : styles.video}
          style={zoom.style}
          playsInline
          autoPlay
          muted={muted}
        />
      </div>
      <div className={styles.top}>
        <div className={styles.heading}>
          {title !== null && (
            <p className={styles.mode} data-stale={oldState}>
              {title}
            </p>
          )}
          {state !== undefined && (
            <ClimateLine climate={state.climate} receivedAt={receivedAt} compact stale={oldState} />
          )}
        </div>
        <div className={styles.failure}>
          <FailureWarning />
          {!wide && <RebootButton overImage />}
        </div>
        <ProblemBanner liveTrouble={trouble} troubleSince={troubleSince} />
        {(status === "idle" || status === "connecting" || status === "closed") && (
          <p role="status" className={styles.notice}>
            Connexion au live…
          </p>
        )}
        {status === "audio-only" && (
          <p role="status" className={styles.notice}>
            Caméra indisponible, son seul
          </p>
        )}
      </div>
      {refused && (
        <button type="button" className={styles.touchForSound} onClick={touchForSound}>
          Toucher pour le son
        </button>
      )}
      <div className={styles.controls}>
        <DayNightToggle />
        <SoundButton state={sound} onPress={pressSound} />
      </div>
    </div>
  );
}
