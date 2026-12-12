import { Outlet, useMatchRoute } from "@tanstack/react-router";
import { useState } from "react";

import { useLiveSession } from "../live/useLiveSession.ts";
import { isInService } from "../state/babyphone.ts";
import { useBabyphoneState } from "../state/hooks.ts";
import { LiveView } from "./LiveView.tsx";
import { useMediaQuery, WIDE_QUERY } from "./useMediaQuery.ts";
import styles from "./WatchLayout.module.css";

/**
 * The layout of the state (`/`) and the live (`/live`): it holds the session of the live, so that the live survives the
 * move from one to the other, and it decides what is shown and when the live runs.
 *
 * - On `/live` the live runs, whatever the mode (an alert that is touched must show the baby first).
 * - On `/` the live runs only on a wide screen (a tablet, a PC), by itself when the babyphone is in service, otherwise
 *   after a touch on "Voir le live", or when the parent comes from `/live` (the two look the same there). Once shown
 *   it goes on, even when the service ends on another device. On a phone, it does not run on `/`.
 * - A phone on `/live` shows the live alone; in landscape it takes the whole screen (CSS).
 * - A wide screen shows the live pane and the screen of the route side by side, on `/` as on `/live`.
 *
 * Leaving this layout (`/phones`, `/settings`, `/setup`) unmounts it, which closes the live. The session is closed
 * when the app is hidden too (`useLiveSession`).
 */
export function WatchLayout() {
  const wide = useMediaQuery(WIDE_QUERY);
  // `false` when the address is not `/live`, whatever the screen.
  // https://tanstack.com/router/latest/docs/framework/react/api/router/useMatchRouteHook
  const matchRoute = useMatchRoute();
  const onLive = matchRoute({ to: "/live" }) !== false;
  const { state } = useBabyphoneState();
  // The live is shown on a wide screen (the parent touched "Voir le live", the babyphone is in service, or the parent
  // comes from `/live`, where `/` and `/live` look the same): from then on it is kept until the parent leaves this
  // layout. Neither the end of the service on another device nor a change of the address may close what the parent is
  // watching.
  const [liveAsked, setLiveAsked] = useState(false);
  const inService = state !== undefined && isInService(state);
  if (wide && (onLive || inService) && !liveAsked) {
    // State adjusted while rendering, as the docs do for what follows a change of the address or of the state.
    // https://react.dev/learn/you-might-not-need-an-effect#adjusting-some-state-when-a-prop-changes
    setLiveAsked(true);
  }
  const liveRuns = onLive || (wide && (inService || liveAsked));
  const live = useLiveSession(liveRuns);

  if (!wide) {
    // The screen of the route is the state: on `/live` it is the live, which this layout draws.
    return onLive ? (
      // `data-bleed`: the shell takes its margins off, the live goes to the edges (`AppShell.module.css`).
      <div className={styles.phoneLive} data-bleed>
        <h1 className={styles.visuallyHidden}>Live</h1>
        <LiveView session={live} />
      </div>
    ) : (
      <Outlet />
    );
  }

  return (
    <div className={styles.wide}>
      <section className={styles.livePane} aria-label="Live">
        {liveRuns ? (
          <LiveView session={live} />
        ) : (
          <button type="button" className={styles.viewLive} onClick={() => setLiveAsked(true)}>
            Voir le live
          </button>
        )}
      </section>
      <div className={styles.screen}>
        {/* The screen of the route: the state, on `/` as on `/live`. */}
        {/* https://tanstack.com/router/latest/docs/framework/react/api/router/outletComponent */}
        <Outlet />
      </div>
    </div>
  );
}
