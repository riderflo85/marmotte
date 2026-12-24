/*
 * Sending the address of the app to another device, through the applications of this one (no React). Never a code nor
 * the name of the nest: the invitation code is given by voice.
 *
 * https://developer.mozilla.org/en-US/docs/Web/API/Navigator/share
 * https://developer.mozilla.org/en-US/docs/Web/API/Navigator/canShare
 * https://developer.mozilla.org/en-US/docs/Web/API/Clipboard/writeText
 */

/** The sentence that goes with the address. */
export const SHARE_TEXT = "Ouvre ce lien sur le Wi-Fi de la maison pour installer Marmotte.";

/** The one that goes with the QR code of the address: there is no link to open then. */
export const SHARE_IMAGE_TEXT = "Scanne ce QR code sur le Wi-Fi de la maison pour installer Marmotte.";

/** What this takes from `navigator`: each part is missing in some browsers, or over plain HTTP. */
export type ShareDevice = {
  share?: Navigator["share"];
  canShare?: Navigator["canShare"];
  clipboard?: Pick<Clipboard, "writeText">;
};

/** `choose`: the link or the image; `link`: the link only; `copy`: no share sheet at all. */
export function shareWays(device: ShareDevice, image: File | null): "choose" | "link" | "copy" {
  if (device.share === undefined) {
    return "copy";
  }
  return image !== null && device.canShare?.({ files: [image] }) === true ? "choose" : "link";
}

/** `done` covers the share sheet closed without a choice: that is not a failure. */
export type ShareResult = "done" | "failed";

/** Nothing is awaited before `share`: Safari refuses a share that does not start from the tap itself. */
async function share(device: ShareDevice, data: ShareData): Promise<ShareResult> {
  try {
    // Called on `device`: `navigator.share` needs its object.
    await device.share?.(data);
    return "done";
  } catch (error) {
    return error instanceof DOMException && error.name === "AbortError" ? "done" : "failed";
  }
}

export function shareLink(device: ShareDevice, url: string): Promise<ShareResult> {
  return share(device, { text: SHARE_TEXT, url });
}

export function shareImage(device: ShareDevice, image: File): Promise<ShareResult> {
  return share(device, { text: SHARE_IMAGE_TEXT, files: [image] });
}

export async function copyLink(device: ShareDevice, url: string): Promise<ShareResult> {
  try {
    if (device.clipboard === undefined) {
      return "failed";
    }
    await device.clipboard.writeText(url);
    return "done";
  } catch {
    return "failed";
  }
}
