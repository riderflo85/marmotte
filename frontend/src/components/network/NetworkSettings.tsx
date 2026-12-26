import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useId, useRef, useState } from "react";

import { failureText } from "../../api/failureText.ts";
import {
  type JoinFailureOut,
  NetworkLink,
  type NetworksOut,
  type SavedNetworkOut,
  WifiBand,
} from "../../api/generated";
import {
  getNearbyNetworksQueryKey,
  getNetworksOptions,
  getNetworksQueryKey,
  postNetworkRemovalMutation,
} from "../../api/generated/@tanstack/react-query.gen";
import { refusalText } from "../../api/refusals.ts";
import { joinFailureText, joiningText } from "../../network/joinTexts.ts";
import { PAGE_POLL_MS } from "../../network/poll.ts";
import { useBabyphoneState } from "../../state/hooks.ts";
import { ConfirmDialog } from "../ConfirmDialog.tsx";
import settings from "../SettingsScreen.module.css";
import { AddNetworkDialog } from "./AddNetworkDialog.tsx";
import styles from "./Network.module.css";

/**
 * How long the readings must say the same before the attempt counts as over: longer than what the babyphone does
 * between the end of « joining » and the answer of its internet test.
 */
const SETTLE_MS = 2 * PAGE_POLL_MS;

/** A network chosen here, and what is known of what became of it. */
type Chosen = {
  ssid: string;
  /** The babyphone joins it now; else it was only saved. */
  joining: boolean;
  /** Date of the last reading when it was chosen. */
  since: number;
  /** Nothing more to say of it, unless it fails: it is on the network, or the attempt is over. */
  quiet: boolean;
  /** The outcome is known: nothing is read any more, and nothing changes. */
  over: boolean;
  failure: JoinFailureOut | null;
  /** Date of the first of the readings, all alike, that do not conclude by themselves. */
  unsettledSince: number | null;
};

/**
 * What a reading made after the choice teaches of it; the same object when it teaches nothing. The babyphone stops
 * saying « joining » before it tests the internet, so only a failure, or the network in use as the link, concludes at
 * once. The network in use behind a cable (it may still have no internet) and a reading that shows nothing wait for
 * `SETTLE_MS`.
 */
function follow(chosen: Chosen, data: NetworksOut, readAt: number, link: NetworkLink | undefined): Chosen {
  if (data.joining !== null) {
    return chosen.unsettledSince === null ? chosen : { ...chosen, unsettledSince: null };
  }
  if (data.last_failure?.ssid === chosen.ssid) {
    return { ...chosen, over: true, failure: data.last_failure };
  }
  const inUse = data.saved.some((network) => network.ssid === chosen.ssid && network.in_use);
  if (inUse && link === NetworkLink.WIFI) {
    return { ...chosen, quiet: true, over: true };
  }
  // Else wait for the readings to keep saying the same: in use with no text, or nothing at all with the text left.
  if (chosen.unsettledSince === null || chosen.quiet !== inUse) {
    return { ...chosen, quiet: inUse, unsettledSince: readAt };
  }
  return readAt - chosen.unsettledSince >= SETTLE_MS ? { ...chosen, quiet: true, over: true } : chosen;
}

/**
 * « Réseaux du babyphone », for every device of the nest: the saved Wi-Fi, their removal, and the addition of one. The
 * network in use cannot be removed. What became of a choice is said here, only after a choice made here.
 */
export function NetworkSettings() {
  const titleId = useId();
  const { state } = useBabyphoneState();
  const link = state?.network.link;
  const ssid = state?.network.ssid;
  const band = state?.network.band;
  const titleRef = useRef<HTMLHeadingElement>(null);
  // https://tanstack.com/query/latest/docs/framework/react/reference/useQueryClient
  const queryClient = useQueryClient();
  const [adding, setAdding] = useState(false);
  const [removing, setRemoving] = useState<SavedNetworkOut | null>(null);
  const [chosen, setChosen] = useState<Chosen | null>(null);
  // Read again and again while the babyphone joins: its Wi-Fi is cut meanwhile, and the answer comes when it is back.
  // https://tanstack.com/query/latest/docs/framework/react/reference/useQuery
  const networks = useQuery({
    ...getNetworksOptions(),
    refetchInterval: chosen?.joining && !chosen.over ? PAGE_POLL_MS : false,
  });
  // A removed or a saved network changes the list, and what the search says is saved.
  // https://tanstack.com/query/latest/docs/framework/react/guides/query-invalidation
  const reread = () =>
    Promise.all([
      queryClient.invalidateQueries({ queryKey: getNetworksQueryKey() }),
      queryClient.invalidateQueries({ queryKey: getNearbyNetworksQueryKey() }),
    ]);
  // Which network is in use changes with the one the babyphone is on. `cancelRefetch`: not a second first reading.
  // https://tanstack.com/query/latest/docs/reference/QueryClient#queryclientinvalidatequeries
  useEffect(() => {
    void queryClient.invalidateQueries({ queryKey: getNetworksQueryKey() }, { cancelRefetch: false });
  }, [queryClient, link, ssid]);
  // https://tanstack.com/query/latest/docs/framework/react/guides/mutations
  const removal = useMutation({ ...postNetworkRemovalMutation(), onSettled: reread });

  const added = async (name: string, joining: boolean) => {
    const queryKey = getNetworksQueryKey();
    // A reading still in flight may tell of the previous choice: only the next ones count.
    // https://tanstack.com/query/latest/docs/framework/react/guides/query-cancellation
    await queryClient.cancelQueries({ queryKey });
    const since = queryClient.getQueryState(queryKey)?.dataUpdatedAt ?? 0;
    setChosen({ ssid: name, joining, since, quiet: false, over: false, failure: null, unsettledSince: null });
    setAdding(false);
    void reread();
  };

  const data = networks.data;
  // What became of the choice is recorded as it is read: the babyphone forgets it, and its network goes on changing.
  // State adjusted while rendering, as the docs do for what follows a change of the data.
  // https://react.dev/learn/you-might-not-need-an-effect#adjusting-some-state-when-a-prop-changes
  if (chosen?.joining && !chosen.over && data !== undefined && networks.dataUpdatedAt > chosen.since) {
    const next = follow(chosen, data, networks.dataUpdatedAt, link);
    if (next !== chosen) {
      setChosen(next);
    }
  }
  // The band is the one of the joined Wi-Fi whatever the link: only a Wi-Fi that is the link carries the image.
  const freezes = link === NetworkLink.WIFI && band === WifiBand["2_4"];
  const bandText = band ? ` · ${band.replace(".", ",")} GHz` : "";
  const inUseText = `connecté${bandText}${freezes ? " · l'image peut se figer" : ""}`;

  // The windows are outside the section, whose styles of titles are not theirs.
  return (
    <>
      <section id="networks" className={`${settings.section} ${styles.saved}`} aria-labelledby={titleId}>
        {/* It takes the focus after a removal, whose button is gone. */}
        <h2 ref={titleRef} id={titleId} tabIndex={-1}>
          Réseaux du babyphone
        </h2>
        {link === "ethernet" && <p>Le babyphone est sur le câble.</p>}
        {chosen !== null && !chosen.joining && (
          <p role="status">Enregistré. Un mot de passe faux ne se verra que sur place.</p>
        )}
        {chosen?.joining && !chosen.quiet && chosen.failure === null && <p role="status">{joiningText(chosen.ssid)}</p>}
        {chosen !== null && chosen.failure !== null && (
          <p role="alert" className={settings.error}>
            {joinFailureText(chosen.failure)}
          </p>
        )}
        {removal.isError && (
          <p role="alert" className={settings.error}>
            {failureText(removal.error, "Le réseau n'a pas pu être supprimé. Réessaie.")}
          </p>
        )}
        {data === undefined ? (
          networks.isError ? (
            <>
              <p role="alert" className={settings.error}>
                {failureText(networks.error, "Les réseaux n'ont pas pu être lus.")}
              </p>
              <button type="button" className={styles.secondary} onClick={() => void networks.refetch()}>
                Réessayer
              </button>
            </>
          ) : (
            <p role="status">Chargement des réseaux…</p>
          )
        ) : (
          <>
            {data.saved.length === 0 ? (
              <p>Aucun Wi-Fi enregistré.</p>
            ) : (
              // `role="list"`: Safari no longer announces a list whose bullets are hidden (`list-style: none`).
              <ul className={styles.networks} role="list">
                {data.saved.map((network) => (
                  <li key={network.id} className={styles.network}>
                    <div className={styles.row}>
                      <div className={styles.savedName}>
                        <span className={styles.name}>{network.ssid}</span>
                        <span className={styles.meta}>{network.in_use ? inUseText : "enregistré"}</span>
                        {network.in_use && <span className={styles.meta}>{refusalText("network_in_use")}</span>}
                      </div>
                      {!network.in_use && (
                        <button
                          type="button"
                          className={styles.secondary}
                          aria-label={`Supprimer ${network.ssid}`}
                          disabled={removal.isPending}
                          onClick={() => {
                            removal.reset();
                            setRemoving(network);
                          }}
                        >
                          Supprimer
                        </button>
                      )}
                    </div>
                  </li>
                ))}
              </ul>
            )}
            <button type="button" className={styles.primary} onClick={() => setAdding(true)}>
              Ajouter un réseau
            </button>
          </>
        )}
      </section>
      {adding && data !== undefined && (
        <AddNetworkDialog
          saveOnly={!data.setup_open}
          retrySsid={data.last_failure?.reason === "wrong_password" ? data.last_failure.ssid : undefined}
          onChosen={added}
          onClose={() => setAdding(false)}
        />
      )}
      {removing !== null && (
        <ConfirmDialog
          title={`Supprimer « ${removing.ssid} » ?`}
          message="Le babyphone ne le rejoindra plus."
          confirmLabel="Supprimer"
          onConfirm={() => {
            // https://tanstack.com/query/latest/docs/framework/react/guides/mutations#mutation-side-effects
            // https://developer.mozilla.org/en-US/docs/Web/API/HTMLElement/focus
            removal.mutate({ path: { network_id: removing.id } }, { onSuccess: () => titleRef.current?.focus() });
            setRemoving(null);
          }}
          onCancel={() => setRemoving(null)}
        />
      )}
    </>
  );
}
