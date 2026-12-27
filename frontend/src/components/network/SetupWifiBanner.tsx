import { Link } from "@tanstack/react-router";
import { useEffect } from "react";

import { postNetworkTouch } from "../../api/generated";
import { refusalText } from "../../api/refusals.ts";
import { useBabyphoneSilent } from "../../connection/hooks.ts";
import { startTouchReports } from "../../network/touch.ts";
import { useBabyphoneState } from "../../state/hooks.ts";
import styles from "../Banners.module.css";

/**
 * The babyphone is on its own Wi-Fi: no alert can leave. While it is said, each gesture is reported, which keeps that
 * Wi-Fi open for a parent who is there. A babyphone that does not answer is the business of `ProblemBanner`.
 */
export function SetupWifiBanner() {
  const { state } = useBabyphoneState();
  const silent = useBabyphoneSilent();
  const shown = state?.network.link === "setup" && !silent;
  useEffect(() => {
    if (!shown) {
      return;
    }
    return startTouchReports(() => postNetworkTouch({ throwOnError: true }), {
      target: window,
      now: () => performance.now(),
    });
  }, [shown]);
  if (!shown) {
    return null;
  }
  return (
    <div className={`${styles.banner} ${styles.stacked}`} role="status">
      <p className={styles.bannerText}>{refusalText("setup_network")}</p>
      {/* The section of the networks is down the settings: the hash scrolls to it. */}
      {/* https://tanstack.com/router/latest/docs/framework/react/api/router/linkComponent */}
      <Link to="/settings" hash="networks" className={styles.dismiss}>
        Choisir un réseau
      </Link>
    </div>
  );
}
