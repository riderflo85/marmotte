import { useMutation, useQueryClient } from "@tanstack/react-query";

import { ApiRefusal, isUnreachable } from "../api/client.ts";
import { DayNight } from "../api/generated";
import { getPreferencesQueryKey, patchPreferencesMutation } from "../api/generated/@tanstack/react-query.gen";
import { refusalText } from "../api/refusals.ts";
import { useBabyphoneState } from "../state/hooks.ts";
import styles from "./DayNightToggle.module.css";

/** What the parent reads when the change did not go through (provisional texts: lot 12). */
function failureText(error: unknown): string {
  if (error instanceof ApiRefusal) {
    return refusalText(error.code);
  }
  if (isUnreachable(error)) {
    return "Le babyphone ne répond pas. Réessaie.";
  }
  return "Le changement n'a pas été pris en compte. Réessaie.";
}

/**
 * The switch of the day and the night: "Jour" or "Nuit". The position shown is the one of the camera in the state of
 * the babyphone, the same that turns the image grey at night.
 *
 * A press asks the babyphone to change the setting `day_night` (`PATCH /api/preferences`). The new position comes back
 * with the stream, like every change of the state: nothing is written into the cache of the state here (the alarm reads
 * it as the state of the last contact), and only the settings are read again.
 */
export function DayNightToggle() {
  const { state } = useBabyphoneState();
  // https://tanstack.com/query/latest/docs/framework/react/reference/useQueryClient
  const queryClient = useQueryClient();
  // The mutation is the generated one; once it succeeds, the settings in the cache are read again.
  // https://tanstack.com/query/latest/docs/framework/react/guides/mutations
  // https://tanstack.com/query/latest/docs/framework/react/guides/query-invalidation
  const mutation = useMutation({
    ...patchPreferencesMutation(),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: getPreferencesQueryKey() }),
  });
  const current = state?.camera.day_night;

  const choose = (dayNight: DayNight): void => {
    if (dayNight !== current) {
      mutation.mutate({ body: { day_night: dayNight } });
    }
  };

  return (
    <div className={styles.toggle}>
      <div role="group" aria-label="Jour ou nuit" className={styles.group}>
        <button
          type="button"
          className={styles.option}
          aria-pressed={current === DayNight.DAY}
          disabled={mutation.isPending}
          onClick={() => choose(DayNight.DAY)}
        >
          <span aria-hidden="true">☀ </span>Jour
        </button>
        <button
          type="button"
          className={styles.option}
          aria-pressed={current === DayNight.NIGHT}
          disabled={mutation.isPending}
          onClick={() => choose(DayNight.NIGHT)}
        >
          <span aria-hidden="true">☾ </span>Nuit
        </button>
      </div>
      {mutation.isError && (
        <p role="alert" className={styles.error}>
          {failureText(mutation.error)}
        </p>
      )}
    </div>
  );
}
