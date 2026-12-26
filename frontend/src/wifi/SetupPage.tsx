import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";

import { isUnreachable } from "../api/client.ts";
import { failureText } from "../api/failureText.ts";
import {
  type ChooseNetworkIn,
  type JoinFailureOut,
  postSetupWifiJoin,
  postSetupWifiScan,
  postSetupWifiTouch,
  type SetupWifiOut,
} from "../api/generated";
import { getSetupWifiOptions, getSetupWifiQueryKey } from "../api/generated/@tanstack/react-query.gen";
import styles from "../components/network/Network.module.css";
import { NetworkList } from "../components/network/NetworkList.tsx";
import { joinFailureText, joiningText } from "../network/joinTexts.ts";
import { startTouchReports } from "../network/touch.ts";

/** How often the page reads the babyphone again while it is visible. */
export const PAGE_POLL_MS = 5_000;

/** The same while a search runs: its list is waited for. */
export const SCAN_POLL_MS = 2_000;

/** What the parent reads when a request failed for a reason the page has no text for (provisional text: lot 12). */
const REQUEST_FAILURE_TEXT = "La demande n'a pas abouti. Réessaie.";

/** Gives the focus to a message that replaces what had it. */
// https://developer.mozilla.org/en-US/docs/Web/API/HTMLElement/focus
const takeFocus = (element: HTMLElement | null) => element?.focus();

/**
 * The page a phone sees on the Wi-Fi of the babyphone, to choose the network of the place. It asks for nothing else than
 * `/api/setup-wifi`, and a failed reading (the Wi-Fi is cut while the babyphone searches or joins) keeps what it shows.
 *
 * The choice is a plain request, not a mutation: the cache of TanStack Query would keep its password.
 */
export function SetupPage() {
  const queryClient = useQueryClient();
  // Read again and again: TanStack Query stops by itself while the page is hidden.
  // https://tanstack.com/query/latest/docs/framework/react/reference/useQuery
  // https://tanstack.com/query/latest/docs/framework/react/guides/window-focus-refetching
  // https://developer.mozilla.org/en-US/docs/Web/API/Document/visibilitychange_event
  const { data, dataUpdatedAt, errorUpdateCount, refetch } = useQuery({
    ...getSetupWifiOptions(),
    retry: false,
    refetchInterval: (query) => (query.state.data?.scanning ? SCAN_POLL_MS : PAGE_POLL_MS),
  });
  /** The network chosen here, and the date of the last reading when it was. */
  const [chosen, setChosen] = useState<{ ssid: string; since: number } | null>(null);
  /** A choice that got no answer, which the babyphone may have taken all the same: what was read when it left. */
  const [lost, setLost] = useState<{
    ssid: string;
    since: number;
    errors: number;
    failure: JoinFailureOut | null;
  } | null>(null);
  /** Counts the lost choices that the babyphone did try: the list starts again, and reads `retrySsid` again. */
  const [tries, setTries] = useState(0);
  /** What is being sent to the babyphone. */
  const [sending, setSending] = useState<"join" | "scan" | null>(null);
  const titleRef = useRef<HTMLHeadingElement>(null);
  const [refused, setRefused] = useState<string | null>(null);

  useEffect(
    () =>
      startTouchReports(() => postSetupWifiTouch({ throwOnError: true }), {
        target: window,
        now: () => performance.now(),
      }),
    [],
  );

  const send = async (what: "join" | "scan", request: () => Promise<void>) => {
    setSending(what);
    setRefused(null);
    setLost(null);
    try {
      await request();
    } catch (error) {
      setRefused(failureText(error, REQUEST_FAILURE_TEXT));
    } finally {
      setSending(null);
    }
  };
  const choose = (choice: ChooseNetworkIn) =>
    void send("join", async () => {
      const queryKey = getSetupWifiQueryKey();
      const before = queryClient.getQueryState<SetupWifiOut>(queryKey);
      // A reading still in flight may tell of the previous choice: only the next ones count.
      // https://tanstack.com/query/latest/docs/framework/react/guides/query-cancellation
      const readingsSoFar = async () => {
        await queryClient.cancelQueries({ queryKey });
        return queryClient.getQueryState(queryKey)?.dataUpdatedAt ?? 0;
      };
      try {
        await postSetupWifiJoin({ body: choice, throwOnError: true });
      } catch (error) {
        if (isUnreachable(error)) {
          setLost({
            ssid: choice.ssid,
            since: await readingsSoFar(),
            errors: before?.errorUpdateCount ?? 0,
            failure: before?.data?.last_failure ?? null,
          });
        }
        throw error;
      }
      setChosen({ ssid: choice.ssid, since: await readingsSoFar() });
    });
  const scan = () =>
    void send("scan", async () => {
      await postSetupWifiScan({ throwOnError: true });
      void refetch();
    });

  // A failure read after the choice ends the wait. Nothing else does: no answer is the normal course.
  if (chosen !== null && data && dataUpdatedAt > chosen.since && data.joining === null && data.last_failure !== null) {
    setChosen(null);
  }
  // The same for a lost choice: a network being joined, or a failure of this network that is new. The same failure as
  // before is new if a reading failed in between: the Wi-Fi was cut for the try.
  if (lost !== null && data && dataUpdatedAt > lost.since) {
    const failed = data.last_failure;
    const tried =
      failed?.ssid === lost.ssid &&
      (lost.failure?.ssid !== failed.ssid || lost.failure.reason !== failed.reason || errorUpdateCount > lost.errors);
    if (data.joining !== null || tried) {
      setLost(null);
      setRefused(null);
      setTries(tries + 1);
    }
  }
  // Nothing is being joined, and no failure says why: the parent may leave the message.
  const over = chosen !== null && data !== undefined && dataUpdatedAt > chosen.since && data.joining === null;
  const joining = chosen?.ssid ?? data?.joining ?? null;
  const failure = data?.last_failure ?? null;
  // Judged by the clock of the phone: the one of the babyphone is wrong without internet.
  const expired = !!data?.certificate_ends_at && Date.parse(data.certificate_ends_at) < dataUpdatedAt;

  return (
    <main className={styles.page}>
      {/* It takes the focus when the parent leaves the departure message. */}
      <h1 ref={titleRef} tabIndex={-1} className={styles.notice}>
        Choisis le Wi-Fi du lieu
      </h1>
      {data === undefined ? (
        <p role="status">En attente du babyphone…</p>
      ) : joining !== null ? (
        <>
          <p ref={takeFocus} role="status" tabIndex={-1} className={styles.notice}>
            {joiningText(joining)}
          </p>
          {over && (
            <button
              type="button"
              className={styles.secondary}
              onClick={() => {
                setChosen(null);
                titleRef.current?.focus();
              }}
            >
              Choisir un autre réseau
            </button>
          )}
        </>
      ) : (
        <>
          {failure !== null && (
            <p role="alert" className={styles.error}>
              {joinFailureText(failure)}
            </p>
          )}
          {refused !== null && (
            <p role="alert" className={styles.error}>
              {refused}
            </p>
          )}
          {sending === "join" && <p role="status">Envoi au babyphone…</p>}
          <NetworkList
            key={tries}
            networks={data.networks}
            scanning={data.scanning}
            busy={sending !== null}
            retrySsid={failure?.reason === "wrong_password" ? failure.ssid : undefined}
            onScan={scan}
            onChoose={choose}
          />
        </>
      )}
      {data !== undefined && (
        <p className={styles.address}>
          Adresse de l'app, à ouvrir dans Safari ou Chrome pour une première installation :
          <span className={styles.url}>{data.app_url}</span>
        </p>
      )}
      {expired && <p>Le certificat du babyphone a expiré : l'app demandera quelques minutes de plus.</p>}
    </main>
  );
}
