import { useRouterState } from "@tanstack/react-router";
import { useState } from "react";
import { createPortal } from "react-dom";

import type { StateOut } from "../api/generated";
import { ALARM_MESSAGE } from "../connection/diagnosis.ts";
import { useAlarm } from "../connection/hooks.ts";
import { appUpdate, useAppUpdateWaiting } from "../pwa/update.ts";
import { useBabyphoneState, usePairing } from "../state/hooks.ts";
import { modeChangeText } from "../state/modeChange.ts";
import { isOwnModeChange } from "../state/ownActions.ts";
import styles from "./Banners.module.css";
import { useLiveViewShown } from "./liveViews.ts";
import { SetupWifiBanner } from "./network/SetupWifiBanner.tsx";
import { NotificationsReminder } from "./NotificationsReminder.tsx";
import { ProblemBanner } from "./ProblemBanner.tsx";

/**
 * The alarm: the babyphone has said nothing for 2 min while in service. A large message, "Arrêter l'alarme", and, when
 * the browser has not been allowed to make a sound yet (nobody touched the page since it opened: an iPhone), the way
 * to allow it.
 *
 * It is drawn in the body, outside the flow of the banners, and above everything: the live of a phone turned sideways
 * covers the whole screen over the shell (`WatchLayout.module.css`), and the alarm must still be seen and stopped
 * there.
 *
 * https://react.dev/reference/react-dom/createPortal
 */
function AlarmBanner() {
  const alarm = useAlarm();
  if (!alarm.ringing) {
    return null;
  }
  return createPortal(
    <div className={styles.alarm} role="alert">
      <p className={styles.alarmTitle}>{ALARM_MESSAGE}</p>
      {!alarm.audioUnlocked && <p>Touche l'écran une fois pour que l'alarme puisse sonner</p>}
      <button type="button" className={styles.alarmStop} onClick={alarm.stop}>
        Arrêter l'alarme
      </button>
    </div>,
    document.body,
  );
}

/**
 * The last change of the mode that came from another device, as a text to show (`null`: nothing to show), and how to
 * dismiss it.
 *
 * A change is seen between two states of the cache; it comes "from elsewhere" when this device did not ask for it,
 * which `isOwnModeChange` tells from the moment the new state was received (`dataUpdatedAt`), not the moment it is
 * drawn. A change of this device's own clears what an older change from elsewhere left on the screen: that text would
 * no longer be true. The first state of the app is no change.
 *
 * https://tanstack.com/query/latest/docs/framework/react/reference/useQuery
 * https://react.dev/learn/you-might-not-need-an-effect#adjusting-some-state-when-a-prop-changes
 */
function useModeChangeNotice(): { text: string | null; dismiss: () => void } {
  const { state, receivedAt } = useBabyphoneState();
  const [seen, setSeen] = useState<StateOut | undefined>(state);
  const [text, setText] = useState<string | null>(null);
  if (state !== seen) {
    // State adjusted while rendering: the state is the one of the cache, and what follows from a change is not an
    // effect.
    setSeen(state);
    if (seen !== undefined && state !== undefined) {
      const change = modeChangeText(seen, state);
      if (change !== null) {
        setText(isOwnModeChange(receivedAt) ? null : change);
      }
    }
  }
  return { text, dismiss: () => setText(null) };
}

/** The mode changed without this device asking (another parent, a restart): said, and the screen stays where it is. */
function ModeChangeBanner() {
  const { text, dismiss } = useModeChangeNotice();
  if (text === null) {
    return null;
  }
  return (
    <div className={styles.banner} role="status">
      <p className={styles.bannerText}>{text}</p>
      <button type="button" className={styles.dismiss} onClick={dismiss}>
        Fermer
      </button>
    </div>
  );
}

/** A new version of the app is installed and waits: a touch applies it (the page reloads). */
function UpdateBanner() {
  return (
    <button
      type="button"
      className={styles.update}
      onClick={() => {
        // A page that cannot be reloaded stays as it is: the banner stays too, and the parent may touch it again.
        appUpdate.apply().catch((error: unknown) => {
          console.error("The new version of the app could not be applied.", error);
        });
      }}
    >
      Nouvelle version : toucher pour recharger
    </button>
  );
}

/**
 * What the shell shows on every screen, under the header:
 * - the alarm, above everything (`AlarmBanner`);
 * - why the app is cut off from the babyphone (`ProblemBanner`): the device without a network, or the babyphone that
 *   does not answer. Not when a live is on the screen: the live says it over its image (`useLiveViewShown`), and the
 *   same message must not be there twice. The strong warning of a live that does not come back belongs to the live
 *   itself, so it is only ever shown by it;
 * - the babyphone on its own Wi-Fi, where no alert can leave (`SetupWifiBanner`);
 * - a change of the mode that another device made;
 * - a new version of the app that waits;
 * - the reminder that the notifications are off, on the state (`/`) only: a discreet line that stays there, and does
 *   not follow a parent who chose "later" to the live or to the other screens.
 *
 * A removed device (`usePairing`) has only the new version: nothing is cut, nothing rings.
 */
export function Banners() {
  const liveShown = useLiveViewShown();
  const updateWaiting = useAppUpdateWaiting();
  const removed = usePairing() === "unpaired";
  // The path of the current location, read from the state of the router.
  // https://tanstack.com/router/latest/docs/framework/react/api/router/useRouterStateHook
  const pathname = useRouterState({ select: (state) => state.location.pathname });
  if (removed) {
    return updateWaiting ? <UpdateBanner /> : null;
  }
  return (
    <>
      <AlarmBanner />
      {!liveShown && <ProblemBanner liveTrouble="none" troubleSince={null} />}
      <SetupWifiBanner />
      <ModeChangeBanner />
      {updateWaiting && <UpdateBanner />}
      {pathname === "/" && <NotificationsReminder />}
    </>
  );
}
