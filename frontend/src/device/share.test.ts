import { describe, expect, it, vi } from "vitest";

import { copyLink, SHARE_IMAGE_TEXT, SHARE_TEXT, shareImage, shareLink, shareWays } from "./share.ts";

const URL_OF_APP = "https://marmotte.example";
const FILE = new File(["png"], "marmotte.png", { type: "image/png" });

describe("shareWays", () => {
  const share = vi.fn<Navigator["share"]>();

  it("offers the link and the image when the device can share files", () => {
    expect(shareWays({ share, canShare: () => true }, FILE)).toBe("choose");
  });

  it.each([
    ["it refuses files", { share, canShare: () => false }, FILE],
    ["it cannot say", { share }, FILE],
    ["the image could not be drawn", { share, canShare: () => true }, null],
  ])("shares the link directly when %s", (_case, device, file) => {
    expect(shareWays(device, file)).toBe("link");
  });

  it("copies the link without Web Share", () => {
    expect(shareWays({}, FILE)).toBe("copy");
  });
});

describe("shareLink and shareImage", () => {
  it("share the address and one sentence, and nothing else", async () => {
    // GIVEN
    const share = vi.fn<Navigator["share"]>().mockResolvedValue();

    // WHEN
    await shareLink({ share }, URL_OF_APP);
    await shareImage({ share }, FILE);

    // THEN
    expect(share.mock.calls).toEqual([
      [{ text: SHARE_TEXT, url: URL_OF_APP }],
      [{ text: SHARE_IMAGE_TEXT, files: [FILE] }],
    ]);
    expect(SHARE_IMAGE_TEXT).not.toMatch(/lien/);
  });

  it("is not a failure to close the share sheet", async () => {
    const share = vi.fn<Navigator["share"]>().mockRejectedValue(new DOMException("closed", "AbortError"));
    await expect(shareLink({ share }, URL_OF_APP)).resolves.toBe("done");
  });

  it("says another failure", async () => {
    const share = vi.fn<Navigator["share"]>().mockRejectedValue(new DOMException("no", "NotAllowedError"));
    await expect(shareImage({ share }, FILE)).resolves.toBe("failed");
  });

  it("asks the share sheet before anything is awaited (Safari wants the gesture)", () => {
    const share = vi.fn<Navigator["share"]>().mockResolvedValue();
    void shareLink({ share }, URL_OF_APP);
    expect(share).toHaveBeenCalledOnce();
  });
});

describe("copyLink", () => {
  it("copies the address", async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    await expect(copyLink({ clipboard: { writeText } }, URL_OF_APP)).resolves.toBe("done");
    expect(writeText).toHaveBeenCalledWith(URL_OF_APP);
  });

  it.each([
    ["the clipboard refuses", { clipboard: { writeText: () => Promise.reject(new Error("no")) } }],
    ["there is no clipboard", {}],
  ])("says when %s", async (_case, device) => {
    await expect(copyLink(device, URL_OF_APP)).resolves.toBe("failed");
  });
});
