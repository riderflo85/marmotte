import { MutationObserver, onlineManager } from "@tanstack/react-query";
import { afterEach, describe, expect, it, onTestFinished, vi } from "vitest";

import { failureText } from "./api/failureText.ts";
import { postSiesteMutation } from "./api/generated/@tanstack/react-query.gen";
import { openApp, provideOpening, queryClient } from "./services.ts";
import { useFakeApi } from "./test/fakeApi.ts";

afterEach(() => {
  provideOpening(null);
  vi.restoreAllMocks();
});

describe("openApp", () => {
  it("says so in the console, and does nothing, when no opening was provided", async () => {
    // GIVEN an app whose opening was never wired (a wiring mistake)
    provideOpening(null);
    const warn = vi.spyOn(console, "warn").mockImplementation(() => {});

    // WHEN a screen asks for the opening
    await openApp();

    // THEN the mistake is said, and the screen did not break
    expect(warn).toHaveBeenCalledWith(expect.stringContaining("not wired"));
  });

  it("applies the opening that was provided", async () => {
    // GIVEN an opening
    const open = vi.fn<() => Promise<void>>().mockResolvedValue();
    provideOpening({ open });
    const warn = vi.spyOn(console, "warn").mockImplementation(() => {});

    // WHEN a screen asks for the opening
    await openApp();

    // THEN it was applied, with nothing said
    expect(open).toHaveBeenCalledTimes(1);
    expect(warn).not.toHaveBeenCalled();
  });

  it("gives the failure of the opening to the caller", async () => {
    // GIVEN an opening that fails
    provideOpening({ open: () => Promise.reject(new Error("router down")) });

    // WHEN a screen asks for the opening
    // THEN the caller gets the failure (the welcome screen logs it)
    await expect(openApp()).rejects.toThrow("router down");
  });
});

describe("the cache of the answers", () => {
  /**
   * The device loses its network: the browser fires `offline`, and TanStack Query knows it.
   *
   * https://tanstack.com/query/latest/docs/reference/onlineManager
   */
  function goOffline(): void {
    onlineManager.setOnline(false);
    onTestFinished(() => {
      onlineManager.setOnline(true);
    });
  }

  it("a mutation without a network fails at once, with the text of a babyphone out of reach", async () => {
    // GIVEN a device without a network, whose request cannot go
    useFakeApi({
      "POST /api/modes/sieste": () => {
        throw new TypeError("Failed to fetch");
      },
    });
    goOffline();

    // WHEN the parent launches the Sieste
    const error = await new MutationObserver(queryClient, postSiesteMutation())
      .mutate({ body: {} })
      .catch((e: unknown) => e);

    // THEN it did not wait for the network to come back: it failed, with the text of a babyphone that does not answer
    expect(failureText(error, "L'action n'a pas pu être faite. Réessaie.")).toBe("Le babyphone ne répond pas.");
  });

  it("a read without a network fails at once instead of waiting for it to come back", async () => {
    // GIVEN a device without a network
    goOffline();
    onTestFinished(() => {
      queryClient.clear();
    });

    // WHEN a read is asked for (the key of the notifications, "Activer")
    const read = queryClient.fetchQuery({
      queryKey: ["offline-read"],
      queryFn: () => Promise.reject(new TypeError("Failed to fetch")),
      retry: false,
    });

    // THEN it fails at once
    await expect(read).rejects.toBeInstanceOf(TypeError);
  });
});
