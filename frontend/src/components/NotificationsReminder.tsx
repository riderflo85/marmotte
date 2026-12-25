import { Link } from "@tanstack/react-router";

import type { PushEnv } from "../device/notifications.ts";
import styles from "./NotificationsReminder.module.css";
import { useNotificationsEnabled } from "./useDeviceNotifications.ts";
import { usePushEnv } from "./usePushEnv.ts";

type NotificationsReminderProps = {
  /** What the notifications use of the browser (the real one by default). A test gives its own. */
  env?: PushEnv;
};

/**
 * The discreet reminder that the notifications are not on for this device: a line with a link to the settings, not a
 * window. It shows while the babyphone has no subscription of this device or the permission is not granted, and shows
 * nothing once they are on: it follows the change at once (the parent switches them on in the settings, and the reminder
 * of the shell, which stays mounted, goes away without waiting for the next screen).
 */
export function NotificationsReminder({ env }: NotificationsReminderProps) {
  const pushEnv = usePushEnv(env);
  const enabled = useNotificationsEnabled(pushEnv);
  if (enabled) {
    return null;
  }
  return (
    <p className={styles.reminder}>
      Les notifications ne sont pas activées sur cet appareil.{" "}
      {/* A link to the settings, where the notifications are switched on. */}
      {/* https://tanstack.com/router/latest/docs/framework/react/api/router/linkComponent */}
      <Link to="/settings">Les activer dans les réglages</Link>
    </p>
  );
}
