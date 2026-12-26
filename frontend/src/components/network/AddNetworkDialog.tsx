import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useId, useRef, useState } from "react";

import { failureText } from "../../api/failureText.ts";
import { type ChooseNetworkIn, postNetwork, postNetworkScan } from "../../api/generated";
import {
  getNearbyNetworksOptions,
  getNearbyNetworksQueryKey,
  getNetworksQueryKey,
} from "../../api/generated/@tanstack/react-query.gen";
import { SCAN_POLL_MS } from "../../network/poll.ts";
import { NestDialog } from "../nest/NestDialog.tsx";
import styles from "./Network.module.css";
import { NetworkList } from "./NetworkList.tsx";

/** What the parent reads when a request failed for a reason the app has no text for (provisional text: lot 12). */
const REQUEST_FAILURE_TEXT = "La demande n'a pas abouti. Réessaie.";

type AddNetworkDialogProps = {
  /** The setup Wi-Fi is closed: a chosen network is saved without being tried. */
  saveOnly: boolean;
  /** A network whose password was refused: it is asked again. */
  retrySsid?: string;
  /** The babyphone took the network: `joining` when it tries it now. */
  onChosen: (ssid: string, joining: boolean) => Promise<void>;
  onClose: () => void;
};

/**
 * « Ajouter un réseau »: a search, then the list of the setup page. On the setup Wi-Fi, the last list comes first, as on
 * that page: only ↻ starts a search there, the babyphone already searches by itself. The choice is a plain request, not a
 * mutation: the cache of TanStack Query would keep its password.
 */
export function AddNetworkDialog({ saveOnly, retrySsid, onChosen, onClose }: AddNetworkDialogProps) {
  const titleId = useId();
  const titleRef = useRef<HTMLHeadingElement>(null);
  // As the window opens: the setup Wi-Fi closing while it is open starts no search.
  const [searchAtOpening] = useState(saveOnly);
  const [sending, setSending] = useState<"scan" | "join" | null>(searchAtOpening ? "scan" : null);
  // https://tanstack.com/query/latest/docs/framework/react/reference/useQueryClient
  const queryClient = useQueryClient();
  const [refused, setRefused] = useState<string | null>(null);
  // Read once the search is asked (each time), then again and again while it runs.
  // https://tanstack.com/query/latest/docs/framework/react/reference/useQuery
  // https://tanstack.com/query/latest/docs/framework/react/guides/disabling-queries
  const nearby = useQuery({
    ...getNearbyNetworksOptions(),
    enabled: sending !== "scan",
    refetchInterval: (query) => (query.state.data?.scanning ? SCAN_POLL_MS : false),
  });

  const search = useCallback(
    () =>
      postNetworkScan({ throwOnError: true })
        .catch((error: unknown) => setRefused(failureText(error, REQUEST_FAILURE_TEXT)))
        .finally(() => setSending(null)),
    [],
  );
  useEffect(() => {
    // The title takes the focus, for a screen reader: an effect, the window is open by then (`useModal`).
    // https://developer.mozilla.org/en-US/docs/Web/API/HTMLElement/focus
    titleRef.current?.focus();
    if (searchAtOpening) {
      void search();
    }
  }, [search, searchAtOpening]);
  const scan = () => {
    setSending("scan");
    setRefused(null);
    void search();
  };
  const choose = async (choice: ChooseNetworkIn) => {
    setSending("join");
    setRefused(null);
    try {
      const { data } = await postNetwork({ body: choice, throwOnError: true });
      await onChosen(choice.ssid, data.joining);
    } catch (error) {
      setRefused(failureText(error, REQUEST_FAILURE_TEXT));
      setSending(null);
      // The network may have been saved all the same: a next try over an old list would be refused (`network_known`).
      // https://tanstack.com/query/latest/docs/framework/react/guides/query-invalidation
      void queryClient.invalidateQueries({ queryKey: getNetworksQueryKey() });
      void queryClient.invalidateQueries({ queryKey: getNearbyNetworksQueryKey() });
    }
  };

  return (
    <NestDialog labelledBy={titleId} onClose={onClose} locked={sending === "join"}>
      <div className={styles.content}>
        <h2 ref={titleRef} id={titleId} tabIndex={-1}>
          Ajouter un réseau
        </h2>
        {refused !== null && (
          <p role="alert" className={styles.error}>
            {refused}
          </p>
        )}
        {nearby.isError && nearby.data === undefined && (
          <p role="alert" className={styles.error}>
            {failureText(nearby.error, REQUEST_FAILURE_TEXT)}
          </p>
        )}
        {sending === "join" && <p role="status">Envoi au babyphone…</p>}
        {nearby.data === undefined && !nearby.isError ? (
          <p role="status">Recherche des réseaux…</p>
        ) : (
          // Only with a first answer: the list reads `retrySsid` when it appears.
          <NetworkList
            networks={nearby.data?.networks ?? []}
            scanning={sending === "scan" || nearby.data?.scanning === true}
            busy={sending !== null}
            saveOnly={saveOnly}
            retrySsid={retrySsid}
            onScan={scan}
            onChoose={(choice) => void choose(choice)}
          />
        )}
        <button type="button" className={styles.secondary} disabled={sending === "join"} onClick={onClose}>
          Fermer
        </button>
      </div>
    </NestDialog>
  );
}
