import type { QueryClient } from "@tanstack/react-query";

import { forgetEarlierRefusals, onNotPaired } from "../api/client.ts";
import { clearSubscribed, isPaired, setPaired } from "../device/identity.ts";
import { notifyNotificationsChanged } from "../device/notificationsChange.ts";
import type { createAppRouter } from "../router.tsx";
import { UNPAIRED_PATH } from "./opening.ts";
import type { StateStream } from "./stateStream.ts";

/** Whether the babyphone knows this device: `unknown` until it answered something since the app started. */
export type PairingStatus = "unknown" | "paired" | "unpaired";

/**
 * What the app knows of the pairing of this device (no React). The key of the device is a cookie that JavaScript cannot
 * read: only the answers of the babyphone say it. It remembers in the storage that the device was paired, to tell a
 * removal from a first launch.
 *
 * Its `snapshot` and `subscribe` fit `useSyncExternalStore` (`usePairing`).
 */
export class PairingStore {
  readonly #storage: Storage | null;
  readonly #listeners = new Set<() => void>();
  #status: PairingStatus = "unknown";
  /** Paired since the app started: what is left when the storage is refused (`null`). */
  #paired = false;

  // No parameter properties: `erasableSyntaxOnly` refuses them.
  constructor(storage: Storage | null) {
    this.#storage = storage;
  }

  snapshot(): PairingStatus {
    return this.#status;
  }

  /** Calls `listener` at each change of the status; gives the function that stops it. */
  subscribe(listener: () => void): () => void {
    this.#listeners.add(listener);
    return () => {
      this.#listeners.delete(listener);
    };
  }

  /** The babyphone answered this device. */
  markPaired(): void {
    this.#paired = true;
    if (this.#status !== "paired") {
      forgetEarlierRefusals();
    }
    if (this.#storage !== null) {
      setPaired(this.#storage);
    }
    this.#set("paired");
  }

  /** The babyphone does not know this device (`not_paired`). */
  markUnpaired(): void {
    this.#set("unpaired");
  }

  /** Whether this device was paired before. */
  wasPaired(): boolean {
    return this.#paired || (this.#storage !== null && isPaired(this.#storage));
  }

  #set(status: PairingStatus): void {
    if (status === this.#status) {
      return;
    }
    this.#status = status;
    for (const listener of [...this.#listeners]) {
      listener();
    }
  }
}

/** What `followPairing` takes: the parts of the app that a removal stops. */
export type FollowPairingDeps = {
  pairing: PairingStore;
  stream: StateStream;
  queryClient: QueryClient;
  router: Pick<ReturnType<typeof createAppRouter>, "invalidate" | "state">;
  storage: Storage | null;
};

/**
 * Wires the pairing to the app; gives the function that stops it. A request refused with `not_paired` marks the device
 * unpaired, a message of the stream marks it paired while nothing is known yet, and at each change:
 * - `unpaired`: the stream stops and the cache is emptied. The alarm (`startConnectionMonitor`) follows the pairing by
 *   itself;
 * - `paired`: the stream starts again;
 * - unpaired, or a change while on the screen of the removal: the guard of the root route (`routes/__root.tsx`) judges
 *   the current screen again, and moves the app. No other change does: the screen the parent is on moves at an opening or
 *   after an action of this device only (D113).
 */
export function followPairing({ pairing, stream, queryClient, router, storage }: FollowPairingDeps): () => void {
  const unfollowRefusals = onNotPaired(() => pairing.markUnpaired());
  const unfollowStream = stream.subscribe(() => {
    if (pairing.snapshot() === "unknown" && stream.snapshot().status === "live") {
      pairing.markPaired();
    }
  });
  const unfollow = pairing.subscribe(() => {
    if (pairing.snapshot() === "unpaired") {
      stream.stop();
      if (storage !== null) {
        clearSubscribed(storage);
        notifyNotificationsChanged();
      }
      // https://tanstack.com/query/latest/docs/reference/QueryClient#queryclientclear
      queryClient.clear();
    } else {
      stream.start();
    }
    // `invalidate` runs `beforeLoad` of every route on the screen again, the one of `/setup` included: only when it can
    // matter.
    // https://tanstack.com/router/latest/docs/framework/react/api/router/RouterType#invalidate-method
    if (pairing.snapshot() === "unpaired" || router.state.location.pathname === UNPAIRED_PATH) {
      void router.invalidate();
    }
  });
  return () => {
    unfollowRefusals();
    unfollowStream();
    unfollow();
  };
}
